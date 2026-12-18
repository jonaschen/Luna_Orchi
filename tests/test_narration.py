import os
import tempfile
import unittest

from luna_studio.config import SettingsStore
from luna_studio.jobs import JobQueue
from luna_studio.narration import (CommandProvider, ManualProvider, NarrationRequest, NeedsManualStep,
                                   available_providers, get_provider)
from luna_studio.service import StudioService
from tests.media_fixtures import HAS_FFMPEG, make_image, touch
from tests.test_youtube import FakeBackend, FakeService

TONE_CMD = {"argv": ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "sine=d=2", "-c:a", "aac", "{output}"],
            "ext": ".m4a", "name": "測試 TTS"}


class ProviderTest(unittest.TestCase):
    def test_registry(self):
        settings = {"narration_commands": {"tone": TONE_CMD}}
        ids = [p["id"] for p in available_providers(settings)]
        self.assertEqual(ids[:1], ["notebooklm"])
        self.assertIn("command:tone", ids)
        self.assertIsInstance(get_provider("notebooklm", settings), ManualProvider)
        self.assertIsInstance(get_provider("command:tone", settings), CommandProvider)
        with self.assertRaises(ValueError):
            get_provider("command:nope", settings)

    def test_manual_provider_asks_for_manual_step(self):
        req = NarrationRequest("/s/EP01.md", "EP01", "火床", "/out", "露娜")
        with self.assertRaises(NeedsManualStep) as cm:
            ManualProvider().generate(req, check_cancel=lambda: None)
        self.assertIn("NotebookLM", str(cm.exception))

    def test_command_template_validation(self):
        with self.assertRaises(ValueError):
            CommandProvider("x", {"argv": ["tts", "{script}"], "ext": ".m4a"})  # no {output}
        with self.assertRaises(ValueError):
            CommandProvider("x", {"argv": "tts {output}", "ext": ".m4a"})       # must be a list, never a shell string

    @unittest.skipUnless(HAS_FFMPEG, "ffmpeg not installed")
    def test_command_provider_creates_file(self):
        with tempfile.TemporaryDirectory() as d:
            script = touch(os.path.join(d, "EP01.md"), b"# t")
            req = NarrationRequest(script, "EP01", "火床", d, "露娜")
            out = CommandProvider("tone", TONE_CMD).generate(req, check_cancel=lambda: None)
            self.assertEqual(os.path.basename(out), "EP01 火床.m4a")
            self.assertTrue(os.path.getsize(out) > 0)

    def test_plain_text_file_gets_clean_narration_text(self):
        with tempfile.TemporaryDirectory() as d:
            script = os.path.join(d, "EP01.md")
            with open(script, "w", encoding="utf-8") as f:
                f.write("# EP01 標題\n\n## 1.1　開始\n\n**故事**本文。\n\n## Continuity Notes\n- 作者筆記\n")
            copy_cmd = {"argv": ["python3", "-c", "import shutil, sys; shutil.copy(sys.argv[1], sys.argv[2])",
                                 "{plain_text_file}", "{output}"], "ext": ".txt"}
            out = CommandProvider("copy", copy_cmd).generate(NarrationRequest(script, "EP01", "標題", d, ""),
                                                             check_cancel=lambda: None)
            with open(out, encoding="utf-8") as f:
                text = f.read()
            self.assertIn("故事本文。", text)
            self.assertNotIn("作者筆記", text)
            self.assertNotIn("**", text)

    def test_command_failure_reports_stderr(self):
        with tempfile.TemporaryDirectory() as d:
            req = NarrationRequest(touch(os.path.join(d, "a.md")), "EP01", "x", d, "")
            bad = {"argv": ["python3", "-c", "import sys; sys.stderr.write('tts boom'); sys.exit(3)", "{output}"], "ext": ".m4a"}
            with self.assertRaises(RuntimeError) as cm:
                CommandProvider("bad", bad).generate(req, check_cancel=lambda: None)
            self.assertIn("tts boom", str(cm.exception))


@unittest.skipUnless(HAS_FFMPEG, "ffmpeg not installed")
class DailyPipelineTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = self.tmp.name
        self.root = os.path.join(d, "root")
        self.season = os.path.join(self.root, "daily")
        os.makedirs(os.path.join(self.root, "stories"))
        os.makedirs(self.season)
        with open(os.path.join(self.root, "stories", "EP09_x.md"), "w", encoding="utf-8") as f:
            f.write("# EP09　山下的海\n\n*The Mountain Beneath*\n")
        make_image(os.path.join(self.season, "cover.png"))
        settings = SettingsStore(os.path.join(d, "cfg"))
        settings.update({"render": {"resolution": "320x180"}, "narration_commands": {"tone": TONE_CMD}})
        self.svc = StudioService(self.root, settings, queue=JobQueue())
        self.svc.set_workdir("daily")
        self.svc.update_folder({"scripts_dir": "stories", "default_image": "cover.png", "series_name": "露娜"})
        self.fake = FakeService([(None, {"id": "DAILY"})])
        self.svc.youtube.backend_factory = lambda: FakeBackend(self.fake)

    def tearDown(self):
        self.tmp.cleanup()

    def test_manual_provider_stops_with_instructions(self):
        result = self.svc.run_daily("EP09_x.md", provider_id="notebooklm")
        self.assertEqual(result["status"], "needs_narration")
        self.assertIn("NotebookLM", result["message"])

    def test_script_given_as_absolute_or_root_relative_path(self):
        absolute = os.path.join(self.root, "stories", "EP09_x.md")
        for given in (absolute, "stories/EP09_x.md"):
            result = self.svc.run_daily(given, provider_id="notebooklm")
            self.assertEqual((result["status"], result["script"]), ("needs_narration", "EP09_x.md"))

    def test_script_outside_scripts_dir_rejected(self):
        other = os.path.join(self.root, "EP10_y.md")
        with open(other, "w", encoding="utf-8") as f:
            f.write("# EP10 y\n")
        with self.assertRaises(ValueError):
            self.svc.run_daily(other, provider_id="notebooklm")

    def test_command_provider_full_run(self):
        result = self.svc.run_daily("EP09_x.md", provider_id="command:tone", publish_at="2026-12-20T20:00:00+08:00")
        self.assertEqual(result["status"], "published", result)
        self.assertEqual(result["video_id"], "DAILY")
        body = self.fake.calls[0][1]["body"]
        self.assertEqual(body["snippet"]["title"], "EP09 山下的海")
        self.assertEqual(body["status"]["publishAt"], "2026-12-20T12:00:00Z")
        self.assertTrue(os.path.exists(os.path.join(self.season, "EP09 山下的海.mp4")))

    def test_over_quota_renders_and_reports_deferred(self):
        self.svc.settings.update({"youtube": {"daily_upload_limit": 1}})
        self.svc.quota_store.record()                       # today's only upload already used
        result = self.svc.run_daily("EP09_x.md", provider_id="command:tone")
        self.assertEqual(result["status"], "deferred_quota", result)
        self.assertIn("next_reset", result)
        self.assertEqual(self.fake.calls, [])
        self.assertTrue(os.path.exists(os.path.join(self.season, "EP09 山下的海.mp4")))
        self.assertTrue(self.svc.find_row(result["row"])["render_status"] == "done")

    def test_existing_narration_is_reused_and_already_published_is_noop(self):
        self.svc.run_daily("EP09_x.md", provider_id="command:tone")
        again = self.svc.run_daily("EP09_x.md", provider_id="notebooklm")
        self.assertEqual(again["status"], "already_published")


if __name__ == "__main__":
    unittest.main()
