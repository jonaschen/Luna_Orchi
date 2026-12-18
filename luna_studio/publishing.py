"""YouTube publishing use-cases (mixed into StudioService)."""
import datetime
import hashlib
import os

from .media import make_thumbnail
from .metadata import build_metadata, format_chapters
from .narration_text import synopsis
from .render import audio_timeline
from .schedule import schedule_times
from .scripts import parse_cast, parse_script_meta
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
