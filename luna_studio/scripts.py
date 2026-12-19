"""Story-script discovery (Markdown files with episode numbers) and metadata extraction."""
import os
import re
from dataclasses import dataclass
from typing import List, Optional

from .naming import EpisodeKey, episode_span, parse_name, parse_text

SCRIPT_EXTS = (".md", ".txt")


@dataclass
class ScriptEntry:
    path: str
    rel: str
    key: EpisodeKey
    title: str
    size: int


def _strip_emphasis(text: str) -> str:
    return re.sub(r"(?<!\w)[*_]{1,3}|[*_]{1,3}(?!\w)", "", text).strip(" ,，、—–-:：")


def parse_script_meta(text: str) -> dict:
    """Title = first H1/H2 that names an episode (else the H1); subtitle = next italic line.

    When the episode heading ends with its EP marker ("# 系列 第二部 EP09"), the episode title is the
    heading right below it ("## 雪中的名字") and the text before the marker is the series title.
    """
    lines = text.lstrip("\ufeff").splitlines()
    headings = [(i, m.group(1), m.group(2).strip()) for i, line in enumerate(lines)
                for m in [re.match(r"^(#{1,3})\s+(\S.*)$", line)] if m]
    top = [(i, level, t) for i, level, t in headings if len(level) <= 2]
    h1 = next(((i, t) for i, level, t in top if level == "#"), None)
    episode = next(((i, t) for i, _, t in top if parse_text(t).key), None)
    chosen = episode or h1
    meta = {"title": "", "subtitle": "", "episode_title": "", "series_title": ""}
    if not chosen:
        return meta
    index, title = chosen
    meta["title"] = title
    meta["episode_title"] = title
    if episode:
        info = parse_text(title)
        meta["episode_title"] = _strip_emphasis(info.title)
        following = next((l for l in lines[index + 1:] if l.strip()), "")
        below = re.match(r"^#{2,3}\s+(\S.*)$", following)
        if not info.title_after_episode and below:
            meta["episode_title"] = _strip_emphasis(below.group(1))
            meta["series_title"] = _strip_emphasis(title[:episode_span(title)[0]])
    if h1 and episode and h1[0] != episode[0]:
        meta["series_title"] = h1[1]
    for follow in lines[index + 1:index + 8]:
        m = re.match(r"^\s*[*_]([^*_].*?)[*_]\s*$", follow)
        if m:
            meta["subtitle"] = m.group(1).strip()
            break
    return meta


def read_head(path: str, size: int = 4096) -> str:
    with open(path, "rb") as f:
        return f.read(size).decode("utf-8", errors="ignore")


def script_meta(path: str) -> dict:
    try:
        return parse_script_meta(read_head(path))
    except OSError:
        return parse_script_meta("")


def _archived(dirname: str) -> bool:
    """Hidden folders and the story DB's archive folders (old versions / duplicates)."""
    return dirname.startswith((".", "_Archive", "舊版_"))


def scan_scripts(directory: str, max_depth: int = 2) -> List[ScriptEntry]:
    entries = []
    if not directory or not os.path.isdir(directory):
        return entries
    for current, dirs, files in os.walk(directory):
        rel_dir = os.path.relpath(current, directory)
        depth = 0 if rel_dir == "." else rel_dir.count(os.sep) + 1
        dirs[:] = sorted(d for d in dirs if not _archived(d)) if depth < max_depth else []
        for name in files:
            if os.path.splitext(name)[1].lower() not in SCRIPT_EXTS:
                continue
            info = parse_name(name)
            if info.key is None:
                continue
            path = os.path.join(current, name)
            meta = script_meta(path)
            rel = os.path.relpath(path, directory).replace(os.sep, "/")
            entries.append(ScriptEntry(path, rel, info.key, meta["episode_title"] or info.title, os.path.getsize(path)))
    entries.sort(key=lambda e: (e.key.part or 0, e.key.ep, e.rel))
    return entries


# Root-level folders that only hold copies of the story DB.
_SKIP_TOP = ("backup", "temp")


def find_script_dirs(root: str, max_depth: int = 4) -> List[dict]:
    """Folders under root (relative, "/"-separated) that directly hold episode scripts, with their count.

    Skips hidden and archive folders, and root-level backup/temp copies. Used to pick a series' scripts_dir.
    """
    found = []
    for current, dirs, files in os.walk(root):
        rel = os.path.relpath(current, root)
        depth = 0 if rel == "." else rel.count(os.sep) + 1
        dirs[:] = sorted(d for d in dirs if not _archived(d) and not (depth == 0 and d.lower() in _SKIP_TOP)) \
            if depth < max_depth else []
        count = sum(1 for name in files
                    if os.path.splitext(name)[1].lower() in SCRIPT_EXTS and parse_name(name).key is not None)
        if count and rel != ".":
            found.append({"dir": rel.replace(os.sep, "/"), "episodes": count})
    found.sort(key=lambda d: d["dir"])
    return found


class ScriptsFeature:
    """Plugged into StudioService.extensions['scripts']; resolves the folder's scripts_dir safely."""

    def directory(self, service) -> Optional[str]:
        rel = (service.state().folder().get("scripts_dir") or "").strip()
        if not rel:
            return None
        try:
            return os.path.join(service.workspace.root, service.workspace.check_dir(rel))
        except ValueError:
            return None

    def entries(self, service) -> List[ScriptEntry]:
        directory = self.directory(service)
        return scan_scripts(directory) if directory else []

    def index(self, service):
        return [(e.key.id, e.path) for e in self.entries(service)]

    def resolve(self, service, rel: str) -> str:
        directory = self.directory(service)
        if not directory:
            raise ValueError("此資料夾尚未設定故事稿資料夾")
        path = os.path.realpath(os.path.join(directory, rel))
        if not path.startswith(os.path.realpath(directory) + os.sep) or not os.path.isfile(path) \
                or os.path.splitext(path)[1].lower() not in SCRIPT_EXTS:
            raise ValueError("找不到稿件")
        return path


_CAST_HEADING = re.compile(r"(?i)角色|人物|\bcharacters?\b|\bcast\b|roster|we follow")
_HEADING = re.compile(r"^(#{1,6})\s+(.*)$")
_TABLE_RULE = re.compile(r"^\|?\s*:?-{3,}")
_NAME_SPLIT = re.compile(r"\s*(?:、|，|,\s*(?:and\s+)?|\s+and\s+)\s*")


def _cast_item_name(text: str) -> str:
    text = text.strip()
    bold = re.match(r"\*\*(.+?)\*\*", text)
    name = bold.group(1) if bold else re.split(r"\s+[—–-]\s+|[：:（(]", text, maxsplit=1)[0]
    return name.strip().rstrip("：:").strip()


def parse_cast(text: str, limit: int = 20) -> list:
    """Character names from the script's cast section(s) ("登場人物", "本集角色", "Characters We Follow"…):
    the bold lead of list items (split on 、) or the first column of a table."""
    names, level, rows_seen = [], None, 0
    for line in text.splitlines():
        m = _HEADING.match(line)
        if m:
            depth = len(m.group(1))
            if _CAST_HEADING.search(m.group(2)):
                level, rows_seen = depth, 0
            elif level is not None and depth <= level:
                level = None
            continue
        if level is None:
            continue
        stripped = line.strip()
        if stripped.startswith("|"):
            rows_seen += 1
            if rows_seen == 1 or _TABLE_RULE.match(stripped):   # header row / separator
                continue
            found = _NAME_SPLIT.split(_cast_item_name(stripped.strip("|").split("|")[0]))
        elif re.match(r"^[-*+]\s+", stripped):
            found = _NAME_SPLIT.split(_cast_item_name(re.sub(r"^[-*+]\s+", "", stripped)))
        else:
            continue
        for name in (n.strip() for n in found):
            if name and name not in names:
                names.append(name)
    return names[:limit]
