"""Daily-episode pipeline: script → narration (provider) → render → upload (mixed into StudioService)."""
import os

from .naming import EpisodeKey
from .narration import NarrationRequest, NeedsManualStep, get_provider

FINISHED = ("done", "failed", "cancelled", "skipped")


class PipelineMixin:
    """Requires: extensions['scripts'], board, state, settings, workspace, queue, enqueue_render_and_upload."""

    def _script_entry(self, script: str):
        """Accept the path relative to scripts_dir, relative to the work root, or absolute."""
        entries = self.extensions["scripts"].entries(self)
        wanted = {os.path.realpath(os.path.join(self.workspace.root, script))}
        if os.path.isabs(script):
            wanted.add(os.path.realpath(script))
        return next((e for e in entries if e.rel == script), None) or \
            next((e for e in entries if os.path.realpath(e.path) in wanted), None)

    def _story_for(self, key):
        stories = self.board()["stories"]
        exact = [r for r in stories if r["key"] == key.id]
        loose = [r for r in stories if r["key"] and key.same_episode(EpisodeKey.from_id(r["key"]))]
        found = exact or loose
        return found[0] if found else None

    def run_daily(self, script_rel: str, provider_id: str = None, publish_at: str = None,
                  privacy: str = None, timeout: float = 6 * 3600) -> dict:
        entry = self._script_entry(script_rel)
        if entry is None:
            raise ValueError(f"找不到稿件：{script_rel}（必須位於系列設定的故事稿資料夾內）")
        folder = self.state().folder()
        result = {"script": entry.rel, "ep": entry.key.label, "title": entry.title}

        row = self._story_for(entry.key)
        if row and (row.get("youtube") or {}).get("video_id"):
            return dict(result, status="already_published", row=row["id"], **row["youtube"])
        if row is None:
            provider = get_provider(provider_id or folder.get("narration_provider"), self.settings.get())
            request = NarrationRequest(entry.path, entry.key.display, entry.title, self.workspace.dir,
                                       folder.get("series_name", ""))
            try:
                provider.generate(request, check_cancel=lambda: None)
            except NeedsManualStep as exc:
                return dict(result, status="needs_narration", message=str(exc))
            row = self._story_for(entry.key)
            if row is None:
                raise RuntimeError("旁白已產生，但看板上找不到對應集數")
        result["row"] = row["id"]

        meta = {}
        if publish_at:
            meta["publish_at"] = publish_at
        if privacy:
            meta["privacy"] = privacy
        if meta:
            self.update_row(row["id"], {"meta": meta})
            self.preview_metadata(row["id"])  # validate before spending time on rendering

        task_ids = self.enqueue_render_and_upload([row["id"]])
        if not self.queue.wait_idle(timeout):
            return dict(result, status="timeout")
        tasks = [t for t in self.queue.snapshot() if t["id"] in task_ids]
        failed = [t for t in tasks if t["status"] != "done"]
        if failed:
            return dict(result, status="failed", errors=[f"{t['label']}：{t['error'] or t['status']}" for t in failed])
        upload = next((t["result"] for t in tasks if t["kind"] == "upload"), None) or {}
        if upload.get("deferred") or row["id"] in (self.state().snapshot().get("deferred_uploads") or {}):
            # rendered; the upload waits for the YouTube quota reset (the server resumes it automatically)
            return dict(result, status="deferred_quota", next_reset=self.quota_status()["next_reset"])
        return dict(result, status="published", video_id=upload.get("video_id"), url=upload.get("url"),
                    warnings=upload.get("warnings", []))
