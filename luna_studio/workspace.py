"""Work-folder handling with strict path safety: everything stays inside the root."""
import os
from dataclasses import dataclass, field
from typing import List

from .media import AUDIO_EXTS, IMAGE_EXTS, PARTIAL_SUFFIX, VIDEO_EXTS

_MEDIA_EXTS = IMAGE_EXTS + AUDIO_EXTS + VIDEO_EXTS


@dataclass
class FileEntry:
    name: str
    size: int
    mtime: float


@dataclass
class MediaListing:
    images: List[FileEntry] = field(default_factory=list)
    audios: List[FileEntry] = field(default_factory=list)
    videos: List[FileEntry] = field(default_factory=list)


def _inside(path: str, root: str) -> bool:
    return path == root or path.startswith(root.rstrip(os.sep) + os.sep)


class Workspace:
    def __init__(self, root: str, rel_dir: str = ""):
        self.root = os.path.realpath(root)
        self.rel_dir = ""
        if rel_dir:
            try:
                self.set_dir(rel_dir)
            except ValueError:
                pass

    @property
    def dir(self) -> str:
        return os.path.join(self.root, self.rel_dir) if self.rel_dir else self.root

    def check_dir(self, rel_dir: str) -> str:
        """Return the normalized relative path of a folder inside root, or raise ValueError."""
        target = os.path.realpath(os.path.join(self.root, rel_dir or ""))
        if not _inside(target, self.root):
            raise ValueError("資料夾必須位於工作根目錄內")
        if not os.path.isdir(target):
            raise ValueError("資料夾不存在")
        rel = os.path.relpath(target, self.root)
        return "" if rel == "." else rel

    def set_dir(self, rel_dir: str):
        self.rel_dir = self.check_dir(rel_dir)

    def resolve(self, name: str) -> str:
        """Absolute path of a file directly inside the current work folder."""
        if not name or name in (".", "..") or os.path.basename(name) != name or "/" in name or "\\" in name:
            raise ValueError(f"不合法的檔名: {name!r}")
        path = os.path.join(self.dir, name)
        if not _inside(os.path.realpath(path), self.root):
            raise ValueError("檔案必須位於工作根目錄內")
        return path

    def list_dirs(self, max_depth: int = 3) -> List[str]:
        found = []
        for current, dirs, files in os.walk(self.root):
            rel = os.path.relpath(current, self.root)
            depth = 0 if rel == "." else rel.count(os.sep) + 1
            dirs[:] = sorted(d for d in dirs if not d.startswith(".")) if depth < max_depth else []
            configured = ".luna_studio.json" in files  # a new season folder set up before any media arrives
            if rel != "." and (configured or any(os.path.splitext(f)[1].lower() in _MEDIA_EXTS for f in files)):
                found.append(rel.replace(os.sep, "/"))
        return found

    def list_media(self) -> MediaListing:
        listing = MediaListing()
        for name in sorted(os.listdir(self.dir)):
            path = os.path.join(self.dir, name)
            if name.startswith(".") or name.endswith(PARTIAL_SUFFIX) or not os.path.isfile(path):
                continue
            ext = os.path.splitext(name)[1].lower()
            st = os.stat(path)
            entry = FileEntry(name, st.st_size, st.st_mtime)
            if ext in IMAGE_EXTS:
                listing.images.append(entry)
            elif ext in AUDIO_EXTS:
                listing.audios.append(entry)
            elif ext in VIDEO_EXTS:
                listing.videos.append(entry)
        return listing
