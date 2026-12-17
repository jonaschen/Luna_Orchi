"""Executes a RenderPlan with live progress, writing to a .partial file then renaming atomically."""
import collections
import os
import subprocess
import threading

from .jobs import Cancelled, TaskContext
from .media import PARTIAL_SUFFIX, format_time
from .render import RenderPlan


def parse_progress(line: str, state: dict):
    key, _, value = line.strip().partition("=")
    if key == "out_time_us":
        try:
            state["seconds"] = int(value) / 1_000_000
        except ValueError:
            pass
    elif key == "out_time":
        try:
            h, m, s = value.split(":")
            state["seconds"] = int(h) * 3600 + int(m) * 60 + float(s)
        except ValueError:
            pass
    elif key == "speed":
        state["speed"] = value.strip()


def partial_path(output: str) -> str:
    base, _ = os.path.splitext(output)
    return base + PARTIAL_SUFFIX


def render_to_file(plan: RenderPlan, output: str, ctx: TaskContext) -> dict:
    temp = partial_path(output)
    cmd = list(plan.cmd)
    cmd[-1] = temp
    stderr_tail = collections.deque(maxlen=30)
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                            errors="replace", bufsize=1)
    drain = threading.Thread(target=lambda: [stderr_tail.append(l) for l in proc.stderr], daemon=True)
    drain.start()
    ctx.attach_process(proc)
    state = {}
    try:
        for line in proc.stdout:
            parse_progress(line, state)
            if line.startswith("progress="):
                seconds = state.get("seconds", 0.0)
                pct = seconds / plan.total_duration * 100 if plan.total_duration else 0
                ctx.set_progress(min(pct, 99.9),
                                 f"{format_time(seconds)} / {format_time(plan.total_duration)}",
                                 speed=state.get("speed", ""))
        proc.wait()
        drain.join(timeout=5)
        if ctx.cancelled:
            raise Cancelled()
        if proc.returncode != 0:
            raise RuntimeError("ffmpeg 失敗：" + " ".join(l.strip() for l in list(stderr_tail)[-4:]))
        os.replace(temp, output)
        return {"output": os.path.basename(output), "duration": plan.total_duration}
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        drain.join(timeout=5)
        for stream in (proc.stdout, proc.stderr):
            stream.close()
        if os.path.exists(temp):
            os.remove(temp)
