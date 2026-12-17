"""Application use-cases shared by the web UI and the CLI.

The HTTP layer (server.py) and CLI only translate requests into these calls.
"""
import os
import shutil
from typing import BinaryIO, List, Optional

from .board import build_board
from .config import SettingsStore
from .ffmpeg_runner import render_to_file
from . import importer
from .jobs import JobQueue
from .media import MediaProbe, format_time
from .render import AudioSegment, plan_render
from .scripts import ScriptsFeature, parse_script_meta
from .state import STATE_FILE, ProjectState
from .workspace import Workspace

ROW_FIELDS = {"image", "intro", "outro", "script", "hidden", "meta"}


def unique_name(directory: str, name: str) -> str:
    stem, ext = os.path.splitext(name)
    candidate, n = name, 2
    while os.path.exists(os.path.join(directory, candidate)):
        candidate = f"{stem} ({n}){ext}"
        n += 1
    return candidate


class StudioService:
    def __init__(self, root: str, settings: Optional[SettingsStore] = None,
                 probe: Optional[MediaProbe] = None, queue: Optional[JobQueue] = None):
        self.settings = settings or SettingsStore()
        self.probe = probe or MediaProbe()
        self.queue = queue or JobQueue()
        self.workspace = Workspace(root, self.settings.get().get("last_workdir", ""))
        self._states = {}
        self.extensions = {"scripts": ScriptsFeature()}  # optional features plug in here (youtube…)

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
        board = build_board(listing, self.state().snapshot(), self.settings.get()["music_exts"],
                            self.script_index())
        audios = []
        for f in listing.audios:
            info = self.probe.probe(os.path.join(self.workspace.dir, f.name))
            audios.append({"name": f.name, "size": f.size, "duration": format_time(info.duration),
                           "seconds": info.duration, "codec": info.codec or "unknown"})
        board["files"] = {
            "images": [{"name": f.name, "size": f.size} for f in listing.images],
            "audios": audios,
            "videos": [{"name": f.name, "size": f.size} for f in listing.videos],
        }
        board["folder"] = self.state().folder()
        board["workdir"] = self.workspace.rel_dir
        return board

    def find_row(self, row_id: str) -> dict:
        board = build_board(self.workspace.list_media(), self.state().snapshot(),
                            self.settings.get()["music_exts"], self.script_index())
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
            if not row["image"]:
                raise ValueError(f"{row_id} 沒有指定圖片")
            main = self._segment(row_id)
            intro = self._segment(row["intro"]) if row.get("intro") else None
            outro = self._segment(row["outro"]) if row.get("outro") else None
            output = self.workspace.resolve(row["output"])
            plan = plan_render(self.workspace.resolve(row["image"]), main, output,
                               self.settings.render_settings(), self.settings.music_settings(),
                               intro=intro, outro=outro)
            return render_to_file(plan, output, ctx)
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
        task_ids = []
        for name in audios:
            def run(ctx, name=name):
                output = self.workspace.resolve(os.path.splitext(name)[0] + ".mp4")
                plan = plan_render(self.workspace.resolve(image), self._segment(name), output, render, music,
                                   intro=self._segment(intro) if intro else None,
                                   outro=self._segment(outro) if outro else None)
                return render_to_file(plan, output, ctx)
            task_ids.append(self.queue.submit(f"手動轉檔 {name}", run, kind="render"))
        return task_ids

    # ---- files ------------------------------------------------------------
    def save_upload(self, filename: str, stream: BinaryIO, length: int) -> str:
        name = unique_name(self.workspace.dir, os.path.basename(filename))
        path = self.workspace.resolve(name)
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
        path = self.workspace.resolve(filename)
        if not os.path.isfile(path):
            raise ValueError("檔案不存在")
        os.remove(path)

    def file_path(self, filename: str) -> str:
        path = self.workspace.resolve(filename)
        if not os.path.isfile(path):
            raise FileNotFoundError(filename)
        return path


    # ---- story scripts (NotebookLM prep) -------------------------------------
    def list_scripts(self) -> list:
        feature = self.extensions["scripts"]
        sent = self.state().snapshot().get("scripts_sent", {})
        board = self.board()
        narrated = {r["key"] for r in board["stories"] if r["key"]}
        narrated_eps = {r["key"].split("-")[-1] for r in board["stories"] if r["key"]}
        out = []
        for e in feature.entries(self):
            out.append({"rel": e.rel, "key": e.key.id, "ep": e.key.label, "title": e.title, "size": e.size,
                        "sent": bool(sent.get(e.rel)),
                        "has_narration": e.key.id in narrated or e.key.label in narrated_eps})
        return out

    def read_script(self, rel: str) -> dict:
        path = self.extensions["scripts"].resolve(self, rel)
        with open(path, encoding="utf-8", errors="replace") as f:
            text = f.read()
        return dict(parse_script_meta(text), text=text, rel=rel)

    def mark_script_sent(self, rel: str, sent: bool):
        self.extensions["scripts"].resolve(self, rel)
        self.state().set_script_sent(rel, bool(sent))

    # ---- downloads import ----------------------------------------------------
    def scan_downloads(self) -> list:
        s = self.settings.get()
        imported = set(self.state().snapshot().get("imported", []))
        return importer.scan_downloads(s["downloads_dir"], s["import_days"], imported, s["music_exts"])

    def import_downloads(self, items: list) -> list:
        s = self.settings.get()
        source_dir = s["downloads_dir"]
        available = {e["name"]: e for e in importer.scan_downloads(source_dir, 3650, set(), s["music_exts"])}
        done = []
        for item in items:
            name = item.get("name", "")
            if os.path.basename(name) != name or name not in available:
                raise ValueError(f"下載資料夾中找不到：{name}")
            entry = available[name]
            target = unique_name(self.workspace.dir, importer.build_import_name(item.get("label", ""), item.get("title", ""), entry["ext"]))
            dest = self.workspace.resolve(target)
            src = os.path.join(source_dir, name)
            if item.get("action") == "copy":
                shutil.copy2(src, dest)
            else:
                shutil.move(src, dest)
            role = item.get("role")
            if role in ("narration", "music") and role != importer.default_role(entry["ext"], s["music_exts"]):
                self.state().set_role(target, role)
            self.state().add_imported(entry["fingerprint"])
            done.append(target)
        return done



def check_dependencies():
    missing = [c for c in ("ffmpeg", "ffprobe") if shutil.which(c) is None]
    if missing:
        raise SystemExit(f"缺少必要程式：{', '.join(missing)}（請執行 sudo apt install ffmpeg）")
