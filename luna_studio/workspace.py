"""Work-folder handling with strict path safety: everything stays inside the root."""
import os
from dataclasses import dataclass, field
from typing import List

from .media import AUDIO_EXTS, IMAGE_EXTS, PARTIAL_SUFFIX, VIDEO_EXTS

_MEDIA_EXTS = IMAGE_EXTS + AUDIO_EXTS + VIDEO_EXTS
SHARED_DIRNAME = "shared_assets"   # at the root: intro/outro/cover usable from every season
PACK_DIRNAME = "上架資料包"        # inside a season: generated publish packs, never a work folder
SHARED_PREFIX = "shared:"          # a file name with this prefix refers to SHARED_DIRNAME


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

    @property
    def shared_dir(self) -> str:
        return os.path.join(self.root, SHARED_DIRNAME)

    def resolve(self, name: str) -> str:
        """Absolute path of a file directly inside the current work folder (or `shared:` → shared_assets)."""
        if name and name.startswith(SHARED_PREFIX):
            return self._resolve_in(self.shared_dir, name[len(SHARED_PREFIX):])
        return self._resolve_in(self.dir, name)

    def resolve_own(self, name: str) -> str:
        """Like resolve, but only the season's own files: for anything that writes, renames or deletes."""
        if name and name.startswith(SHARED_PREFIX):
            raise ValueError("共用素材（shared_assets）只能選用，不能在季資料夾裡修改或刪除")
        return self._resolve_in(self.dir, name)

    def _resolve_in(self, directory: str, name: str) -> str:
        if not name or name in (".", "..") or os.path.basename(name) != name or "/" in name or "\\" in name:
            raise ValueError(f"不合法的檔名: {name!r}")
        path = os.path.join(directory, name)
        if not _inside(os.path.realpath(path), self.root):
            raise ValueError("檔案必須位於工作根目錄內")
        return path

    def list_dirs(self, max_depth: int = 3) -> List[str]:
        found = []
        for current, dirs, files in os.walk(self.root):
            rel = os.path.relpath(current, self.root)
            depth = 0 if rel == "." else rel.count(os.sep) + 1
            dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d != PACK_DIRNAME
                             and not (depth == 0 and d == SHARED_DIRNAME)) if depth < max_depth else []
            configured = ".luna_studio.json" in files  # a new season folder set up before any media arrives
            if rel != "." and (configured or any(os.path.splitext(f)[1].lower() in _MEDIA_EXTS for f in files)):
                found.append(rel.replace(os.sep, "/"))
        return found

    def list_media(self) -> MediaListing:
        return self._list(self.dir, "")

    def list_shared(self) -> MediaListing:
        """Images and audio in shared_assets/, named with SHARED_PREFIX (videos are not shared)."""
        if not os.path.isdir(self.shared_dir) or os.path.realpath(self.shared_dir) == os.path.realpath(self.dir):
            return MediaListing()
        listing = self._list(self.shared_dir, SHARED_PREFIX)
        listing.videos = []
        return listing

    def _list(self, directory: str, prefix: str) -> MediaListing:
        listing = MediaListing()
        for name in sorted(os.listdir(directory)):
            path = os.path.join(directory, name)
            if name.startswith(".") or name.endswith(PARTIAL_SUFFIX) or not os.path.isfile(path):
                continue
            ext = os.path.splitext(name)[1].lower()
            st = os.stat(path)
            entry = FileEntry(prefix + name, st.st_size, st.st_mtime)
            if ext in IMAGE_EXTS:
                listing.images.append(entry)
            elif ext in AUDIO_EXTS:
                listing.audios.append(entry)
            elif ext in VIDEO_EXTS:
                listing.videos.append(entry)
        return listing
