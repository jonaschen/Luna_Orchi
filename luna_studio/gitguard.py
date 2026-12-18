"""Git guard for the PUBLIC repo: only tool code may be committed or pushed.

Rules (pure functions, unit-tested): the path must be on the whitelist (same as .gitignore), must not be media,
an archive or a secrets file, must be ≤ 500 KB, and its text must not contain OAuth/API secrets.
`git add -f` bypasses .gitignore but not this guard. Hooks: pre-commit checks staged files,
pre-push checks the whole tree at HEAD.
"""
import os
import re
import stat
import subprocess
from typing import List, Tuple

MAX_BYTES = 500 * 1024
ALLOWED_FILES = {".gitignore", "podcast_ui.py", "m4a_to_video.py", "README.md", "requirements.txt",
                 "requirements-dev.txt", "run.sh", "CLAUDE.md"}
ALLOWED_PREFIXES = ("luna_studio/", "tests/", "docs/", ".claude/skills/", ".github/")
MEDIA_EXTS = {".m4a", ".mp3", ".wav", ".aac", ".flac", ".ogg", ".mp4", ".mov", ".mkv", ".webm",
              ".png", ".jpg", ".jpeg", ".webp", ".gif", ".epub"}
ARCHIVE_EXTS = {".zip", ".tar", ".gz", ".tgz", ".7z", ".rar", ".docx", ".pdf"}
_SECRET_FILE_RE = re.compile(r"(^|/)(client_secret[^/]*\.json|[^/]*token[^/]*\.json|\.env)$", re.I)
# Each pattern needs a real token-like tail, so documentation and this file's own source never match.
_SECRET_RES = [
    ("Google OAuth client secret", re.compile(r"GOCSPX-[A-Za-z0-9_\-]{20,}")),
    ("Google access token", re.compile(r"ya29\.[A-Za-z0-9_\-]{20,}")),
    ("Google API key", re.compile(r"AIza[0-9A-Za-z_\-]{35}")),
    ("refresh_token", re.compile(r"[\"']refresh_token[\"']\s*:\s*[\"'][^\"'\s]{10,}[\"']")),
    ("client_secret", re.compile(r"[\"']client_secret[\"']\s*:\s*[\"'][^\"'\s]{10,}[\"']")),
    ("private key", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----")),
]
HOOK_MARK = "# luna-studio-guard"
HOOKS = {"pre-commit": "--staged", "pre-push": "--tree"}


# ---- pure -----------------------------------------------------------------
def check_path(path: str, size: int) -> List[str]:
    path = path.replace("\\", "/")
    problems = []
    if path not in ALLOWED_FILES and not path.startswith(ALLOWED_PREFIXES):
        problems.append("不在白名單內（公開 repo 只放工具程式碼）")
    ext = os.path.splitext(path)[1].lower()
    if ext in MEDIA_EXTS:
        problems.append("媒體檔不可提交")
    elif ext in ARCHIVE_EXTS:
        problems.append("封存檔／文件檔不可提交")
    if _SECRET_FILE_RE.search(path):
        problems.append("金鑰／權杖檔不可提交")
    if size > MAX_BYTES:
        problems.append(f"檔案 {size // 1024} KB 超過上限 {MAX_BYTES // 1024} KB")
    return problems


def check_content(text: str) -> List[str]:
    return [f"疑似 {name}" for name, rx in _SECRET_RES if rx.search(text)]


# ---- git I/O ----------------------------------------------------------------
def _git(repo: str, *args) -> bytes:
    return subprocess.run(["git", "-C", repo, *args], check=True, capture_output=True).stdout


def _check(repo: str, path: str, size: int, spec: str) -> List[str]:
    problems = check_path(path, size)
    if size <= MAX_BYTES:
        text = _git(repo, "cat-file", "-p", spec).decode("utf-8", errors="ignore")
        problems += check_content(text)
    return problems


def scan_staged(repo: str) -> List[Tuple[str, List[str]]]:
    names = _git(repo, "diff", "--cached", "--name-only", "-z", "--diff-filter=ACMR").decode().split("\0")
    out = []
    for path in filter(None, names):
        size = int(_git(repo, "cat-file", "-s", f":{path}").strip() or 0)
        problems = _check(repo, path, size, f":{path}")
        if problems:
            out.append((path, problems))
    return out


def scan_tree(repo: str, ref: str = "HEAD") -> List[Tuple[str, List[str]]]:
    out = []
    for entry in filter(None, _git(repo, "ls-tree", "-r", "-z", "--long", ref).decode().split("\0")):
        meta, path = entry.split("\t", 1)
        _mode, kind, sha, size = meta.split()
        if kind != "blob":
            continue
        problems = _check(repo, path, int(size), sha)
        if problems:
            out.append((path, problems))
    return out


def install_hooks(repo: str) -> dict:
    """Write pre-commit / pre-push hooks; never overwrite a hook that is not ours."""
    hooks_dir = _git(repo, "rev-parse", "--git-path", "hooks").decode().strip()
    if not os.path.isabs(hooks_dir):
        hooks_dir = os.path.join(repo, hooks_dir)
    os.makedirs(hooks_dir, exist_ok=True)
    result = {"installed": [], "skipped": []}
    for name, flag in HOOKS.items():
        path = os.path.join(hooks_dir, name)
        if os.path.exists(path):
            with open(path, encoding="utf-8", errors="ignore") as f:
                if HOOK_MARK not in f.read():
                    result["skipped"].append(name)
                    continue
        with open(path, "w", encoding="utf-8") as f:
            f.write(f'#!/bin/sh\n{HOOK_MARK}\ncd "$(git rev-parse --show-toplevel)" || exit 1\n'
                    f"exec python3 -m luna_studio guard {flag}\n")
        os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        result["installed"].append(name)
    return result
