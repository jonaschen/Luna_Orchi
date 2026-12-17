"""YouTube publishing use-cases (mixed into StudioService)."""
import datetime
import hashlib
import os

from .media import make_thumbnail
from .metadata import build_metadata
from .scripts import script_meta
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


    def preview_metadata(self, row_id: str) -> dict:
        row = self.find_row(row_id)
        script = script_meta(row["script"]) if row.get("script") else {}
        return build_metadata(row, self.state().folder(), self.settings.get()["youtube"], script)

    def _upload_task(self, directory: str, row_id: str):
        def run(ctx):
            if self.workspace.dir != directory:
                raise RuntimeError("工作資料夾已切換，請重新排入")
            row = self.find_row(row_id)
            if row["render_status"] == "none":
                raise ValueError("影片尚未渲染")
            meta = self.preview_metadata(row_id)
            video = self.workspace.resolve(row["output"])
            thumb = None
            if row.get("image"):
                cache = os.path.join(self.youtube.config_dir, "thumbs")
                os.makedirs(cache, exist_ok=True)
                digest = hashlib.sha1(self.workspace.resolve(row["image"]).encode("utf-8")).hexdigest()[:16]
                thumb = make_thumbnail(self.workspace.resolve(row["image"]), os.path.join(cache, digest + ".jpg"))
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

    def enqueue_upload(self, row_ids, force: bool = False, depends_on=None):
        rows = [self.find_row(r) for r in row_ids]
        self._check_not_uploaded(rows, force)
        ids = []
        for index, row in enumerate(rows):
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
