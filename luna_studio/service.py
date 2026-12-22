"""Application use-cases shared by the web UI and the CLI.

The HTTP layer (server.py) and CLI only translate requests into these calls.
"""
import json
from datetime import datetime, timezone
import os
import shutil
from typing import BinaryIO, List, Optional

from .board import build_board
from .config import SettingsStore
from .ffmpeg_runner import render_to_file
from .jobs import JobQueue
from .quota import QuotaStore
from .media import MediaProbe, format_time
from .render import AudioSegment, plan_render
from .library import LibraryMixin, unique_name
from .pipeline import PipelineMixin
from .publish_pack import open_folder
from .publishing import PublishingMixin, YouTubeFeature
from .scripts import ScriptsFeature
from .state import STATE_FILE, ProjectState
from .workspace import Workspace

ROW_FIELDS = {"image", "intro", "outro", "script", "hidden", "meta"}


class StudioService(LibraryMixin, PublishingMixin, PipelineMixin):
    def __init__(self, root: str, settings: Optional[SettingsStore] = None,
                 probe: Optional[MediaProbe] = None, queue: Optional[JobQueue] = None):
        self.settings = settings or SettingsStore()
        self.probe = probe or MediaProbe()
        self.queue = queue or JobQueue()
        self.workspace = Workspace(root, self.settings.get().get("last_workdir", ""))
        self._states = {}
        self.extensions = {"scripts": ScriptsFeature()}  # optional features plug in here
        self.youtube = YouTubeFeature(self.settings.dir)
        self.quota_store = QuotaStore(self.settings.dir)
        self.folder_opener = open_folder  # swappable: tests must not open windows
        self.clock = lambda: datetime.now(timezone.utc)

    # ---- folders ----------------------------------------------------------
    def workdirs(self) -> dict:
        return {"root": self.workspace.root, "current": self.workspace.rel_dir,
                "dirs": self.workspace.list_dirs()}

    def set_workdir(self, rel_dir: str):
        self.workspace.set_dir(rel_dir)
        self.settings.update({"last_workdir": self.workspace.rel_dir})

    def state(self) -> ProjectState:
        directory = self.workspace.dir
        if directory not in self._states:
            self._states[directory] = ProjectState(os.path.join(directory, STATE_FILE))
        return self._states[directory]

    # ---- board ------------------------------------------------------------
    def script_index(self):
        """[(episode key id, absolute path)] for the folder's scripts directory."""
        scripts = self.extensions.get("scripts")
        return scripts.index(self) if scripts else []

    def board(self) -> dict:
        listing = self.workspace.list_media()
        snapshot = self.state().snapshot()
        feature = self.extensions.get("scripts")
        entries = feature.entries(self) if feature else []
        shared = self.workspace.list_shared()
        board = build_board(listing, snapshot, self.settings.get()["music_exts"],
                            [(e.key.id, e.path) for e in entries], self.render_key(), shared)
        by_path = {e.path: e for e in entries}
        sent = snapshot.get("scripts_sent", {})
        for p in board["pending"]:  # script heading instead of the file-name title; scripts-tab state
            entry = by_path.get(p["script"])
            if entry:
                p.update(title=entry.title, rel=entry.rel, sent=bool(sent.get(entry.rel)))
        board["files"] = {
            "images": [{"name": f.name, "size": f.size} for f in listing.images],
            "audios": self._audio_infos(listing.audios),
            "videos": [{"name": f.name, "size": f.size} for f in listing.videos],
        }
        # shared_assets/: offered in the cover/intro/outro pickers of every season; kept apart from
        # "files" so the Files tab never renames or deletes them from inside a season.
        board["shared"] = {"images": [{"name": f.name, "size": f.size} for f in shared.images],
                           "audios": self._audio_infos(shared.audios)}
        deferred = snapshot.get("deferred_uploads") or {}
        for row in board["stories"] + board["music"]:
            row["upload_deferred"] = row["id"] in deferred
        board["quota"] = self.quota_status(len(deferred))
        board["folder"] = self.state().folder()
        board["workdir"] = self.workspace.rel_dir
        return board

    def _audio_infos(self, entries) -> list:
        out = []
        for f in entries:
            info = self.probe.probe(self.workspace.resolve(f.name))
            out.append({"name": f.name, "size": f.size, "duration": format_time(info.duration),
                        "seconds": info.duration, "codec": info.codec or "unknown"})
        return out

    def render_key(self) -> str:
        """Settings that change the rendered video; part of each row's render signature."""
        s = self.settings.get()
        return json.dumps([s["render"], s["music"]], sort_keys=True)

    def find_row(self, row_id: str) -> dict:
        board = build_board(self.workspace.list_media(), self.state().snapshot(),
                            self.settings.get()["music_exts"], self.script_index(), self.render_key(),
                            self.workspace.list_shared())
        for row in board["stories"] + board["music"]:
            if row["id"] == row_id:
                return row
        raise ValueError(f"找不到集數：{row_id}")

    def _check_file(self, name):
        if name in (None, ""):
            return
        path = self.workspace.resolve(name)
        if not os.path.isfile(path):
            raise ValueError(f"檔案不存在：{name}")

    def update_row(self, row_id: str, patch: dict):
        unknown = set(patch) - ROW_FIELDS
        if unknown:
            raise ValueError(f"不可修改的欄位: {', '.join(sorted(unknown))}")
        for slot in ("image", "intro", "outro"):
            if slot in patch:
                self._check_file(patch[slot])
        if patch.get("script") not in (None, ""):
            if patch["script"] not in {path for _, path in self.script_index()}:
                raise ValueError("稿件必須位於此系列的故事稿資料夾內")
        if "meta" in patch and patch["meta"] is not None and not isinstance(patch["meta"], dict):
            raise ValueError("meta 必須是物件")
        self.state().update_row(row_id, patch)

    def set_role(self, filename: str, role):
        self._check_file(filename)
        self.state().set_role(filename, role)

    def update_folder(self, patch: dict):
        for slot in ("default_image", "default_intro", "default_outro"):
            if slot in patch:
                self._check_file(patch[slot])
        self.state().update_folder(patch)

    # ---- rendering --------------------------------------------------------
    def _segment(self, name: str) -> AudioSegment:
        path = self.workspace.resolve(name)
        info = self.probe.probe(path)
        return AudioSegment(path, info.duration, info.codec)

    def _render_task(self, directory: str, row_id: str):
        def run(ctx):
            # Re-resolve at run time so edits made while queued are honoured.
            if self.workspace.dir != directory:
                raise RuntimeError("工作資料夾已切換，請重新排入")
            row = self.find_row(row_id)
            if row.get("output_conflict"):
                raise ValueError(f"輸出檔名衝突：{row['output']}，請先將其中一個音檔改名")
            if not row["image"]:
                raise ValueError(f"{row_id} 沒有指定圖片")
            main = self._segment(row_id)
            intro = self._segment(row["intro"]) if row.get("intro") else None
            outro = self._segment(row["outro"]) if row.get("outro") else None
            output = self.workspace.resolve_own(row["output"])
            plan = plan_render(self.workspace.resolve(row["image"]), main, output,
                               self.settings.render_settings(), self.settings.music_settings(),
                               intro=intro, outro=outro)
            result = render_to_file(plan, output, ctx)
            self.state().update_row(row_id, {"rendered_sig": row["render_sig"]})
            return result
        return run

    def enqueue_render(self, row_ids: List[str]) -> List[str]:
        task_ids = []
        for row_id in row_ids:
            row = self.find_row(row_id)
            label = f"渲染 {row['ep']} {row['title']}".strip() if row["kind"] == "story" else f"音樂影片 {row['title']}"
            task_ids.append(self.queue.submit(label, self._render_task(self.workspace.dir, row_id),
                                              kind="render", meta={"row": row_id, "dir": self.workspace.rel_dir}))
        return task_ids

    def enqueue_manual(self, image: str, audios: List[str], intro: Optional[str] = None,
                       outro: Optional[str] = None) -> List[str]:
        """Legacy mode: one image for many audio files."""
        self._check_file(image)
        for name in list(audios) + [intro, outro]:
            self._check_file(name)
        if not image or not audios:
            raise ValueError("請選擇圖片與至少一個音檔")
        render, music = self.settings.render_settings(), self.settings.music_settings()
        directory = self.workspace.dir
        task_ids = []
        for name in audios:
            def run(ctx, name=name):
                if self.workspace.dir != directory:
                    raise RuntimeError("工作資料夾已切換，請重新排入")
                output = self.workspace.resolve_own(os.path.splitext(name)[0] + ".mp4")
                plan = plan_render(self.workspace.resolve(image), self._segment(name), output, render, music,
                                   intro=self._segment(intro) if intro else None,
                                   outro=self._segment(outro) if outro else None)
                return render_to_file(plan, output, ctx)
            task_ids.append(self.queue.submit(f"手動轉檔 {name}", run, kind="render"))
        return task_ids

    # ---- files ------------------------------------------------------------
    def save_upload(self, filename: str, stream: BinaryIO, length: int) -> str:
        name = unique_name(self.workspace.dir, os.path.basename(filename))
        path = self.workspace.resolve_own(name)
        remaining = length
        tmp = path + ".uploading"
        with open(tmp, "wb") as f:
            while remaining > 0:
                chunk = stream.read(min(1024 * 1024, remaining))
                if not chunk:
                    break
                f.write(chunk)
                remaining -= len(chunk)
        if remaining:
            os.remove(tmp)
            raise ValueError("上傳中斷")
        os.replace(tmp, path)
        return name

    def delete_file(self, filename: str):
        path = self.workspace.resolve_own(filename)
        if not os.path.isfile(path):
            raise ValueError("檔案不存在")
        os.remove(path)

    def file_path(self, filename: str) -> str:
        path = self.workspace.resolve(filename)
        if not os.path.isfile(path):
            raise FileNotFoundError(filename)
        return path

def check_dependencies():
    missing = [c for c in ("ffmpeg", "ffprobe") if shutil.which(c) is None]
    if missing:
        raise SystemExit(f"缺少必要程式：{', '.join(missing)}（請執行 sudo apt install ffmpeg）")
