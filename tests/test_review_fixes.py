"""Regression tests for the S6-3 code-review findings (one test per finding)."""
import contextlib
import io
import os
import socket
import tempfile
import threading
import time
import unittest
from unittest import mock

from luna_studio.board import build_board
from luna_studio.config import SettingsStore
from luna_studio.importer import scan_downloads
from luna_studio.jobs import JobQueue
from luna_studio.naming import EpisodeKey
from luna_studio.server import make_server
from luna_studio.service import StudioService
from luna_studio.state import STATE_FILE, ProjectState
from luna_studio.workspace import FileEntry, MediaListing
from tests.media_fixtures import HAS_FFMPEG, make_image, make_tone, touch


def listing(images=(), audios=(), videos=(), mtimes=None):
    mtimes = mtimes or {}
    mk = lambda n: FileEntry(n, 1, mtimes.get(n, 100.0))
    return MediaListing([mk(n) for n in images], [mk(n) for n in audios], [mk(n) for n in videos])


FOLDER = {"auto_music": "outro"}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = os.path.join(self.tmp.name, "root")
        self.a = os.path.join(self.root, "A")
        self.b = os.path.join(self.root, "B")
        os.makedirs(self.a)
        os.makedirs(self.b)
        self.settings = SettingsStore(os.path.join(self.tmp.name, "cfg"))
        self.settings.update({"render": {"resolution": "320x180"}})
        self.svc = StudioService(self.root, self.settings)

    def tearDown(self):
        self.svc.queue.cancel()
        self.svc.queue.wait_idle(10)
        self.tmp.cleanup()


class F1DuplicateUploadWhileQueued(Base):
    def test_second_enqueue_rejected_while_first_pending(self):
        touch(os.path.join(self.a, "EP01 a.m4a"))
        self.svc.set_workdir("A")
        gate = threading.Event()
        self.svc.queue.submit("blocker", lambda ctx: gate.wait(10))
        self.svc.enqueue_upload(["EP01 a.m4a"])
        with self.assertRaises(ValueError):
            self.svc.enqueue_upload(["EP01 a.m4a"])
        with self.assertRaises(ValueError):
            self.svc.enqueue_render_and_upload(["EP01 a.m4a"])
        gate.set()


@unittest.skipUnless(HAS_FFMPEG, "ffmpeg not installed")
class F2ManualRenderFolderSwitch(Base):
    def test_manual_task_fails_after_folder_switch(self):
        make_image(os.path.join(self.a, "x.png"))
        make_tone(os.path.join(self.a, "a.m4a"), 1)
        make_image(os.path.join(self.b, "x.png"))
        make_tone(os.path.join(self.b, "a.m4a"), 1)
        self.svc.set_workdir("A")
        gate = threading.Event()
        self.svc.queue.submit("blocker", lambda ctx: gate.wait(10))
        self.svc.enqueue_manual("x.png", ["a.m4a"])
        self.svc.set_workdir("B")
        gate.set()
        self.svc.queue.wait_idle(60)
        self.assertEqual(self.svc.queue.snapshot()[-1]["status"], "failed")
        self.assertFalse(os.path.exists(os.path.join(self.b, "a.mp4")))


class F3CrossPartMatching(unittest.TestCase):
    def test_different_parts_never_pair(self):
        b = build_board(listing(images=["Part1 EP05 a.png"], audios=["Part2 EP05 x.m4a"]),
                        {"folder": FOLDER}, [".mp3"])
        self.assertIsNone(b["stories"][0]["image"])

    def test_partless_still_pairs(self):
        b = build_board(listing(images=["EP05 a.png"], audios=["Part2 EP05 x.m4a"]), {"folder": FOLDER}, [".mp3"])
        self.assertEqual(b["stories"][0]["image"], "EP05 a.png")


class F4ImportKeepsPart(unittest.TestCase):
    def test_default_label_includes_part(self):
        self.assertEqual(EpisodeKey(2, 5).display, "Part2 EP05")
        self.assertEqual(EpisodeKey(None, 5).display, "EP05")
        with tempfile.TemporaryDirectory() as d:
            touch(os.path.join(d, "Orchi Part 2 EP05.m4a"))
            item = scan_downloads(d, 7, set(), [".mp3"])[0]
            self.assertEqual(item["label"], "Part2 EP05")


class F5OutputCollision(unittest.TestCase):
    def test_music_and_story_same_stem(self):
        b = build_board(listing(audios=["Luna EP03.m4a", "Luna EP03.mp3"]), {"folder": FOLDER}, [".mp3"])
        self.assertNotEqual(b["stories"][0]["output"], b["music"][0]["output"])

    def test_two_narrations_same_stem_flagged(self):
        b = build_board(listing(audios=["EP03 x.m4a", "EP03 x.wav"]), {"folder": FOLDER}, [".mp3"])
        self.assertTrue(all(r["output_conflict"] for r in b["stories"]))


class F6FolderNoneValues(Base):
    def test_clearing_string_field_stores_empty(self):
        self.svc.update_folder({"series_name": None})
        self.assertEqual(self.svc.state().folder()["series_name"], "")


class F7CliCtrlC(Base):
    def test_keyboard_interrupt_cancels_queue(self):
        from luna_studio import cli
        cancelled = []
        with mock.patch.object(cli, "_wait", side_effect=KeyboardInterrupt), \
                mock.patch.object(JobQueue, "cancel", lambda self, task_id=None: cancelled.append(1)), \
                mock.patch.dict(os.environ, {"LUNA_STUDIO_HOME": os.path.join(self.tmp.name, "cfg")}):
            touch(os.path.join(self.a, "EP01 a.m4a"))
            with contextlib.redirect_stderr(io.StringIO()):
                code = cli.main(["--root", self.root, "render", "--workdir", "A", "EP01 a.m4a"])
        self.assertEqual(code, 130)
        self.assertTrue(cancelled)


class F8MissingDependency(unittest.TestCase):
    def test_dependency_cleared_after_failure_still_skips(self):
        q = JobQueue()
        gate = threading.Event()
        q.submit("blocker", lambda ctx: gate.wait(10))

        def boom(ctx):
            raise RuntimeError("x")
        dep = q.submit("render", boom)
        q.submit("hold", lambda ctx: time.sleep(0.3))
        up = q.submit("upload", lambda ctx: None, depends_on=dep)
        gate.set()
        deadline = time.time() + 5
        while next(t for t in q.snapshot() if t["id"] == dep)["status"] != "failed" and time.time() < deadline:
            time.sleep(0.01)
        q.clear_finished()
        q.wait_idle(5)
        self.assertEqual(next(t for t in q.snapshot() if t["id"] == up)["status"], "skipped")


class F9StaleAfterReassign(unittest.TestCase):
    def test_signature_mismatch_marks_stale(self):
        files = listing(images=["EP01 a.png", "old.png"], audios=["EP01 x.m4a"], videos=["EP01 x.mp4"],
                        mtimes={"EP01 x.mp4": 500.0})
        state = {"folder": FOLDER, "rows": {}}
        first = build_board(files, state, [".mp3"], render_key="k1")["stories"][0]
        self.assertEqual(first["render_status"], "done")
        state["rows"]["EP01 x.m4a"] = {"rendered_sig": first["render_sig"], "image": "old.png"}
        again = build_board(files, state, [".mp3"], render_key="k1")["stories"][0]
        self.assertEqual(again["render_status"], "stale")
        state["rows"]["EP01 x.m4a"] = {"rendered_sig": first["render_sig"]}
        settings_changed = build_board(files, state, [".mp3"], render_key="k2")["stories"][0]
        self.assertEqual(settings_changed["render_status"], "stale")


class F10ConcurrentStateWriters(unittest.TestCase):
    def test_two_processes_do_not_clobber(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, STATE_FILE)
            ui, cli_state = ProjectState(path), ProjectState(path)
            ui.update_row("a", {"hidden": True})
            cli_state.update_row("b", {"youtube": {"video_id": "V"}})
            ui.update_row("c", {"hidden": True})
            final = ProjectState(path)
            self.assertEqual(final.row("b"), {"youtube": {"video_id": "V"}})
            self.assertTrue(final.row("a")["hidden"])
            self.assertEqual(ui.row("b")["youtube"]["video_id"], "V")


class F11KeepAliveAfterRejectedPost(Base):
    def test_rejected_post_closes_connection(self):
        httpd = make_server(self.svc, "127.0.0.1", 0)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        try:
            s = socket.create_connection(("127.0.0.1", httpd.server_address[1]))
            body = b'{"x":1}' * 10
            s.sendall(b"POST /api/workdir HTTP/1.1\r\nHost: localhost\r\nContent-Length: %d\r\n\r\n" % len(body) + body)
            s.settimeout(5)
            data = b""
            while True:
                chunk = s.recv(4096)
                if not chunk:
                    break
                data += chunk
            self.assertIn(b"403", data.split(b"\r\n")[0])
            self.assertIn(b"Connection: close", data)
            s.close()
        finally:
            httpd.shutdown()
            httpd.server_close()


class F12ScriptOverrideValidated(Base):
    def test_arbitrary_script_path_rejected(self):
        touch(os.path.join(self.a, "EP01 a.m4a"))
        self.svc.set_workdir("A")
        with self.assertRaises(ValueError):
            self.svc.update_row("EP01 a.m4a", {"script": "/etc/hostname"})
        self.svc.update_row("EP01 a.m4a", {"script": ""})  # explicit "none" is fine


if __name__ == "__main__":
    unittest.main()
