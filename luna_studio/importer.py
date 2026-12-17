"""Import NotebookLM / Gemini downloads into the work folder with standard names."""
import os
import re
import time
from typing import Iterable, List, Set

from .media import AUDIO_EXTS, IMAGE_EXTS
from .naming import parse_name

_UNSAFE = re.compile(r'[\\/:*?"<>|\x00-\x1f]+')


def build_import_name(label: str, title: str, ext: str) -> str:
    parts = [_UNSAFE.sub(" ", p) for p in (label or "", title or "")]
    parts = [re.sub(r"\s+", " ", p).strip(" .") for p in parts]
    stem = " ".join(p for p in parts if p) or "untitled"
    return stem + ext.lower()


def fingerprint(name: str, size: int, mtime: float) -> str:
    return f"{name}|{size}|{int(mtime)}"


def default_role(ext: str, music_exts: Iterable[str]) -> str:
    if ext in IMAGE_EXTS:
        return "image"
    return "music" if ext in tuple(music_exts) else "narration"


def scan_downloads(directory: str, days: float, imported: Set[str], music_exts: Iterable[str]) -> List[dict]:
    if not directory or not os.path.isdir(directory):
        return []
    music_exts = list(music_exts)
    cutoff = time.time() - float(days) * 86400
    out = []
    for name in os.listdir(directory):
        path = os.path.join(directory, name)
        ext = os.path.splitext(name)[1].lower()
        if ext not in IMAGE_EXTS + AUDIO_EXTS or not os.path.isfile(path) or name.startswith("."):
            continue
        st = os.stat(path)
        fp = fingerprint(name, st.st_size, st.st_mtime)
        if st.st_mtime < cutoff or fp in imported:
            continue
        info = parse_name(name)
        out.append({"name": name, "size": st.st_size, "mtime": st.st_mtime, "ext": ext,
                    "role": default_role(ext, music_exts), "key": info.key.id if info.key else None,
                    "label": info.key.display if info.key else "", "title": info.title, "fingerprint": fp})
    out.sort(key=lambda e: e["mtime"], reverse=True)
    return out
