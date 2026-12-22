"""Publish pack: everything a manual YouTube Studio upload needs, in one folder. Never calls the YouTube API."""
import os
import re
import shutil
import subprocess
import sys
import urllib.parse

from .media import make_thumbnail
from .workspace import PACK_DIRNAME  # noqa: F401  (re-exported: the folder name belongs to the workspace layout)

TEXT_NAME = "上架資料.txt"
_ID = re.compile(r"[A-Za-z0-9_-]{11}")
_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com", "studio.youtube.com"}


# ---- pure -------------------------------------------------------------------
def parse_video_id(text: str) -> str:
    """Video id from a pasted YouTube / YouTube Studio link (or a bare id); ValueError if it is neither."""
    text = (text or "").strip()
    if _ID.fullmatch(text):
        return text
    url = urllib.parse.urlparse(text if "://" in text else "https://" + text)
    parts = [p for p in url.path.split("/") if p]
    found = ""
    if url.hostname == "youtu.be" and parts:
        found = parts[0]
    elif url.hostname in _HOSTS:
        if parts[:1] == ["watch"]:
            found = urllib.parse.parse_qs(url.query).get("v", [""])[0]
        elif len(parts) >= 2 and parts[0] in ("shorts", "live", "embed", "video"):
            found = parts[1]
    if not _ID.fullmatch(found):
        raise ValueError("這不是 YouTube 影片網址，請貼上像 https://youtu.be/… 的連結")
    return found


def tags_text(meta: dict) -> str:
    return ",".join(meta["tags"])


def pack_text(meta: dict) -> str:
    return (f"【標題】\n{meta['title']}\n\n【說明】\n{meta['description']}\n\n"
            f"【標籤】\n{tags_text(meta)}\n")


# ---- files ------------------------------------------------------------------
def _place_video(video: str, target: str):
    """Hard link (no extra disk space); copy when the file system cannot link."""
    temp = target + ".tmp"
    if os.path.exists(temp):
        os.remove(temp)
    try:
        os.link(video, temp)
    except OSError:
        shutil.copy2(video, temp)
    os.replace(temp, target)
    if os.path.exists(temp):  # rename() is a no-op when both names already are the same file
        os.remove(temp)


def build_pack(video: str, image, meta: dict, folder: str) -> list:
    """(Re)create the pack for one episode; returns warnings."""
    os.makedirs(folder, exist_ok=True)
    name = os.path.basename(video)
    _place_video(video, os.path.join(folder, name))
    with open(os.path.join(folder, TEXT_NAME), "w", encoding="utf-8") as f:
        f.write(pack_text(meta))
    thumb = os.path.join(folder, os.path.splitext(name)[0] + ".jpg")
    if os.path.exists(thumb):
        os.remove(thumb)  # never leave the previous cover behind
    if not image:
        return ["這一集沒有圖片，所以沒有縮圖"]
    try:
        make_thumbnail(image, thumb)
    except (OSError, RuntimeError, subprocess.SubprocessError):
        if os.path.exists(thumb):
            os.remove(thumb)
        return ["縮圖產生失敗，請在 YouTube Studio 手動選擇圖片"]
    return []


def open_folder(path: str):
    """Show a folder in the desktop file manager; OSError when that is not possible."""
    if sys.platform == "win32":
        os.startfile(path)
        return
    proc = subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", path], stdin=subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    try:
        code = proc.wait(timeout=2)
    except subprocess.TimeoutExpired:
        return  # still running: the file manager itself
    if code:
        raise OSError(f"無法開啟資料夾（{code}）")
