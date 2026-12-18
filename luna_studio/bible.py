"""Story-bible index over the existing 故事資料庫 layout, plus the canon log in PROJECT_MEMORY.md.

The bible *is* the user's existing material (PO decision, Sprint 8): PROJECT_MEMORY.md at the root and
each story line's `01_世界觀與設定` / outline / 正文 folders. This module only reads that tree and tells
the story skill which documents are current (newest version, not a "(1)" copy, not an older duplicate
line), which episodes exist per part and what the next episode number is. The only write is
`append_canon_log`, which appends one dated line to the canon-log section of PROJECT_MEMORY.md.
"""
import os
import re
import shutil
import tempfile
from dataclasses import dataclass
from typing import Optional

from .naming import _find_part, parse_name
from .scripts import parse_script_meta

DOC_EXTS = (".md", ".txt")
MEMORY_FILE = "PROJECT_MEMORY.md"
DEFAULT_DIRNAME = "故事資料庫_Story_Projects"
CANON_HEADING = "## Ⅳ. 正典更新紀錄 (Canon Log)"

_SETTING_WORDS = ("設定", "世界觀", "正典", "單字庫")
_OUTLINE_WORDS = ("大綱", "規劃", "分鏡", "review", "通讀報告", "對照表")
_EP_RE = re.compile(r"(?<![A-Za-z])ep(?:isode)?[\s_\-.]*(\d{1,3})(\.5)?(?!\d)", re.I)
_WORD_PART_RE = re.compile(r"(?<![A-Za-z])part[\s_\-]*(one|two|three|four|five)(?![A-Za-z])", re.I)
_WORD_NUMS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5}
_CHAPTER_RE = re.compile(r"第[\d零一二兩三四五六七八九十百]+章")
_COPY_RE = re.compile(r"\s*\((\d+)\)$")
_VERSION_RE = re.compile(r"^(.*?)[_\s\-]*v(\d+(?:\.\d+)*)$", re.I)


# ---- pure helpers ---------------------------------------------------------
@dataclass(frozen=True)
class EpisodeRef:
    part: Optional[int]
    ep: int
    half: bool
    title: str

    @property
    def label(self) -> str:
        return f"EP{self.ep:02d}" + (".5" if self.half else "")

    def sort_key(self):
        return (self.part or 0, self.ep, self.half)


def _segments(rel: str):
    parts = rel.replace("\\", "/").split("/")
    return parts[:-1], parts[-1]


def episode_ref(rel: str) -> Optional[EpisodeRef]:
    """Episode number (with '.5' side episodes) from the filename; part from filename, else folders."""
    dirs, name = _segments(rel)
    stem = os.path.splitext(name)[0]
    m = _EP_RE.search(stem)
    if not m:
        return None
    part = parse_name(stem).key.part if parse_name(stem).key else None
    if part is None:
        w = _WORD_PART_RE.search(stem)
        part = _WORD_NUMS[w.group(1).lower()] if w else None
    for folder in reversed(dirs):
        if part is not None:
            break
        part = _find_part(folder)
    title = re.sub(r"[_\s]+", " ", stem[m.end():]).strip(" _-—–:：.、　")
    return EpisodeRef(part, int(m.group(1)), bool(m.group(2)), title)


def classify(rel: str) -> str:
    """setting | outline | episode | draft | other — filename words win over folder words."""
    dirs, name = _segments(rel)
    stem = os.path.splitext(name)[0]
    low = stem.lower()
    if any(w in stem for w in _SETTING_WORDS):
        return "setting"
    if any(w in low for w in _OUTLINE_WORDS):
        return "outline"
    if episode_ref(rel):
        return "episode"
    if _CHAPTER_RE.search(stem) or any("草稿" in d for d in dirs) or "草稿" in stem:
        return "draft"
    if any(w in d for d in dirs for w in _SETTING_WORDS):
        return "setting"
    if any(w in d.lower() for d in dirs for w in _OUTLINE_WORDS):
        return "outline"
    return "other"


def doc_identity(name: str):
    """(base, version tuple, is_copy): '世界觀架構_v2 (1).md' → ('世界觀架構', (2,), True)."""
    stem = os.path.splitext(os.path.basename(name))[0]
    copy = bool(_COPY_RE.search(stem))
    stem = _COPY_RE.sub("", stem)
    version = (1,)
    m = _VERSION_RE.match(stem)
    if m and m.group(1):
        stem, version = m.group(1), tuple(int(x) for x in m.group(2).split("."))
    base = re.sub(r"[_\s]+", "_", re.sub(r"[：:]", "_", stem)).strip("_")
    return base, version, copy


def add_canon_entry(text: str, date: str, line: str, summary: str, source: str = "") -> str:
    """Append '- date｜line｜summary（來源：source）' to the canon-log section (created at the end if absent)."""
    for value in (date, line, summary, source):
        if "\n" in value or "\r" in value:
            raise ValueError("正典紀錄必須是單行")
    if not summary.strip() or not line.strip():
        raise ValueError("正典紀錄需要故事線與內容")
    entry = f"- {date}｜{line.strip()}｜{summary.strip()}" + (f"（來源：{source}）" if source else "")
    lines = text.splitlines()
    if CANON_HEADING not in lines:
        head = text.rstrip("\n")
        return (head + "\n\n---\n\n" if head else "") + f"{CANON_HEADING}\n\n{entry}\n"
    start = lines.index(CANON_HEADING)
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
    insert = end
    while insert > start + 1 and not lines[insert - 1].strip():
        insert -= 1
    if insert == start + 1:
        lines[insert:insert] = ["", entry]
    else:
        lines.insert(insert, entry)
    return "\n".join(lines) + "\n"


def check_script(index: dict, rel: str, text: str) -> dict:
    """Is a new episode script usable by Luna Studio and free of numbering clashes? (pure)"""
    rel = rel.replace("\\", "/").lstrip("/")
    errors, warnings = [], []
    result = {"rel": rel, "line": None, "part": None, "label": None, "title": ""}
    line_dir = rel.split("/", 1)[0] if "/" in rel else None
    line = next((l for l in index["lines"] if l["dir"] == line_dir), None)
    if line is None:
        errors.append("稿件不在任何故事線資料夾內")
    elif line["superseded_by"]:
        errors.append(f"{line_dir} 是舊副本，請改寫在 {line['superseded_by']}")
    name = rel.rsplit("/", 1)[-1]
    ref = episode_ref(rel) if os.path.splitext(name)[1].lower() in DOC_EXTS else None
    if ref is None or parse_name(name).key is None:
        errors.append("檔名缺少集數（例：EP03_標題.md），Luna Studio 會無法配對音檔與稿件")
    else:
        result.update(line=line_dir, part=ref.part, label=ref.label)
    meta = parse_script_meta(text)
    heading_key = parse_name(meta["title"]).key if meta["title"] else None
    if heading_key is None:
        errors.append("標題（H1 或 H2）需含集數，例如「# 系列名 EP03」")
    elif ref is not None and heading_key.ep != ref.ep:
        errors.append(f"標題集數 EP{heading_key.ep:02d} 與檔名 {ref.label} 不一致")
    result["title"] = meta["episode_title"]
    if ref is not None and line is not None:
        for e in line["episodes"]:
            if (e["part"], e["ep"], e["half"]) == (ref.part, ref.ep, ref.half) and e["rel"] != rel:
                errors.append(f"{ref.label} 已存在：{e['rel']}")
        part = next((p for p in line["parts"] if p["part"] == ref.part), None)
        if part and not ref.half and not any(e["rel"] == rel for e in line["episodes"]):
            expected = int(part["next"][2:])
            if ref.ep > expected:
                warnings.append(f"跳號：這一部的下一集應為 {part['next']}")
    return dict(result, ok=not errors, errors=errors, warnings=warnings)


# ---- filesystem -----------------------------------------------------------
def append_canon_log(path: str, date: str, line: str, summary: str, source: str = "") -> None:
    """Atomic update of PROJECT_MEMORY.md; the previous content is kept in PROJECT_MEMORY.md.bak."""
    with open(path, encoding="utf-8") as f:
        original = f.read()
    updated = add_canon_entry(original, date, line, summary, source)
    shutil.copy2(path, path + ".bak")
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path) or ".", prefix=".canon-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(updated)
        shutil.copymode(path, tmp)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def _ignored(name: str) -> bool:
    return (name.startswith(".") or name.startswith("drive-download")
            or name.startswith("_Archive") or name.startswith("舊版_"))


def _walk_docs(top: str, root: str):
    for current, dirs, files in os.walk(top):
        dirs[:] = sorted(d for d in dirs if not _ignored(d))
        for name in sorted(files):
            if not _ignored(name) and os.path.splitext(name)[1].lower() in DOC_EXTS:
                yield os.path.relpath(os.path.join(current, name), root).replace(os.sep, "/")


def _copy_number(name: str) -> int:
    m = _COPY_RE.search(os.path.splitext(name)[0])
    return int(m.group(1)) if m else 0


def _mark_current(docs):
    """Newest version per (folder, base name) is current; '(n)' copies only when no original exists."""
    best = {}
    for d in docs:
        base, version, copy = doc_identity(d["name"])
        rank = (not copy, version, -_copy_number(d["name"]))
        group = (os.path.dirname(d["rel"]), base)
        if group not in best or rank > best[group][0]:
            best[group] = (rank, d["rel"])
    winners = {rel for _, rel in best.values()}
    for d in docs:
        d["current"] = d["rel"] in winners
    return docs


def _line(root: str, name: str) -> dict:
    groups = {"setting": [], "outline": [], "episode": [], "draft": [], "other": []}
    for rel in _walk_docs(os.path.join(root, name), root):
        groups[classify(rel)].append({"rel": rel, "name": os.path.basename(rel)})
    episodes = []
    for d in groups["episode"]:
        if doc_identity(d["name"])[2]:
            continue  # "(1)" download copies are never canon
        ref = episode_ref(d["rel"])
        episodes.append((ref.sort_key(), d["rel"], dict(d, part=ref.part, ep=ref.ep, half=ref.half,
                                                        label=ref.label, title=ref.title)))
    episodes = [e for _, _, e in sorted(episodes, key=lambda t: t[:2])]
    parts = {}
    for e in episodes:
        cur = parts.get(e["part"])
        if cur is None or (e["ep"], e["half"]) > (cur["ep"], cur["half"]):
            parts[e["part"]] = e
    return {
        "dir": name,
        "superseded_by": None,
        "settings": _mark_current(groups["setting"]),
        "outlines": _mark_current(groups["outline"]),
        "drafts": _mark_current(groups["draft"]),
        "others": _mark_current(groups["other"]),
        "episodes": episodes,
        "parts": [{"part": p, "latest": e["label"], "next": f"EP{e['ep'] + 1:02d}"}
                  for p, e in sorted(parts.items(), key=lambda kv: kv[0] or 0)],
    }


def _all_names(line: dict):
    return {d["name"] for key in ("settings", "outlines", "drafts", "others", "episodes") for d in line[key]}


def summary_lines(index: dict):
    """Human-readable overview for the CLI: current line folders, their latest and next episodes."""
    out = [f"故事資料庫：{index['root']}", f"記憶庫：{index['memory'] or '（缺 PROJECT_MEMORY.md）'}"]
    for line in index["lines"]:
        if line["superseded_by"]:
            out.append(f"  （舊副本）{line['dir']} → 以 {line['superseded_by']} 為準")
            continue
        settings = sum(1 for d in line["settings"] if d["current"])
        outlines = sum(1 for d in line["outlines"] if d["current"])
        out.append(f"■ {line['dir']}  設定 {settings} 份・大綱 {outlines} 份・正文 {len(line['episodes'])} 集")
        for p in line["parts"]:
            name = f"第{p['part']}部" if p["part"] else "（未分部）"
            out.append(f"    {name}：最新 {p['latest']}，下一集 {p['next']}")
    return out


def build_index(root: str) -> dict:
    root = os.path.realpath(root)
    if not os.path.isdir(root):
        raise ValueError(f"找不到故事資料庫：{root}")
    names = sorted(n for n in os.listdir(root) if not _ignored(n) and os.path.isdir(os.path.join(root, n)))
    lines = [_line(root, n) for n in names]
    contents = {l["dir"]: _all_names(l) for l in lines}
    for line in lines:
        mine = contents[line["dir"]]
        if not mine:
            continue
        for other in lines:
            theirs = contents[other["dir"]]
            if other is not line and mine <= theirs and (len(theirs) > len(mine) or other["dir"] > line["dir"]):
                line["superseded_by"] = other["dir"]
                break
    top = [n for n in sorted(os.listdir(root)) if os.path.isfile(os.path.join(root, n))
           and os.path.splitext(n)[1].lower() in DOC_EXTS]
    return {
        "root": root,
        "memory": MEMORY_FILE if MEMORY_FILE in top else None,
        "top_docs": top,
        "lines": lines,
    }
