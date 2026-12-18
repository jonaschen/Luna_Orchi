"""Plan a new season (work) folder from the story DB `bible` index. Pure, no I/O.

A season = one folder of episode scripts in the DB (e.g. 02_狼群線_Wolf_Line/Part_2_第二部_入侵篇). Its media
folder lives under MEDIA_ROOT, outside the Drive-synced story DB, and points scripts_dir back into the DB.
"""
import posixpath
import re

MEDIA_ROOT = "媒體_Media"
_CJK = re.compile(r"[㐀-鿿豈-﫿]")
_UNSAFE = re.compile(r'[\\/:*?"<>|\x00-\x1f]+')


def _segments(name: str) -> list:
    name = re.sub(r"^\d+_", "", name)                 # 02_狼群線_Wolf_Line → 狼群線_Wolf_Line
    name = re.sub(r"(?i)^part_?\d+_", "", name)       # Part_2_第二部_入侵篇 → 第二部_入侵篇
    parts = [p for p in name.split("_") if p]
    cjk = [p for p in parts if _CJK.search(p)]
    return cjk or parts


def season_title(line_dir: str, season_dir: str) -> str:
    return "・".join(" ".join(_segments(n)) for n in (line_dir, season_dir) if _segments(n))


def season_choices(index: dict) -> list:
    """One choice per DB folder that holds episodes, in line/folder order."""
    seasons = {}
    for line in index.get("lines", []):
        for ep in line.get("episodes", []):
            folder = posixpath.dirname(ep["rel"])
            if not folder:
                continue
            s = seasons.setdefault(folder, {"dir": folder, "line": line["dir"],
                                            "title": season_title(line["dir"], posixpath.basename(folder)),
                                            "episodes": 0, "_last": None})
            s["episodes"] += 1
            order = (ep["ep"], ep.get("half", False))
            if s["_last"] is None or order > s["_last"][0]:
                s["_last"] = (order, ep["label"])
    out = []
    for folder in sorted(seasons):
        s = seasons[folder]
        s["latest"] = s.pop("_last")[1]
        out.append(s)
    return out


def plan_season(index: dict, db_rel: str, season_dir: str) -> dict:
    """db_rel: the story DB folder relative to the studio root; season_dir: a choice's `dir`."""
    choice = next((c for c in season_choices(index) if c["dir"] == season_dir), None)
    if not choice:
        raise ValueError(f"故事資料庫裡沒有這個季資料夾：{season_dir}")
    folder = _UNSAFE.sub(" ", choice["title"]).strip(" .") or "season"
    return {"media_dir": f"{MEDIA_ROOT}/{folder}",
            "scripts_dir": posixpath.join(db_rel, season_dir),
            "series_name": choice["title"]}
