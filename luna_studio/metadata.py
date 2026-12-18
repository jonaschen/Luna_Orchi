"""Pure YouTube metadata building from templates, with YouTube's field limits enforced."""
import re
from datetime import datetime, timezone

PRIVACY = ("private", "unlisted", "public")
TITLE_MAX = 100
DESCRIPTION_MAX_BYTES = 5000
TAGS_MAX_CHARS = 500


def fill_template(template: str, values: dict) -> str:
    return re.sub(r"\{([a-z_]+)\}", lambda m: str(values.get(m.group(1), "")), template or "")


def _clean(text: str) -> str:
    return (text or "").replace("<", "").replace(">", "")


def parse_tags(raw) -> list:
    items = raw if isinstance(raw, list) else re.split(r"[,，、\n]", raw or "")
    tags, total = [], 0
    for item in items:
        tag = _clean(str(item)).strip()
        if not tag or tag in tags:
            continue
        cost = len(tag) + (2 if " " in tag else 0) + 1
        if total + cost > TAGS_MAX_CHARS:
            break
        tags.append(tag)
        total += cost
    return tags


def _truncate_bytes(text: str, limit: int) -> str:
    data = text.encode("utf-8")
    return text if len(data) <= limit else data[:limit].decode("utf-8", errors="ignore")


def _publish_at(value):
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        raise ValueError(f"排程時間格式錯誤：{value}")
    if dt.tzinfo is None:
        dt = dt.astimezone()  # treat as local time
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


CHAPTER_MIN_SECONDS = 10      # YouTube: at least 3 chapters, first at 0:00, each at least 10 s
CHAPTER_LABELS = {"intro": "片頭曲", "outro": "片尾曲"}


def _timestamp(seconds: float) -> str:
    s = int(seconds)
    h, m, sec = s // 3600, s % 3600 // 60, s % 60
    return f"{h}:{m:02d}:{sec:02d}" if h else f"{m:02d}:{sec:02d}"


def format_chapters(timeline, title: str) -> str:
    """YouTube chapter lines from audio_timeline() — or "" when YouTube would not accept them."""
    if len(timeline) < 3 or any(length < CHAPTER_MIN_SECONDS for _, _, length in timeline):
        return ""
    return "\n".join(f"{_timestamp(start)} {CHAPTER_LABELS.get(role, title)}" for role, start, _ in timeline)


def build_metadata(row: dict, folder: dict, yt: dict, script: dict, chapters: str = "") -> dict:
    """script: parse_script_meta() plus optional "synopsis" and "cast" (list); chapters: format_chapters()."""
    meta = row.get("meta") or {}
    script = script or {}
    music = row.get("kind") == "music"
    values = {
        "series": folder.get("series_name", ""), "ep": row.get("ep", ""),
        "ep_num": row["ep"][2:].lstrip("0") if row.get("ep") else "",
        "part": row.get("part") or "", "title": row.get("title", ""),
        "script_title": script.get("episode_title", ""), "script_subtitle": script.get("subtitle", ""),
        "filename": row.get("id", ""),
        "synopsis": script.get("synopsis", ""), "cast": "、".join(script.get("cast") or []),
        "chapters": chapters,
    }
    if music:
        title_tpl, desc_tpl = yt["music_title_template"], yt["music_description_template"]
    else:
        title_tpl = folder.get("title_template") or yt["title_template"]
        desc_tpl = folder.get("description_template") or yt["description_template"]

    title = meta.get("title") if meta.get("title") is not None else fill_template(title_tpl, values)
    title = re.sub(r"\s+", " ", _clean(title)).strip()
    if not title:
        title = re.sub(r"\s+", " ", _clean(row.get("id", "").rsplit(".", 1)[0])).strip()
    description = meta.get("description") if meta.get("description") is not None else fill_template(desc_tpl, values)
    description = _truncate_bytes(re.sub(r"\n{3,}", "\n\n", _clean(description)).strip(), DESCRIPTION_MAX_BYTES)

    if meta.get("tags") is not None:
        tags = parse_tags(meta["tags"])
    else:
        tags = parse_tags(parse_tags(yt.get("tags", "")) + parse_tags(folder.get("tags", "")))

    privacy = meta.get("privacy") or yt.get("privacy", "private")
    if privacy not in PRIVACY:
        raise ValueError(f"隱私設定必須是 {PRIVACY}")
    publish_at = _publish_at(meta.get("publish_at"))
    if publish_at:
        privacy = "private"  # YouTube requires private for scheduled publishing

    return {
        "title": title[:TITLE_MAX], "description": description, "tags": tags,
        "privacy": privacy, "publish_at": publish_at,
        "category_id": str(meta.get("category_id") or yt.get("category_id", "24")),
        "made_for_kids": bool(meta.get("made_for_kids", yt.get("made_for_kids", False))),
        "language": yt.get("language", "zh-TW"),
        "notify_subscribers": bool(yt.get("notify_subscribers", False)),
        "playlist_id": meta.get("playlist_id", folder.get("playlist_id", "")) or "",
    }
