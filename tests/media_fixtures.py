"""Synthetic media generated with ffmpeg for integration tests (never touches user files)."""
import os
import shutil
import subprocess

HAS_FFMPEG = shutil.which("ffmpeg") is not None and shutil.which("ffprobe") is not None


def make_tone(path, seconds, freq=440, codec_args=("-c:a", "aac")):
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
                    f"sine=frequency={freq}:duration={seconds}", *codec_args, path], check=True)
    return path


def make_image(path, size="640x360", color="navy"):
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
                    f"color=c={color}:s={size}", "-frames:v", "1", path], check=True)
    return path


def touch(path, data=b"x"):
    with open(path, "wb") as f:
        f.write(data)
    return path
