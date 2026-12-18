"""Pure episode-board builder: pairs each narration file with image / intro / outro / script.

Input is a MediaListing plus the project-state snapshot; output is plain dicts for the UI/CLI.
"""
import hashlib
import json
import os
from collections import Counter
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from .naming import EpisodeKey, parse_name


def classify_audio(name: str, roles: Dict[str, str], music_exts: Iterable[str]) -> str:
    if name in roles:
        return roles[name]
    return "music" if os.path.splitext(name)[1].lower() in tuple(music_exts) else "narration"


def _match(key: Optional[EpisodeKey], candidates: Sequence[Tuple[str, Optional[EpisodeKey]]]):
    """Return (ranked candidate names, best-level names). Exact key beats same episode number."""
    if key is None:
        return [], []
    exact = [n for n, k in candidates if k == key]
    loose = [n for n, k in candidates if k is not None and k != key and key.same_episode(k)]
    return exact + loose, (exact or loose)


def _pick(override_present: bool, override, existing: set, auto: List[str], default, warnings: list, label: str):
    """Resolve one slot. Returns (value, source)."""
    if override_present:
        if override in ("", None):
            return None, "override"
        if override in existing:
            return override, "override"
        warnings.append(f"{label}指定的檔案不存在：{override}")
        return None, "missing"
    if auto:
        return auto[0], "auto"
    if default and default in existing:
        return default, "default"
    return None, None


def _sort_key(row):
    key = EpisodeKey.from_id(row["key"]) if row["key"] else None
    return (key is None, (key.part or 0, key.ep) if key else (0, 0), row["id"])


def build_board(files, state: dict, music_exts: Iterable[str],
                scripts: Sequence[Tuple[str, str]] = (), render_key: str = "", shared=None) -> dict:
    """render_key identifies the render/music settings; it is part of each row's render signature.
    shared: MediaListing of shared_assets/ (names prefixed `shared:`), selectable but never rows or auto-matched."""
    shared_images = list(shared.images) if shared else []
    shared_audios = list(shared.audios) if shared else []
    folder = state.get("folder", {})
    rows_state = state.get("rows", {})
    roles = state.get("roles", {})
    music_exts = list(music_exts)

    images = [(f.name, parse_name(f.name).key) for f in files.images]
    image_names = {n for n, _ in images} | {f.name for f in shared_images}
    narration, music = [], []
    for f in files.audios:
        role = classify_audio(f.name, roles, music_exts)
        if role == "narration":
            narration.append(f)
        elif role == "music":
            music.append(f)
    music_keyed = [(f.name, parse_name(f.name).key) for f in music]
    audio_names = {f.name for f in files.audios} | {f.name for f in shared_audios}
    mtimes = {f.name: f.mtime for f in list(files.images) + list(files.audios) + list(files.videos)
              + shared_images + shared_audios}
    videos = {f.name for f in files.videos}
    script_keyed = [(path, EpisodeKey.from_id(key_id)) for key_id, path in scripts]

    def signature(inputs):
        payload = [render_key] + [[n, mtimes.get(n)] for n in inputs]
        return hashlib.sha1(json.dumps(payload, ensure_ascii=False).encode("utf-8")).hexdigest()[:16]

    def render_status(row, inputs):
        """Stale if the inputs/settings differ from the recorded render, else fall back to mtimes."""
        row["render_sig"] = signature(inputs)
        output = row["output"]
        if output not in videos:
            return "none"
        recorded = rows_state.get(row["id"], {}).get("rendered_sig")
        if recorded and recorded != row["render_sig"]:
            return "stale"
        newest = max((mtimes.get(n, 0) for n in inputs if n), default=0)
        return "stale" if mtimes[output] < newest else "done"

    def base_row(f, kind):
        info = parse_name(f.name)
        saved = rows_state.get(f.name, {})
        return info, saved, {
            "id": f.name, "kind": kind, "key": info.key.id if info.key else None,
            "ep": info.key.label if info.key else "", "part": info.key.part if info.key else None,
            "label": info.key.display if info.key else "", "output_conflict": False,
            "title": info.title, "output": info.stem + ".mp4",
            "hidden": bool(saved.get("hidden")), "youtube": saved.get("youtube"),
            "meta": saved.get("meta", {}), "warnings": [],
        }

    stories = []
    for f in narration:
        info, saved, row = base_row(f, "story")
        img_ranked, img_auto = _match(info.key, images)
        row["image_candidates"] = img_ranked
        row["image_ambiguous"] = len(img_auto) > 1 and "image" not in saved
        row["image"], row["image_source"] = _pick("image" in saved, saved.get("image"), image_names,
                                                  img_auto, folder.get("default_image"), row["warnings"], "圖片")
        mus_ranked, mus_auto = _match(info.key, music_keyed)
        row["music_candidates"] = mus_ranked
        auto_mode = folder.get("auto_music", "outro")
        for slot in ("intro", "outro"):
            auto = mus_auto if auto_mode in (slot, "both") else []
            row[slot], row[slot + "_source"] = _pick(slot in saved, saved.get(slot), audio_names, auto,
                                                     folder.get("default_" + slot), row["warnings"],
                                                     "片頭" if slot == "intro" else "片尾")
        script_ranked, script_auto = _match(info.key, script_keyed)
        row["script"] = saved["script"] if "script" in saved else (script_auto[0] if script_auto else None)
        row["script_candidates"] = script_ranked
        stories.append(row)

    # Two narrations with the same stem would render to the same .mp4: flag, never overwrite.
    counts = Counter(r["output"] for r in stories)
    for row in stories:
        if counts[row["output"]] > 1:
            row["output_conflict"] = True
            row["warnings"].append(f"輸出檔名衝突：{row['output']}（請將其中一個音檔改名）")
        row["render_status"] = render_status(row, [row["id"], row["image"], row["intro"], row["outro"]])
    story_outputs = set(counts)

    music_rows = []
    for f in music:
        info, saved, row = base_row(f, "music")
        img_ranked, img_auto = _match(info.key, images)
        row["image_candidates"] = img_ranked
        row["image_ambiguous"] = len(img_auto) > 1 and "image" not in saved
        row["image"], row["image_source"] = _pick("image" in saved, saved.get("image"), image_names,
                                                  img_auto, folder.get("default_image"), row["warnings"], "圖片")
        if row["output"] in story_outputs:  # e.g. "Luna EP03.m4a" + "Luna EP03.mp3"
            row["output"] = info.stem + " (主題曲).mp4"
        row["render_status"] = render_status(row, [f.name, row["image"]])
        music_rows.append(row)

    return {"stories": sorted(stories, key=_sort_key), "music": sorted(music_rows, key=_sort_key),
            "pending": _pending(script_keyed, stories, images)}


def _pending(script_keyed, stories, images) -> list:
    """Scripts no narration row covers yet (whole-season progress). Title from the file name; callers may
    replace it with the script heading."""
    used = {r["script"] for r in stories if r.get("script")}
    narrated = [EpisodeKey.from_id(r["key"]) for r in stories if r["key"]]
    out = []
    for path, key in script_keyed:
        if key is None or path in used or any(key.same_episode(k) for k in narrated):
            continue
        _, img_auto = _match(key, images)
        info = parse_name(os.path.basename(path))
        out.append({"key": key.id, "ep": key.label, "label": key.display, "script": path,
                    "title": info.title, "image": img_auto[0] if img_auto else None})
    out.sort(key=lambda p: (EpisodeKey.from_id(p["key"]), p["script"]))
    return out
