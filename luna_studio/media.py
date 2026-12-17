"""ffprobe wrapper with an in-memory cache keyed by (path, size, mtime)."""
import json
import os
import subprocess
import threading
from dataclasses import dataclass
from typing import Callable, Optional

IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".webp")
AUDIO_EXTS = (".m4a", ".mp3", ".wav", ".ogg", ".flac", ".aac")
VIDEO_EXTS = (".mp4",)
PARTIAL_SUFFIX = ".partial.mp4"


@dataclass(frozen=True)
class MediaInfo:
    duration: Optional[float]
    codec: Optional[str]
    width: Optional[int] = None
    height: Optional[int] = None


def _run_ffprobe(cmd):
    return subprocess.run(cmd, capture_output=True, text=True, timeout=60).stdout


def format_time(seconds) -> str:
    if seconds is None:
        return "--:--"
    seconds = int(round(seconds))
    h, m, s = seconds // 3600, (seconds % 3600) // 60, seconds % 60
    return f"{h:02d}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


class MediaProbe:
    def __init__(self, runner: Callable[[list], str] = _run_ffprobe):
        self._runner = runner
        self._cache = {}
        self._lock = threading.Lock()

    def probe(self, path: str) -> MediaInfo:
        try:
            st = os.stat(path)
        except OSError:
            return MediaInfo(None, None)
        key = (os.path.abspath(path), st.st_size, st.st_mtime_ns)
        with self._lock:
            if key in self._cache:
                return self._cache[key]
        info = self._probe_uncached(path)
        with self._lock:
            self._cache[key] = info
        return info

    def _probe_uncached(self, path: str) -> MediaInfo:
        cmd = ["ffprobe", "-v", "error", "-show_entries",
               "format=duration:stream=codec_type,codec_name,width,height", "-of", "json", path]
        try:
            data = json.loads(self._runner(cmd) or "{}")
        except (ValueError, OSError, subprocess.SubprocessError):
            return MediaInfo(None, None)
        try:
            duration = float(data.get("format", {}).get("duration"))
        except (TypeError, ValueError):
            duration = None
        streams = data.get("streams", [])
        audio = next((s for s in streams if s.get("codec_type") == "audio"), {})
        video = next((s for s in streams if s.get("codec_type") == "video"), {})
        return MediaInfo(duration, (audio.get("codec_name") or "").lower() or None,
                         video.get("width"), video.get("height"))
