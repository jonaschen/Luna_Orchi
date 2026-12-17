"""Sequential background job queue with progress, cancellation and dependencies."""
import itertools
import threading
import time
import traceback
from typing import Any, Callable, Optional

FINISHED = ("done", "failed", "cancelled", "skipped")


class Cancelled(Exception):
    pass


class TaskContext:
    """Handed to each task function; the only way a task talks back to the queue."""

    def __init__(self, queue: "JobQueue", task: dict):
        self._queue = queue
        self._task = task

    @property
    def cancelled(self) -> bool:
        return self._task["_cancel"].is_set()

    def check_cancelled(self):
        if self.cancelled:
            raise Cancelled()

    def set_progress(self, percent: float, detail: Optional[str] = None, **extra):
        with self._queue._lock:
            self._task["progress"] = max(0.0, min(100.0, float(percent)))
            if detail is not None:
                self._task["detail"] = detail
            self._task.update(extra)

    def attach_process(self, process):
        """Register a subprocess so cancel() can terminate it."""
        with self._queue._lock:
            self._task["_process"] = process
        if self.cancelled:
            process.terminate()


class JobQueue:
    def __init__(self, keep_finished: int = 100):
        self._lock = threading.Lock()
        self._wake = threading.Condition(self._lock)
        self._tasks = []
        self._outcomes = {}  # task id -> final status; survives clear_finished()
        self._ids = itertools.count(1)
        self._keep = keep_finished
        self._worker = threading.Thread(target=self._loop, daemon=True, name="luna-jobs")
        self._worker.start()

    # ---- public API -------------------------------------------------------
    def submit(self, label: str, fn: Callable[[TaskContext], Any], kind: str = "task",
               depends_on: Optional[str] = None, meta: Optional[dict] = None) -> str:
        with self._lock:
            task = {
                "id": str(next(self._ids)), "label": label, "kind": kind, "status": "queued",
                "progress": 0.0, "detail": "", "error": None, "result": None,
                "depends_on": depends_on, "meta": meta or {}, "created": time.time(),
                "started": None, "finished": None,
                "_fn": fn, "_cancel": threading.Event(), "_process": None,
            }
            self._tasks.append(task)
            self._wake.notify_all()
            return task["id"]

    def snapshot(self):
        with self._lock:
            return [{k: v for k, v in t.items() if not k.startswith("_")} for t in self._tasks]

    def cancel(self, task_id: Optional[str] = None):
        """Cancel one task, or every unfinished task when task_id is None."""
        with self._lock:
            for task in self._tasks:
                if task["status"] in FINISHED or (task_id and task["id"] != task_id):
                    continue
                task["_cancel"].set()
                if task["status"] == "queued":
                    self._finish(task, "cancelled")
                elif task["_process"] is not None:
                    try:
                        task["_process"].terminate()
                    except OSError:
                        pass
            self._wake.notify_all()

    def clear_finished(self):
        with self._lock:
            self._tasks = [t for t in self._tasks if t["status"] not in FINISHED]

    def is_busy(self) -> bool:
        with self._lock:
            return any(t["status"] in ("queued", "running") for t in self._tasks)

    def wait_idle(self, timeout: float) -> bool:
        deadline = time.time() + timeout
        while time.time() < deadline:
            if not self.is_busy():
                return True
            time.sleep(0.02)
        return False

    # ---- worker -----------------------------------------------------------
    def _finish(self, task, status, error=None, result=None):
        task["status"] = status
        self._outcomes[task["id"]] = status
        task["error"] = error
        task["result"] = result
        task["finished"] = time.time()
        task["_process"] = None
        if status == "done":
            task["progress"] = 100.0
        finished = [t for t in self._tasks if t["status"] in FINISHED]
        for old in finished[:-self._keep] if len(finished) > self._keep else []:
            self._tasks.remove(old)

    def _next_task(self):
        with self._lock:
            while True:
                task = next((t for t in self._tasks if t["status"] == "queued"), None)
                if task is not None:
                    if task["depends_on"]:
                        dep_id = task["depends_on"]
                        dep = next((t for t in self._tasks if t["id"] == dep_id), None)
                        outcome = dep["status"] if dep is not None else self._outcomes.get(dep_id, "missing")
                        if outcome != "done":
                            if outcome in FINISHED or outcome == "missing":
                                self._finish(task, "skipped", error="前置工作未成功")
                                continue
                    task["status"] = "running"
                    task["started"] = time.time()
                    return task
                self._wake.wait()

    def _loop(self):
        while True:
            task = self._next_task()
            ctx = TaskContext(self, task)
            try:
                ctx.check_cancelled()
                result = task["_fn"](ctx)
                status, error = ("cancelled", None) if ctx.cancelled else ("done", None)
            except Cancelled:
                status, error, result = "cancelled", None, None
            except Exception as exc:  # task failures must never kill the worker
                status, result = ("cancelled", None) if ctx.cancelled else ("failed", None)
                error = None if ctx.cancelled else (str(exc) or exc.__class__.__name__)
                if not ctx.cancelled:
                    traceback.print_exc()
            with self._lock:
                self._finish(task, status, error=error, result=result)
