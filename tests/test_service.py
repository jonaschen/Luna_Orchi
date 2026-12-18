import os
import shutil
import tempfile
import unittest

from luna_studio.config import SettingsStore
from luna_studio.service import StudioService
from tests.media_fixtures import HAS_FFMPEG, make_image, make_tone, touch


class ServiceTestBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = os.path.join(self.tmp.name, "root")
        self.season = os.path.join(self.root, "season1")
        os.makedirs(self.season)
        self.settings = SettingsStore(os.path.join(self.tmp.name, "cfg"))
        self.settings.update({"render": {"resolution": "320x180"}})
        self.svc = StudioService(self.root, self.settings)

    def tearDown(self):
        self.svc.queue.cancel()
        self.svc.queue.wait_idle(10)
        self.tmp.cleanup()


class ServiceBasicsTest(ServiceTestBase):
    def test_workdir_switch_and_persist(self):
        touch(os.path.join(self.season, "EP01 a.m4a"))
        self.svc.set_workdir("season1")
        self.assertEqual(self.svc.workdirs()["current"], "season1")
        again = StudioService(self.root, self.settings)
        self.assertEqual(again.workspace.rel_dir, "season1")

    def test_update_row_rejects_unknown_fields(self):
        with self.assertRaises(ValueError):
            self.svc.update_row("x.m4a", {"evil": 1})

    def test_update_row_rejects_unknown_files(self):
        self.svc.set_workdir("season1")
        touch(os.path.join(self.season, "EP01 a.m4a"))
        with self.assertRaises(ValueError):
            self.svc.update_row("EP01 a.m4a", {"image": "../../etc/passwd"})

    def test_delete_and_save_upload(self):
        self.svc.set_workdir("season1")
        import io
        self.svc.save_upload("new.png", io.BytesIO(b"abc"), 3)
        self.assertTrue(os.path.isfile(os.path.join(self.season, "new.png")))
        self.svc.delete_file("new.png")
        self.assertFalse(os.path.exists(os.path.join(self.season, "new.png")))
        with self.assertRaises(ValueError):
            self.svc.delete_file("../x")

    def test_upload_does_not_overwrite(self):
        self.svc.set_workdir("season1")
        import io
        touch(os.path.join(self.season, "a.png"), b"old")
        name = self.svc.save_upload("a.png", io.BytesIO(b"new"), 3)
        self.assertEqual(name, "a (2).png")
        with open(os.path.join(self.season, "a.png"), "rb") as f:
            self.assertEqual(f.read(), b"old")


@unittest.skipUnless(HAS_FFMPEG, "ffmpeg not installed")
class ServiceRenderTest(ServiceTestBase):
    def setUp(self):
        super().setUp()
        make_image(os.path.join(self.season, "EP01 cover.png"))
        make_tone(os.path.join(self.season, "EP01 故事.m4a"), 2)
        make_tone(os.path.join(self.season, "EP01 Theme.mp3"), 2, 660, ("-c:a", "libmp3lame"))
        self.svc.set_workdir("season1")

    def test_board_contains_paired_row(self):
        board = self.svc.board()
        row = board["stories"][0]
        self.assertEqual((row["image"], row["outro"]), ("EP01 cover.png", "EP01 Theme.mp3"))
        self.assertIn("duration", board["files"]["audios"][0])

    def test_render_story_and_music_video(self):
        ids = self.svc.enqueue_render(["EP01 故事.m4a", "EP01 Theme.mp3"])
        self.assertEqual(len(ids), 2)
        self.assertTrue(self.svc.queue.wait_idle(120))
        tasks = self.svc.queue.snapshot()
        self.assertTrue(all(t["status"] == "done" for t in tasks), tasks)
        self.assertTrue(os.path.isfile(os.path.join(self.season, "EP01 故事.mp4")))
        self.assertTrue(os.path.isfile(os.path.join(self.season, "EP01 Theme.mp4")))
        self.assertEqual(self.svc.board()["stories"][0]["render_status"], "done")

    def test_render_without_image_fails_clearly(self):
        self.svc.update_row("EP01 故事.m4a", {"image": ""})
        self.svc.enqueue_render(["EP01 故事.m4a"])
        self.svc.queue.wait_idle(60)
        task = self.svc.queue.snapshot()[0]
        self.assertEqual(task["status"], "failed")
        self.assertIn("圖片", task["error"])

    def test_render_with_shared_intro_and_cover(self):
        shared = os.path.join(self.root, "shared_assets")
        os.makedirs(shared)
        make_image(os.path.join(shared, "共用封面.png"))
        make_tone(os.path.join(shared, "片頭.mp3"), 1, 550, ("-c:a", "libmp3lame"))
        self.svc.update_folder({"default_intro": "shared:片頭.mp3"})
        self.svc.update_row("EP01 故事.m4a", {"image": "shared:共用封面.png"})
        board = self.svc.board()
        self.assertEqual([a["name"] for a in board["shared"]["audios"]], ["shared:片頭.mp3"])
        self.assertTrue(board["shared"]["audios"][0]["duration"])
        self.assertEqual([i["name"] for i in board["shared"]["images"]], ["shared:共用封面.png"])
        self.assertNotIn("shared:片頭.mp3", [a["name"] for a in board["files"]["audios"]])
        row = board["stories"][0]
        self.assertEqual((row["intro"], row["image"]), ("shared:片頭.mp3", "shared:共用封面.png"))
        self.svc.enqueue_render(["EP01 故事.m4a"])
        self.assertTrue(self.svc.queue.wait_idle(120))
        self.assertEqual(self.svc.queue.snapshot()[0]["status"], "done", self.svc.queue.snapshot())
        self.assertEqual(self.svc.board()["stories"][0]["render_status"], "done")

    def test_description_with_synopsis_cast_and_chapters(self):
        stories = os.path.join(self.root, "stories")
        os.makedirs(stories)
        with open(os.path.join(stories, "EP01_x.md"), "w", encoding="utf-8") as f:
            f.write("# EP01 火床\n\n### 登場人物\n- **歐奇 Oqi：**棕熊。\n\n## 1.1 開始\n\n" + "冬天過去了。" * 900 + "\n")
        make_tone(os.path.join(self.season, "EP01 故事.m4a"), 12)
        make_tone(os.path.join(self.root, "intro.mp3"), 11, 550, ("-c:a", "libmp3lame"))
        os.replace(os.path.join(self.root, "intro.mp3"), os.path.join(self.season, "片頭.mp3"))
        make_tone(os.path.join(self.season, "片尾.mp3"), 11, 330, ("-c:a", "libmp3lame"))
        self.svc.update_row("EP01 故事.m4a", {"outro": "片尾.mp3"})
        self.svc.update_folder({"scripts_dir": "stories", "default_intro": "片頭.mp3",
                                "description_template": "{synopsis}|{cast}|{chapters}"})
        self.settings.update({"music": {"intro_seconds": 11, "gap_seconds": 0}})
        meta = self.svc.preview_metadata("EP01 故事.m4a")
        synopsis, cast, chapters = meta["description"].split("|")
        self.assertTrue(synopsis.startswith("冬天過去了。"))
        self.assertEqual(cast, "歐奇 Oqi")
        self.assertEqual(chapters.splitlines(), ["00:00 片頭曲", "00:11 火床", "00:23 片尾曲"])

    def test_manual_batch_render(self):
        ids = self.svc.enqueue_manual("EP01 cover.png", ["EP01 故事.m4a"], intro=None, outro="EP01 Theme.mp3")
        self.assertEqual(len(ids), 1)
        self.svc.queue.wait_idle(120)
        self.assertEqual(self.svc.queue.snapshot()[0]["status"], "done")



@unittest.skipUnless(HAS_FFMPEG, "ffmpeg not installed")
class ServiceQuotaTest(ServiceTestBase):
    """S13-3: render now, upload within the daily quota, defer the rest and resume after the reset."""

    def setUp(self):
        super().setUp()
        from datetime import datetime, timezone
        from tests.test_youtube import FakeBackend, FakeService
        for ep in ("EP01", "EP02"):
            make_image(os.path.join(self.season, f"{ep} cover.png"))
            make_tone(os.path.join(self.season, f"{ep} 故事.m4a"), 1)
        self.svc.set_workdir("season1")
        self.fake = FakeService([(None, {"id": "VID1"})])
        self.svc.youtube.backend_factory = lambda: FakeBackend(self.fake)
        self.settings.update({"youtube": {"daily_upload_limit": 1}})
        self.now = datetime(2026, 12, 18, 10, 0, tzinfo=timezone.utc)      # 02:00 Pacific
        self.svc.clock = lambda: self.now

    def test_defer_over_quota_then_resume_next_day(self):
        from datetime import timedelta
        ids = self.svc.enqueue_render_and_upload(["EP01 故事.m4a", "EP02 故事.m4a"])
        self.assertEqual(len(ids), 3)                       # 2 renders + 1 upload
        self.assertTrue(self.svc.queue.wait_idle(120))
        board = self.svc.board()
        rows = {r["id"]: r for r in board["stories"]}
        self.assertEqual(rows["EP01 故事.m4a"]["youtube"]["video_id"], "VID1")
        self.assertEqual(rows["EP02 故事.m4a"]["render_status"], "done")
        self.assertTrue(rows["EP02 故事.m4a"]["upload_deferred"])
        self.assertEqual((board["quota"]["used"], board["quota"]["left"], board["quota"]["deferred"]), (1, 0, 1))
        self.assertEqual(board["quota"]["next_reset"], "2026-12-19T08:00:00Z")
        self.assertEqual(self.svc.resume_deferred(), [])     # still today: nothing to do
        self.now += timedelta(days=1)
        self.assertEqual(len(self.svc.resume_deferred()), 1)
        self.assertTrue(self.svc.queue.wait_idle(60))
        row = self.svc.find_row("EP02 故事.m4a")
        self.assertEqual(row["youtube"]["video_id"], "VID1")
        self.assertFalse(self.svc.board()["stories"][1]["upload_deferred"])

    def test_task_defers_itself_when_quota_was_used_meanwhile(self):
        self.svc.enqueue_render(["EP01 故事.m4a"])
        self.assertTrue(self.svc.queue.wait_idle(60))
        self.svc.quota_store.record(self.now)              # another folder used the last upload meanwhile

        class Ctx:
            def set_progress(self, *a):
                pass

            def check_cancelled(self):
                pass
        result = self.svc._upload_task(self.svc.workspace.dir, "EP01 故事.m4a")(Ctx())
        self.assertTrue(result["deferred"])
        self.assertEqual([c for c, _ in self.fake.calls], [])
        self.assertTrue(self.svc.board()["stories"][0]["upload_deferred"])

    def test_watcher_resumes_and_survives_errors(self):
        import threading
        calls = []

        def resume():
            calls.append(1)
            if len(calls) == 1:
                raise RuntimeError("boom")      # one bad tick must not kill the watcher
            if len(calls) >= 3:
                stop.set()
            return []
        stop = threading.Event()
        self.svc.resume_deferred = resume
        self.svc.watch_quota(stop, interval=0.01)
        self.assertGreaterEqual(len(calls), 3)

    def test_no_limit(self):
        self.settings.update({"youtube": {"daily_upload_limit": 0}})
        self.assertIsNone(self.svc.board()["quota"]["left"])


if __name__ == "__main__":
    unittest.main()


class ServiceSeasonTest(ServiceTestBase):
    def setUp(self):
        super().setUp()
        part = os.path.join(self.root, "故事資料庫_Story_Projects", "02_狼群線_Wolf_Line", "Part_2_第二部_入侵篇")
        os.makedirs(os.path.join(part, "_Archive_old"))
        for name in ("Ep01_The_Door.md", "Ep02_Snow.md", "_Archive_old/Ep01_The_Door_v1.md"):
            with open(os.path.join(part, name), "w", encoding="utf-8") as f:
                f.write("# Ep 01 — The Door\n\n故事。\n")

    def test_create_season_from_story_db(self):
        choices = self.svc.season_choices()
        self.assertEqual([(c["title"], c["episodes"]) for c in choices], [("狼群線・第二部 入侵篇", 2)])
        result = self.svc.create_season(choices[0]["dir"])
        self.assertEqual(result["workdir"], "媒體_Media/狼群線・第二部 入侵篇")
        self.assertTrue(result["created"])
        self.assertTrue(os.path.isdir(os.path.join(self.root, result["workdir"])))
        self.assertEqual(self.svc.workspace.rel_dir, result["workdir"])
        folder = self.svc.state().folder()
        self.assertEqual(folder["series_name"], "狼群線・第二部 入侵篇")
        self.assertEqual([e["ep"] for e in self.svc.list_scripts()], ["EP01", "EP02"])

    def test_existing_season_settings_kept(self):
        first = self.svc.create_season(self.svc.season_choices()[0]["dir"])
        self.svc.update_folder({"series_name": "我改過的名字"})
        again = self.svc.create_season(self.svc.season_choices()[0]["dir"])
        self.assertFalse(again["created"])
        self.assertEqual(again["workdir"], first["workdir"])
        self.assertEqual(self.svc.state().folder()["series_name"], "我改過的名字")

    def test_unknown_season_and_missing_db(self):
        with self.assertRaises(ValueError):
            self.svc.create_season("../../etc")
        shutil.rmtree(os.path.join(self.root, "故事資料庫_Story_Projects"))
        self.assertEqual(self.svc.season_choices(), [])


class ServiceScheduleTest(ServiceTestBase):
    def setUp(self):
        super().setUp()
        for name in ("EP03 c.m4a", "EP01 a.m4a", "EP02 b.m4a"):
            touch(os.path.join(self.season, name))
        self.svc.set_workdir("season1")

    def test_schedule_in_episode_order_skipping_uploaded(self):
        self.svc.update_row("EP02 b.m4a", {"meta": {"title": "自訂"}})
        self.svc.state().update_row("EP03 c.m4a", {"youtube": {"video_id": "abc"}})
        result = self.svc.schedule_rows(["EP03 c.m4a", "EP02 b.m4a", "EP01 a.m4a"], "2099-01-01T12:00:00Z", 7)
        self.assertEqual(result["scheduled"], [{"id": "EP01 a.m4a", "publish_at": "2099-01-01T12:00:00Z"},
                                               {"id": "EP02 b.m4a", "publish_at": "2099-01-08T12:00:00Z"}])
        self.assertEqual(result["skipped_uploaded"], ["EP03 c.m4a"])
        rows = self.svc.state().snapshot()["rows"]
        self.assertEqual(rows["EP02 b.m4a"]["meta"], {"title": "自訂", "publish_at": "2099-01-08T12:00:00Z"})
        self.assertEqual(self.svc.preview_metadata("EP01 a.m4a")["publish_at"], "2099-01-01T12:00:00Z")
        self.assertEqual(self.svc.preview_metadata("EP01 a.m4a")["privacy"], "private")

    def test_clear_and_errors(self):
        self.svc.schedule_rows(["EP01 a.m4a"], "2099-01-01T12:00:00Z", 1)
        self.svc.clear_schedule(["EP01 a.m4a"])
        self.assertNotIn("EP01 a.m4a", self.svc.state().snapshot()["rows"])
        with self.assertRaises(ValueError):
            self.svc.schedule_rows(["nope.m4a"], "2099-01-01T12:00:00Z", 1)
        with self.assertRaises(ValueError):
            self.svc.schedule_rows(["EP01 a.m4a"], "2000-01-01T12:00:00Z", 1)


class ServiceImportAndScriptsTest(ServiceTestBase):
    def setUp(self):
        super().setUp()
        self.downloads = os.path.join(self.tmp.name, "Downloads")
        os.makedirs(self.downloads)
        self.settings.update({"downloads_dir": self.downloads})
        self.svc.set_workdir("season1")

    def test_import_move_rename_and_role(self):
        touch(os.path.join(self.downloads, "Bedtime_Story.m4a"), b"aud")
        touch(os.path.join(self.downloads, "Cover.png"), b"img")
        touch(os.path.join(self.season, "EP05 封面.png"), b"existing")
        scan = self.svc.scan_downloads()
        self.assertEqual({e["name"] for e in scan}, {"Bedtime_Story.m4a", "Cover.png"})
        done = self.svc.import_downloads([
            {"name": "Bedtime_Story.m4a", "label": "EP05", "title": "主題曲", "role": "music", "action": "move"},
            {"name": "Cover.png", "label": "EP05", "title": "封面", "role": "image", "action": "copy"},
        ])
        self.assertEqual(done, ["EP05 主題曲.m4a", "EP05 封面 (2).png"])
        self.assertFalse(os.path.exists(os.path.join(self.downloads, "Bedtime_Story.m4a")))
        self.assertTrue(os.path.exists(os.path.join(self.downloads, "Cover.png")))
        self.assertEqual(self.svc.state().roles(), {"EP05 主題曲.m4a": "music"})
        self.assertEqual(self.svc.scan_downloads(), [])

    def test_scan_suggests_episode_from_season_scripts(self):
        scripts = os.path.join(self.root, "stories")
        os.makedirs(scripts)
        for name, body in (("EP01_火床.md", "# 火床留下的東西\n本文"),
                           ("EP02_The_Question_Asked_Correctly.md", "# EP02\n## The Question Asked Correctly\n本文")):
            with open(os.path.join(scripts, name), "w", encoding="utf-8") as f:
                f.write(body)
        self.svc.update_folder({"scripts_dir": "stories"})
        touch(os.path.join(self.downloads, "The_Question_Asked_Correctly (1).png"), b"img")
        touch(os.path.join(self.downloads, "劃界與平安歸來.m4a"), b"aud")
        touch(os.path.join(self.downloads, "EP01_x.m4a"), b"aud2")
        self.svc.mark_script_active("EP01_火床.md")
        scan = {e["name"]: e for e in self.svc.scan_downloads()}
        png = scan["The_Question_Asked_Correctly (1).png"]
        self.assertEqual((png["label"], png["source"]), ("EP02", "title"))
        self.assertEqual(png["title"], "The Question Asked Correctly")
        aud = scan["劃界與平安歸來.m4a"]
        self.assertEqual((aud["label"], aud["title"], aud["source"]), ("EP01", "火床留下的東西", "active"))
        self.assertEqual((scan["EP01_x.m4a"]["source"], scan["EP01_x.m4a"]["confidence"]), ("filename", 1.0))

    def test_import_rejects_traversal(self):
        with self.assertRaises(ValueError):
            self.svc.import_downloads([{"name": "../secret.png", "label": "EP01", "title": "x", "role": "image"}])

    def test_scripts_feature(self):
        scripts = os.path.join(self.root, "stories")
        os.makedirs(scripts)
        with open(os.path.join(scripts, "EP01_火床.md"), "w", encoding="utf-8") as f:
            f.write("# 火床留下的東西\n*What the Fire Bed Kept*\n本文")
        touch(os.path.join(self.season, "EP01 火床.m4a"))
        self.svc.update_folder({"scripts_dir": "stories"})
        listing = self.svc.list_scripts()
        self.assertEqual(listing[0]["key"], "EP01")
        self.assertEqual(listing[0]["title"], "火床留下的東西")
        self.assertTrue(listing[0]["has_narration"])
        self.assertIn("本文", self.svc.read_script("EP01_火床.md")["text"])
        self.assertIn("本文", self.svc.read_script("EP01_火床.md")["clean_text"])
        self.assertNotIn("*What", self.svc.read_script("EP01_火床.md")["clean_text"])
        self.svc.update_folder({"series_name": "露娜"})
        self.settings.update({"theme_song_prompt": "{series}|{ep}|{title}|{synopsis}"})
        self.assertEqual(self.svc.theme_song_prompt("EP01_火床.md"), "露娜|EP01|火床留下的東西|本文")
        self.assertEqual(self.svc.active_script(), {})
        self.svc.mark_script_active("EP01_火床.md", now=1000.0)
        self.assertEqual(self.svc.active_script(), {"rel": "EP01_火床.md", "at": 1000.0})
        with self.assertRaises(ValueError):
            self.svc.mark_script_active("../x.md")
        self.svc.mark_script_sent("EP01_火床.md", True)
        self.assertTrue(self.svc.list_scripts()[0]["sent"])
        self.assertTrue(self.svc.board()["stories"][0]["script"].endswith("EP01_火床.md"))
        with open(os.path.join(scripts, "EP02_雪.md"), "w", encoding="utf-8") as f:
            f.write("# 雪地裡的名字\n本文")
        self.svc.mark_script_sent("EP02_雪.md", True)
        pending = self.svc.board()["pending"]
        self.assertEqual([(p["ep"], p["title"], p["rel"], p["sent"]) for p in pending], [("EP02", "雪地裡的名字", "EP02_雪.md", True)])
        with self.assertRaises(ValueError):
            self.svc.read_script("../season1/EP01 火床.m4a")


@unittest.skipUnless(HAS_FFMPEG, "ffmpeg not installed")
class ServiceUploadTest(ServiceTestBase):
    def setUp(self):
        super().setUp()
        from tests.test_youtube import FakeBackend, FakeService
        make_image(os.path.join(self.season, "EP01 cover.png"), size="3000x2000")
        make_tone(os.path.join(self.season, "EP01 故事.m4a"), 2)
        self.svc.set_workdir("season1")
        self.svc.update_folder({"series_name": "露娜與八茶", "playlist_id": "PL9"})
        self.fake = FakeService([(None, {"id": "VID1"})])
        self.svc.youtube.backend_factory = lambda: FakeBackend(self.fake)

    def test_preview_metadata(self):
        meta = self.svc.preview_metadata("EP01 故事.m4a")
        self.assertEqual(meta["title"], "EP01 故事")
        self.assertEqual(meta["playlist_id"], "PL9")

    def test_upload_requires_rendered_video(self):
        self.svc.enqueue_upload(["EP01 故事.m4a"])
        self.svc.queue.wait_idle(30)
        task = self.svc.queue.snapshot()[0]
        self.assertEqual(task["status"], "failed")
        self.assertIn("渲染", task["error"])

    def test_render_then_upload_records_video(self):
        ids = self.svc.enqueue_render_and_upload(["EP01 故事.m4a"])
        self.assertEqual(len(ids), 2)
        self.assertTrue(self.svc.queue.wait_idle(120))
        tasks = self.svc.queue.snapshot()
        self.assertEqual([t["status"] for t in tasks], ["done", "done"], tasks)
        row = self.svc.find_row("EP01 故事.m4a")
        self.assertEqual(row["youtube"]["video_id"], "VID1")
        self.assertEqual(row["youtube"]["url"], "https://youtu.be/VID1")
        insert = self.fake.calls[0][1]["body"]
        self.assertEqual(insert["snippet"]["title"], "EP01 故事")
        thumb_path = self.fake.calls[1][1]["media_body"][1]
        self.assertLessEqual(os.path.getsize(thumb_path), 2 * 1024 * 1024)
        # second upload is refused unless forced
        with self.assertRaises(ValueError):
            self.svc.enqueue_upload(["EP01 故事.m4a"])
        self.svc.enqueue_upload(["EP01 故事.m4a"], force=True)
