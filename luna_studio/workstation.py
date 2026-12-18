"""Workstation commands behind run.sh: story-DB sync with Google Drive, safe GitHub backup, venv refresh.

Subprocess runners are injectable so everything is unit-tested without rclone or network access.
"""
import hashlib
import os
import shutil
import subprocess
import sys
from typing import Callable, List, Optional

from . import gitguard

DEFAULT_REMOTE = "gdrive:故事資料庫_Story_Projects"
# Never send these to Drive: tool backups/temp files (e.g. bible --log keeps PROJECT_MEMORY.md.bak).
SYNC_EXCLUDES = ("*.docx", "*.bak", "*.tmp", "*.partial*", ".~lock*", ".DS_Store")


def _sha(path: str) -> str:
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def requirements_changed(req_path: str, stamp_path: str) -> bool:
    try:
        with open(stamp_path, encoding="utf-8") as f:
            return f.read().strip() != _sha(req_path)
    except OSError:
        return True


def stamp_requirements(req_path: str, stamp_path: str) -> None:
    with open(stamp_path, "w", encoding="utf-8") as f:
        f.write(_sha(req_path) + "\n")


def bisync_argv(local: str, remote: str, dry_run: bool = False) -> List[str]:
    argv = ["rclone", "bisync", local, remote, "--drive-skip-gdocs"]
    for pattern in SYNC_EXCLUDES:
        argv += ["--exclude", pattern]
    return argv + (["--dry-run"] if dry_run else [])


def sync(local: str, remote: str = DEFAULT_REMOTE, dry_run: bool = False,
         runner: Callable = subprocess.run, which: Callable = shutil.which) -> dict:
    if which("rclone") is None:
        raise ValueError("找不到 rclone（請先安裝並設定 gdrive 遠端）")
    if not os.path.isdir(local):
        raise ValueError(f"找不到故事資料庫：{local}")
    argv = bisync_argv(local, remote, dry_run)
    code = runner(argv).returncode
    return {"ok": code == 0, "code": code, "argv": argv, "dry_run": dry_run}


def _git(repo: str, *args, check: bool = True) -> str:
    return subprocess.run(["git", "-C", repo, *args], check=check, capture_output=True, text=True).stdout


def backup(repo: str, test_argv: Optional[List[str]] = None, runner: Callable = subprocess.run) -> dict:
    """Guard the whole tree → run tests → push unpushed commits. Never commits anything itself."""
    problems = gitguard.scan_tree(repo)
    if problems:
        return {"ok": False, "stage": "guard", "problems": problems}
    test_argv = test_argv or [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-q"]
    if runner(test_argv, cwd=repo).returncode != 0:
        return {"ok": False, "stage": "tests", "problems": []}
    uncommitted = [line[3:] for line in _git(repo, "status", "--porcelain").splitlines() if line.strip()]
    branch = _git(repo, "rev-parse", "--abbrev-ref", "HEAD").strip()
    upstream = _git(repo, "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}", check=False).strip() \
        or f"origin/{branch}"
    ahead = int(_git(repo, "rev-list", "--count", f"{upstream}..HEAD", check=False).strip() or 0)
    if ahead:
        push = subprocess.run(["git", "-C", repo, "push", "origin", f"HEAD:{branch}"], capture_output=True, text=True)
        if push.returncode != 0:
            return {"ok": False, "stage": "push", "problems": [], "error": push.stderr.strip()[-500:]}
    return {"ok": True, "stage": "done", "pushed": ahead, "uncommitted": uncommitted, "problems": []}
