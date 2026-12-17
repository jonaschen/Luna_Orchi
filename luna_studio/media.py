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


THUMB_MAX_BYTES = 2 * 1024 * 1024


def make_thumbnail(image: str, output: str, pad_color: str = "black") -> str:
    """1280x720 JPEG under YouTube's 2 MB limit (letterboxed, never cropped)."""
    for quality in (2, 5, 10, 20):
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", image, "-frames:v", "1", "-vf",
                        "scale=1280:720:force_original_aspect_ratio=decrease,"
                        f"pad=1280:720:(ow-iw)/2:(oh-ih)/2:color={pad_color}",
                        "-q:v", str(quality), output], check=True, capture_output=True, timeout=60)
        if os.path.getsize(output) <= THUMB_MAX_BYTES:
            return output
    raise RuntimeError("縮圖無法壓到 2MB 以下")
