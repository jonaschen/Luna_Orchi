"""YouTube publishing use-cases (mixed into StudioService)."""
import datetime
import hashlib
import os

from .media import make_thumbnail
from .metadata import build_metadata, format_chapters
from .narration_text import synopsis
from .render import audio_timeline
from .publish_pack import build_pack, parse_video_id, tags_text
from .quota import DEFAULT_DAILY_LIMIT, allowance, next_reset, used_today
from .schedule import schedule_times
from .scripts import parse_cast, parse_script_meta
from .workspace import PACK_DIRNAME
from .youtube import GoogleBackend, YouTubeAuth, YouTubeUploader


class YouTubeFeature:
    """Holds OAuth state; backend_factory is swappable (tests inject a fake backend)."""

    def __init__(self, config_dir: str):
        self.config_dir = config_dir
        self.auth = YouTubeAuth(config_dir)
        self.backend_factory = lambda: GoogleBackend(self.auth)

    def uploader(self) -> YouTubeUploader:
        return YouTubeUploader(self.backend_factory())


class PublishingMixin:
    """Requires: find_row, state, settings, workspace, queue, youtube, enqueue_render."""


    def schedule_rows(self, row_ids: list, start: str, every_days: int) -> dict:
        """Give the chosen story rows publishAt times in episode order; rows already on YouTube are skipped."""
        wanted = set(row_ids)
        rows = [r for r in self.board()["stories"] if r["id"] in wanted]  # board order = episode order
        missing = wanted - {r["id"] for r in rows}
        if missing:
            raise ValueError(f"找不到集數：{', '.join(sorted(missing))}")
        uploaded = [r["id"] for r in rows if (r.get("youtube") or {}).get("video_id")]
        todo = [r for r in rows if r["id"] not in uploaded]
        times = schedule_times(start, every_days, len(todo))
        for row, when in zip(todo, times):
            self.state().update_row(row["id"], {"meta": {"publish_at": when}})
        return {"scheduled": [{"id": r["id"], "publish_at": t} for r, t in zip(todo, times)],
                "skipped_uploaded": uploaded}

    def clear_schedule(self, row_ids: list):
        for row_id in row_ids:
            self.state().update_row(row_id, {"meta": {"publish_at": None}})

    def preview_metadata(self, row_id: str) -> dict:
        row = self.find_row(row_id)
        script = self._script_details(row["script"]) if row.get("script") else {}
        return build_metadata(row, self.state().folder(), self.settings.get()["youtube"], script,
                              self._chapters(row, script.get("episode_title") or row.get("title", "")))

    # ---- manual publishing (publish pack; no YouTube API) --------------------------
    def _pack_folder(self, row: dict) -> str:
        return os.path.join(self.workspace.dir, PACK_DIRNAME, os.path.splitext(row["output"])[0])

    def publish_pack(self, row_id: str) -> dict:
        row, meta = self.find_row(row_id), self.preview_metadata(row_id)
        return {"id": row_id, "title": meta["title"], "description": meta["description"], "tags": tags_text(meta),
                "privacy": meta["privacy"], "publish_at": meta["publish_at"], "made_for_kids": meta["made_for_kids"],
                "render_status": row["render_status"], "youtube": row["youtube"], "folder": self._pack_folder(row)}

    def create_publish_pack(self, row_id: str) -> dict:
        """Collect video, thumbnail and text in one folder and show it in the file manager."""
        row = self.find_row(row_id)
        if row["output_conflict"]:
            raise ValueError(f"輸出檔名衝突：{row['output']}，請先將其中一個音檔改名")
        if row["render_status"] == "none":
            raise ValueError("影片尚未渲染")
        folder = self._pack_folder(row)
        image = self.workspace.resolve(row["image"]) if row.get("image") else None
        warnings = build_pack(self.workspace.resolve_own(row["output"]), image, self.preview_metadata(row_id), folder)
        try:
            self.folder_opener(folder)
            opened = True
        except OSError:
            opened = False
        return {"folder": folder, "opened": opened, "warnings": warnings}

    def record_published(self, row_id: str, url: str):
        """Remember the link of a video uploaded by hand; an empty link clears the record."""
        row = self.find_row(row_id)
        if not (url or "").strip():
            self.state().update_row(row_id, {"youtube": None})
            return
        video_id = parse_video_id(url)
        board = self.board()
        for other in board["stories"] + board["music"]:
            if other["id"] != row_id and (other.get("youtube") or {}).get("video_id") == video_id:
                raise ValueError(f"這個網址已經記在 {other['ep']} {other['title']}，請確認有沒有貼錯")
        meta = self.preview_metadata(row_id)
        self.state().update_row(row["id"], {"youtube": {
            "video_id": video_id, "url": f"https://youtu.be/{video_id}", "title": meta["title"],
            "privacy": meta["privacy"], "publish_at": meta["publish_at"], "manual": True,
            "uploaded_at": datetime.datetime.now().isoformat(timespec="seconds")}})
        self.state().set_deferred(row_id, False)

    @staticmethod
    def _script_details(path: str) -> dict:
        """Heading meta + synopsis + cast for the description template ({synopsis} {cast})."""
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                text = f.read()
        except OSError:
            return {}
        return dict(parse_script_meta(text), synopsis=synopsis(text), cast=parse_cast(text))

    def _chapters(self, row: dict, title: str) -> str:
        """{chapters}: intro / story / outro start times of the video as rendered (YouTube rules or "")."""
        if row.get("kind") != "story":
            return ""
        durations = {}
        for slot, name in (("main", row["id"]), ("intro", row.get("intro")), ("outro", row.get("outro"))):
            if name:
                durations[slot] = self.probe.probe(self.workspace.resolve(name)).duration
        if not durations.get("main") or any(d is None for d in durations.values()):
            return ""
        timeline = audio_timeline(durations["main"], self.settings.music_settings(),
                                  durations.get("intro"), durations.get("outro"))
        return format_chapters(timeline, title)

    def _upload_task(self, directory: str, row_id: str):
        def run(ctx):
            if self.workspace.dir != directory:
                raise RuntimeError("工作資料夾已切換，請重新排入")
            row = self.find_row(row_id)
            if row["render_status"] == "none":
                raise ValueError("影片尚未渲染")
            limit = self._upload_limit()
            if limit and used_today(self.quota_store.log(), self.clock()) >= limit:
                self._defer(row_id)                  # quota used meanwhile (e.g. by another folder)
                ctx.set_progress(100, "今日上傳配額已用完，延到配額重置後")
                return {"deferred": True}
            meta = self.preview_metadata(row_id)
            video = self.workspace.resolve(row["output"])
            thumb = None
            if row.get("image"):
                cache = os.path.join(self.youtube.config_dir, "thumbs")
                os.makedirs(cache, exist_ok=True)
                digest = hashlib.sha1(self.workspace.resolve(row["image"]).encode("utf-8")).hexdigest()[:16]
                thumb = make_thumbnail(self.workspace.resolve(row["image"]), os.path.join(cache, digest + ".jpg"))
            self.quota_store.record(self.clock())   # counts even if the upload fails: the API call costs quota
            ctx.set_progress(0, "上傳中…")
            result = self.youtube.uploader().upload(
                video, meta, thumb, on_progress=lambda p: ctx.set_progress(p, f"上傳 {p:.0f}%"),
                check_cancel=ctx.check_cancelled)
            self.state().update_row(row_id, {"youtube": {
                "video_id": result["video_id"], "url": result["url"], "title": meta["title"],
                "privacy": meta["privacy"], "publish_at": meta["publish_at"],
                "uploaded_at": datetime.datetime.now().isoformat(timespec="seconds")}})
            return result
        return run

    def _check_not_uploaded(self, rows, force: bool):
        """Refuse rows already uploaded, or with an upload still queued/running (even with force)."""
        pending = {t["meta"].get("row") for t in self.queue.snapshot()
                   if t["kind"] == "upload" and t["status"] in ("queued", "running")
                   and t["meta"].get("dir") == self.workspace.rel_dir}
        busy = [r["id"] for r in rows if r["id"] in pending]
        if busy:
            raise ValueError("以下集數已在上傳佇列中：" + "、".join(busy))
        done = [r["id"] for r in rows if r.get("youtube") and r["youtube"].get("video_id")]
        if done and not force:
            raise ValueError("以下集數已上傳過（如要重複上傳請勾選強制）：" + "、".join(done))

    # ---- daily YouTube quota (S13-3) ---------------------------------------------
    def _upload_limit(self) -> int:
        return int(self.settings.get()["youtube"].get("daily_upload_limit", DEFAULT_DAILY_LIMIT) or 0)

    def _uploads_in_flight(self) -> int:
        return sum(1 for t in self.queue.snapshot() if t["kind"] == "upload" and t["status"] in ("queued", "running"))

    def quota_status(self, deferred: int = 0) -> dict:
        now, log, limit = self.clock(), self.quota_store.log(), self._upload_limit()
        return {"limit": limit, "used": used_today(log, now), "deferred": deferred,
                "left": allowance(log, limit, now, self._uploads_in_flight()),
                "next_reset": next_reset(now).strftime("%Y-%m-%dT%H:%M:%SZ")}

    def _defer(self, row_id: str):
        self.state().set_deferred(row_id, True, self.clock().strftime("%Y-%m-%dT%H:%M:%SZ"))

    def resume_deferred(self) -> list:
        """Queue this folder's quota-deferred uploads that today's quota allows (rest stay deferred)."""
        deferred = list(self.state().snapshot().get("deferred_uploads") or {})
        if not deferred:
            return []
        left = allowance(self.quota_store.log(), self._upload_limit(), self.clock(), self._uploads_in_flight())
        if left == 0:
            return []
        rows = {r["id"]: r for r in self.board()["stories"] + self.board()["music"]}
        todo = []
        for row_id in deferred:
            row = rows.get(row_id)
            if row is None or (row.get("youtube") or {}).get("video_id"):
                self.state().set_deferred(row_id, False)   # gone or already uploaded
            else:
                todo.append(row_id)
        return self.enqueue_upload(todo) if todo else []

    def watch_quota(self, stop, interval: float = 1800.0):
        """Blocking loop (run in a daemon thread): resume deferred uploads now and every `interval` seconds."""
        while True:
            try:
                queued = self.resume_deferred()
                if queued:
                    print(f"⏫ 配額已重置：排入 {len(queued)} 個延後的上傳")
            except Exception as exc:  # keep watching; the next tick may succeed
                print(f"⚠️ 續傳延後的上傳失敗：{exc}")
            if stop.wait(interval):
                return

    def enqueue_upload(self, row_ids, force: bool = False, depends_on=None):
        rows = [self.find_row(r) for r in row_ids]
        self._check_not_uploaded(rows, force)
        left = allowance(self.quota_store.log(), self._upload_limit(), self.clock(), self._uploads_in_flight())
        ids = []
        for index, row in enumerate(rows):
            if left is not None:
                if left <= 0:
                    self._defer(row["id"])       # rendered now (if requested), uploaded after the quota resets
                    continue
                left -= 1
            self.state().set_deferred(row["id"], False)
            dep = depends_on[index] if depends_on else None
            ids.append(self.queue.submit(f"上傳 {row['ep']} {row['title']}".strip(),
                                         self._upload_task(self.workspace.dir, row["id"]), kind="upload",
                                         depends_on=dep, meta={"row": row["id"], "dir": self.workspace.rel_dir}))
        return ids

    def enqueue_render_and_upload(self, row_ids, force: bool = False):
        rows = [self.find_row(r) for r in row_ids]
        self._check_not_uploaded(rows, force)
        render_ids = self.enqueue_render(row_ids)
        return render_ids + self.enqueue_upload(row_ids, force=True, depends_on=render_ids)
