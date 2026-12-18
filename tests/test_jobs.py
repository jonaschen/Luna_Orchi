import os
import re
import subprocess
import tempfile
import threading
import time
import unittest

from luna_studio.jobs import JobQueue
from luna_studio.ffmpeg_runner import parse_progress, render_to_file
from luna_studio.media import MediaProbe
from luna_studio.render import AudioSegment, MusicSettings, RenderSettings, plan_render
from tests.media_fixtures import HAS_FFMPEG, make_image, make_tone


def by_id(queue, task_id):
    return next(t for t in queue.snapshot() if t["id"] == task_id)


class JobQueueTest(unittest.TestCase):
    def setUp(self):
        self.q = JobQueue()

    def test_runs_in_order(self):
        order = []
        for n in range(3):
            self.q.submit(f"t{n}", lambda ctx, n=n: order.append(n))
        self.assertTrue(self.q.wait_idle(5))
        self.assertEqual(order, [0, 1, 2])
        self.assertTrue(all(t["status"] == "done" for t in self.q.snapshot()))

    def test_failure_is_recorded_and_queue_continues(self):
        def boom(ctx):
            raise RuntimeError("壞掉了")
        a = self.q.submit("a", boom)
        b = self.q.submit("b", lambda ctx: {"ok": 1})
        self.q.wait_idle(5)
        self.assertEqual(by_id(self.q, a)["status"], "failed")
        self.assertIn("壞掉了", by_id(self.q, a)["error"])
        self.assertEqual(by_id(self.q, b)["status"], "done")
        self.assertEqual(by_id(self.q, b)["result"], {"ok": 1})

    def test_dependency_failure_skips(self):
        def boom(ctx):
            raise RuntimeError("x")
        a = self.q.submit("render", boom)
        b = self.q.submit("upload", lambda ctx: None, depends_on=a)
        self.q.wait_idle(5)
        self.assertEqual(by_id(self.q, b)["status"], "skipped")

    def test_progress_visible(self):
        gate = threading.Event()

        def work(ctx):
            ctx.set_progress(42.0, "半途")
            gate.wait(5)
        t = self.q.submit("p", work)
        deadline = time.time() + 5
        while by_id(self.q, t)["progress"] != 42.0 and time.time() < deadline:
            time.sleep(0.01)
        self.assertEqual(by_id(self.q, t)["detail"], "半途")
        gate.set()
        self.q.wait_idle(5)
        self.assertEqual(by_id(self.q, t)["progress"], 100.0)

    def test_cancel_running_and_pending(self):
        started = threading.Event()

        def work(ctx):
            started.set()
            while True:
                ctx.check_cancelled()
                time.sleep(0.01)
        a = self.q.submit("long", work)
        b = self.q.submit("pending", lambda ctx: None)
        started.wait(5)
        self.q.cancel()
        self.q.wait_idle(5)
        self.assertEqual(by_id(self.q, a)["status"], "cancelled")
        self.assertEqual(by_id(self.q, b)["status"], "cancelled")

    def test_clear_finished(self):
        self.q.submit("a", lambda ctx: None)
        self.q.wait_idle(5)
        self.q.clear_finished()
        self.assertEqual(self.q.snapshot(), [])


class ParseProgressTest(unittest.TestCase):
    def test_parse(self):
        state = {}
        parse_progress("out_time_us=1500000", state)
        parse_progress("speed=12.5x", state)
        self.assertEqual(state, {"seconds": 1.5, "speed": "12.5x"})

    def test_out_time_hms(self):
        state = {}
        parse_progress("out_time=00:01:02.500000", state)
        self.assertAlmostEqual(state["seconds"], 62.5)

    def test_garbage(self):
        state = {}
        parse_progress("out_time_us=N/A", state)
        self.assertEqual(state, {})


@unittest.skipUnless(HAS_FFMPEG, "ffmpeg not installed")
def integrated_lufs(path):
    res = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", path, "-vn", "-af", "ebur128", "-f", "null", "-"],
                         capture_output=True, text=True)
    return float(re.findall(r"I:\s+(-?[\d.]+) LUFS", res.stderr)[-1])


class RenderToFileTest(unittest.TestCase):
    def test_atomic_output_and_progress(self):
        with tempfile.TemporaryDirectory() as d:
            image = make_image(os.path.join(d, "bg.png"))
            audio = make_tone(os.path.join(d, "ep.m4a"), 2)
            out = os.path.join(d, "ep.mp4")
            info = MediaProbe().probe(audio)
            plan = plan_render(image, AudioSegment(audio, info.duration, info.codec), out,
                               RenderSettings(resolution="320x180"), MusicSettings())
            q = JobQueue()
            t = q.submit("render", lambda ctx: render_to_file(plan, out, ctx))
            q.wait_idle(60)
            task = by_id(q, t)
            self.assertEqual(task["status"], "done", task.get("error"))
            self.assertTrue(os.path.isfile(out))
            self.assertEqual([f for f in os.listdir(d) if "partial" in f], [])

    def test_loudnorm_brings_quiet_narration_to_target(self):
        with tempfile.TemporaryDirectory() as d:
            image = make_image(os.path.join(d, "bg.png"))
            audio = make_tone(os.path.join(d, "quiet.m4a"), 6, 440, ("-af", "volume=-30dB", "-c:a", "aac"))
            out = os.path.join(d, "ep.mp4")
            info = MediaProbe().probe(audio)
            plan = plan_render(image, AudioSegment(audio, info.duration, info.codec), out,
                               RenderSettings(resolution="320x180", loudnorm=True), MusicSettings())
            q = JobQueue()
            t = q.submit("render", lambda ctx: render_to_file(plan, out, ctx))
            q.wait_idle(60)
            self.assertEqual(by_id(q, t)["status"], "done", by_id(q, t).get("error"))
            before, after = integrated_lufs(audio), integrated_lufs(out)
            self.assertLess(before, -30)
            self.assertAlmostEqual(after, -16, delta=2.5)
            self.assertEqual(MediaProbe().probe(out).codec, "aac")

    def test_failed_render_leaves_no_output(self):
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "ep.mp4")
            plan = plan_render(os.path.join(d, "missing.png"), AudioSegment(os.path.join(d, "missing.m4a"), 2.0, "aac"),
                               out, RenderSettings(), MusicSettings())
            q = JobQueue()
            t = q.submit("render", lambda ctx: render_to_file(plan, out, ctx))
            q.wait_idle(60)
            self.assertEqual(by_id(q, t)["status"], "failed")
            self.assertEqual(os.listdir(d), [])


if __name__ == "__main__":
    unittest.main()
