import contextlib
import io
import json
import os
import tempfile
import unittest
from unittest import mock

from luna_studio import cli
from tests.media_fixtures import HAS_FFMPEG, make_image, make_tone, touch


class CliTestBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = os.path.join(self.tmp.name, "root")
        self.season = os.path.join(self.root, "s1")
        os.makedirs(self.season)
        self.env = mock.patch.dict(os.environ, {"LUNA_STUDIO_HOME": os.path.join(self.tmp.name, "cfg")})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def run_cli(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = cli.main(["--root", self.root, *args])
        return code, out.getvalue()

    def run_json(self, *args):
        code, out = self.run_cli(*args, "--json")
        return code, json.loads(out)


class CliTest(CliTestBase):
    def test_board_json(self):
        touch(os.path.join(self.season, "EP01 a.m4a"))
        touch(os.path.join(self.season, "EP01 a.png"))
        code, data = self.run_json("board", "--workdir", "s1")
        self.assertEqual(code, 0)
        self.assertEqual(data["stories"][0]["image"], "EP01 a.png")
        self.assertNotIn("files", data)

    def test_board_text(self):
        touch(os.path.join(self.season, "EP01 a.m4a"))
        code, out = self.run_cli("board", "--workdir", "s1")
        self.assertIn("EP01", out)

    def test_bad_workdir_is_error(self):
        code, out = self.run_cli("board", "--workdir", "../..")
        self.assertEqual(code, 2)

    def test_folders(self):
        touch(os.path.join(self.season, "x.m4a"))
        code, data = self.run_json("folders")
        self.assertEqual(data["dirs"], ["s1"])

    def test_folder_set(self):
        code, data = self.run_json("folder", "--workdir", "s1", "--set", "series_name=露娜", "--set", "auto_music=both")
        self.assertEqual((data["series_name"], data["auto_music"]), ("露娜", "both"))

    def test_meta_preview(self):
        touch(os.path.join(self.season, "EP02 b.m4a"))
        code, data = self.run_json("meta", "--workdir", "s1", "EP02 b.m4a")
        self.assertEqual(data["title"], "EP02 b")

    def test_import_list_and_run(self):
        dl = os.path.join(self.tmp.name, "dl")
        os.makedirs(dl)
        touch(os.path.join(dl, "Story.m4a"))
        code, data = self.run_json("import", "--workdir", "s1", "--downloads", dl)
        self.assertEqual([i["name"] for i in data["items"]], ["Story.m4a"])
        code, data = self.run_json("import", "--workdir", "s1", "--downloads", dl,
                                   "--file", "Story.m4a", "--label", "EP03", "--title", "故事")
        self.assertEqual(data["imported"], ["EP03 故事.m4a"])

    def test_serve_is_default_for_legacy_flags(self):
        with mock.patch.object(cli, "serve", return_value=0) as serve:
            cli.main(["--port", "9999"])
            self.assertEqual(serve.call_args[0][0].port, 9999)


@unittest.skipUnless(HAS_FFMPEG, "ffmpeg not installed")
class CliRenderTest(CliTestBase):
    def test_render_waits_and_reports(self):
        make_tone(os.path.join(self.season, "EP01 a.m4a"), 2)
        make_image(os.path.join(self.season, "EP01 a.png"))
        cfg = os.environ["LUNA_STUDIO_HOME"]
        from luna_studio.config import SettingsStore
        SettingsStore(cfg).update({"render": {"resolution": "320x180"}})
        code, data = self.run_json("render", "--workdir", "s1", "EP01 a.m4a")
        self.assertEqual(code, 0)
        self.assertEqual(data["tasks"][0]["status"], "done")
        self.assertTrue(os.path.exists(os.path.join(self.season, "EP01 a.mp4")))

    def test_render_pending_selects_unrendered(self):
        make_tone(os.path.join(self.season, "EP01 a.m4a"), 1)
        make_image(os.path.join(self.season, "EP01 a.png"))
        touch(os.path.join(self.season, "EP02 b.m4a"))
        code, data = self.run_json("render", "--workdir", "s1", "--pending", "--dry-run")
        self.assertEqual(data["ids"], ["EP01 a.m4a", "EP02 b.m4a"])


if __name__ == "__main__":
    unittest.main()


class CliDailyTest(CliTestBase):
    def test_providers_and_daily_manual(self):
        stories = os.path.join(self.root, "stories")
        os.makedirs(stories)
        with open(os.path.join(stories, "EP01_a.md"), "w", encoding="utf-8") as f:
            f.write("# EP01 開始\n")
        self.run_cli("folder", "--workdir", "s1", "--set", "scripts_dir=stories")
        code, data = self.run_json("providers")
        self.assertEqual(data["providers"][0]["id"], "notebooklm")
        code, data = self.run_json("daily", "--workdir", "s1", "EP01_a.md")
        self.assertEqual(code, 3)
        self.assertEqual(data["status"], "needs_narration")

    def test_invalid_command_provider_rejected_by_settings(self):
        from luna_studio.config import SettingsStore
        with self.assertRaises(ValueError):
            SettingsStore(os.environ["LUNA_STUDIO_HOME"]).update(
                {"narration_commands": {"x": {"argv": "say {output}"}}})
