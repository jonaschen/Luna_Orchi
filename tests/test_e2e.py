"""Smoke test of the whole pipeline on synthetic media (no network, no user files)."""
import os
import tempfile
import unittest

from luna_studio.config import SettingsStore
from luna_studio.media import MediaProbe
from luna_studio.service import StudioService
from tests.media_fixtures import HAS_FFMPEG, make_image, make_tone
from tests.test_youtube import FakeBackend, FakeService


@unittest.skipUnless(HAS_FFMPEG, "ffmpeg not installed")
class PipelineSmokeTest(unittest.TestCase):
    def test_import_pair_render_upload(self):
        with tempfile.TemporaryDirectory() as d:
            root, downloads = os.path.join(d, "root"), os.path.join(d, "Downloads")
            season, stories = os.path.join(root, "part2"), os.path.join(root, "stories")
            for p in (season, downloads, stories):
                os.makedirs(p)
            with open(os.path.join(stories, "EP07_The_Last_Night.md"), "w", encoding="utf-8") as f:
                f.write("# 露娜與八茶 第二部\n\n## EP07 最後一夜\n\n*The Last Night at Their Pace*\n")
            # what NotebookLM and Gemini hand us
            make_tone(os.path.join(downloads, "Luna_Bedtime_Story.m4a"), 3)
            make_image(os.path.join(downloads, "Luna_s_Gentle_Ocean_Farewell_Infographic.png"), size="1024x1536")
            make_tone(os.path.join(downloads, "Gentle_Tide.mp3"), 2, 660, ("-c:a", "libmp3lame"))

            settings = SettingsStore(os.path.join(d, "cfg"))
            settings.update({"downloads_dir": downloads, "render": {"resolution": "320x180"}})
            svc = StudioService(root, settings)
            svc.set_workdir("part2")
            svc.update_folder({"series_name": "露娜與八茶", "scripts_dir": "stories"})

            # 1. script is listed as pending
            self.assertFalse(svc.list_scripts()[0]["has_narration"])
            # 2. import downloads with episode label
            items = [{"name": e["name"], "label": "EP07", "title": t, "role": e["role"], "action": "move"}
                     for e, t in zip(sorted(svc.scan_downloads(), key=lambda e: e["name"]),
                                     ["主題曲", "最後一夜", "封面"])]
            svc.import_downloads(items)
            self.assertTrue(svc.list_scripts()[0]["has_narration"])
            # 3. board pairs everything by episode key
            row = svc.board()["stories"][0]
            self.assertEqual((row["ep"], row["image"], row["outro"]), ("EP07", "EP07 封面.png", "EP07 主題曲.mp3"))
            self.assertTrue(row["script"].endswith("EP07_The_Last_Night.md"))
            # 4. render + upload
            fake = FakeService([(None, {"id": "SMOKE"})])
            svc.youtube.backend_factory = lambda: FakeBackend(fake)
            svc.enqueue_render_and_upload([row["id"]])
            self.assertTrue(svc.queue.wait_idle(120))
            self.assertEqual([t["status"] for t in svc.queue.snapshot()], ["done", "done"], svc.queue.snapshot())
            info = MediaProbe().probe(os.path.join(season, "EP07 最後一夜.mp4"))
            self.assertAlmostEqual(info.duration, 3 + 0.5 + 2, delta=0.7)
            body = fake.calls[0][1]["body"]
            self.assertEqual(body["snippet"]["title"], "EP07 最後一夜")
            self.assertIn("The Last Night at Their Pace", body["snippet"]["description"])
            self.assertEqual(svc.board()["stories"][0]["youtube"]["video_id"], "SMOKE")


if __name__ == "__main__":
    unittest.main()
