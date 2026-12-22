import os
import unittest

from luna_studio.publish_pack import (PACK_DIRNAME, build_pack, pack_text, parse_video_id)
from tests.media_fixtures import HAS_FFMPEG, make_image, touch
from tests.test_server import ServerTestBase

ID = "dQw4w9WgXcQ"


class ParseVideoIdTest(unittest.TestCase):
    def test_accepts_every_link_youtube_hands_out(self):
        for text in (ID, f" https://youtu.be/{ID}?si=abc ", f"https://www.youtube.com/watch?app=x&v={ID}&t=3s",
                     f"youtube.com/shorts/{ID}", f"https://m.youtube.com/live/{ID}",
                     f"https://studio.youtube.com/video/{ID}/edit"):
            self.assertEqual(parse_video_id(text), ID, text)

    def test_rejects_anything_else(self):
        for text in ("", "hello", f"https://evil.example/watch?v={ID}", "https://www.youtube.com/@channel",
                     "https://youtu.be/short", f"https://youtube.com.evil.example/shorts/{ID}"):
            with self.assertRaises(ValueError, msg=text):
                parse_video_id(text)


class PackTextTest(unittest.TestCase):
    def test_contains_all_fields(self):
        text = pack_text({"title": "標題", "description": "第一行\n00:00 片頭", "tags": ["甲", "乙"]})
        for part in ("標題", "第一行\n00:00 片頭", "甲,乙"):
            self.assertIn(part, text)


class PackApiTest(ServerTestBase):
    ROW = "EP01 a.m4a"

    def setUp(self):
        super().setUp()
        self.opened = []
        self.svc.folder_opener = self.opened.append
        self.json("POST", "/api/workdir", {"path": "s1"})
        self.svc.probe = type("P", (), {"probe": lambda s, p: type("I", (), {"duration": 60.0, "codec": "aac"})()})()

    def pack(self):
        return self.json("GET", "/api/pack?id=EP01%20a.m4a")

    def row(self):
        return self.json("GET", "/api/board")[1]["stories"][0]

    def test_text_is_ready_before_rendering_but_files_are_not(self):
        status, data = self.pack()
        self.assertEqual(status, 200)
        self.assertIn("EP01", data["title"])
        self.assertIsInstance(data["tags"], str)
        self.assertEqual(data["render_status"], "none")
        status, err = self.json("POST", "/api/pack", {"id": self.ROW})
        self.assertEqual(status, 400)
        self.assertEqual(self.opened, [])
        self.assertFalse(os.path.exists(os.path.join(self.season, PACK_DIRNAME)))

    @unittest.skipUnless(HAS_FFMPEG, "needs ffmpeg")
    def test_builds_folder_and_opens_it(self):
        touch(os.path.join(self.season, "EP01 a.mp4"), b"video1")
        make_image(os.path.join(self.season, "EP01.png"))
        status, data = self.json("POST", "/api/pack", {"id": self.ROW})
        self.assertEqual(status, 200, data)
        folder = os.path.join(os.path.realpath(self.season), PACK_DIRNAME, "EP01 a")
        self.assertEqual(self.opened, [folder])
        self.assertEqual(sorted(os.listdir(folder)), ["EP01 a.jpg", "EP01 a.mp4", "上架資料.txt"])
        # A new render replaces the video; packing again must not keep the old one.
        os.remove(os.path.join(self.season, "EP01 a.mp4"))
        touch(os.path.join(self.season, "EP01 a.mp4"), b"video2")
        self.json("POST", "/api/pack", {"id": self.ROW})
        with open(os.path.join(folder, "EP01 a.mp4"), "rb") as f:
            self.assertEqual(f.read(), b"video2")
        # The pack is output, not a work folder, and its thumbnail is not an episode cover.
        self.assertEqual([d for d in self.json("GET", "/api/workdirs")[1]["dirs"] if PACK_DIRNAME in d], [])
        self.assertEqual(self.row()["image_candidates"], ["EP01.png"])

    def test_opener_failure_still_reports_the_folder(self):
        touch(os.path.join(self.season, "EP01 a.mp4"))

        def fail(path):
            raise OSError("no desktop")
        self.svc.folder_opener = fail
        status, data = self.json("POST", "/api/pack", {"id": self.ROW})
        self.assertEqual(status, 200)
        self.assertFalse(data["opened"])
        self.assertTrue(os.path.isdir(data["folder"]))

    def test_record_and_clear_published_url(self):
        status, data = self.json("POST", "/api/pack/published", {"id": self.ROW, "url": f"https://youtu.be/{ID}?si=x"})
        self.assertEqual(status, 200)
        self.assertEqual(self.row()["youtube"]["video_id"], ID)
        self.assertEqual(self.json("POST", "/api/pack/published", {"id": self.ROW, "url": "nope"})[0], 400)
        self.assertEqual(self.row()["youtube"]["video_id"], ID)
        self.json("POST", "/api/pack/published", {"id": self.ROW, "url": ""})
        self.assertIsNone(self.row()["youtube"])

    def test_same_video_cannot_belong_to_two_episodes(self):
        touch(os.path.join(self.season, "EP02 b.m4a"))
        self.json("POST", "/api/pack/published", {"id": self.ROW, "url": ID})
        status, err = self.json("POST", "/api/pack/published", {"id": "EP02 b.m4a", "url": ID})
        self.assertEqual(status, 400)
        self.assertIn("EP01", err["error"])


class BuildPackTest(ServerTestBase):
    def test_original_video_is_untouched(self):
        video = touch(os.path.join(self.season, "EP01 a.mp4"), b"orig")
        dest = os.path.join(self.season, PACK_DIRNAME, "EP01 a")
        for _ in range(2):
            build_pack(video, None, {"title": "t", "description": "d", "tags": []}, dest)
        with open(video, "rb") as f:
            self.assertEqual(f.read(), b"orig")
        self.assertEqual(sorted(os.listdir(dest)), ["EP01 a.mp4", "上架資料.txt"])


if __name__ == "__main__":
    unittest.main()
