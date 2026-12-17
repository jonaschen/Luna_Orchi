import os
import tempfile
import unittest

from luna_studio.jobs import Cancelled
from luna_studio.youtube import YouTubeAuth, YouTubeUploader

META = {"title": "EP04 留給狼群", "description": "D", "tags": ["a"], "privacy": "private", "publish_at": None,
        "category_id": "24", "made_for_kids": False, "language": "zh-TW", "notify_subscribers": False,
        "playlist_id": "PL1"}


class Retriable(Exception):
    pass


class Status:
    def __init__(self, p):
        self._p = p

    def progress(self):
        return self._p


class FakeRequest:
    def __init__(self, chunks):
        self.chunks = list(chunks)

    def next_chunk(self):
        item = self.chunks.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    def execute(self):
        item = self.chunks.pop(0) if self.chunks else {}
        if isinstance(item, Exception):
            raise item
        return item


class FakeService:
    def __init__(self, insert_chunks, thumb=None, playlist=None):
        self.calls = []
        self.insert_chunks, self.thumb, self.playlist = insert_chunks, thumb, playlist

    def videos(self):
        svc = self

        class V:
            def insert(self, **kw):
                svc.calls.append(("insert", kw))
                return FakeRequest(svc.insert_chunks)
        return V()

    def thumbnails(self):
        svc = self

        class T:
            def set(self, **kw):
                svc.calls.append(("thumb", kw))
                return FakeRequest([svc.thumb or {}])
        return T()

    def playlistItems(self):
        svc = self

        class P:
            def insert(self, **kw):
                svc.calls.append(("playlist", kw))
                return FakeRequest([svc.playlist or {}])
        return P()


class FakeBackend:
    def __init__(self, service):
        self._service = service

    def service(self):
        return self._service

    def media(self, path, mimetype, resumable):
        return ("media", path, mimetype, resumable)

    def is_retriable(self, exc):
        return isinstance(exc, Retriable)


class UploaderTest(unittest.TestCase):
    def setUp(self):
        self.progress = []
        self.sleeps = []

    def upload(self, service, thumbnail="thumb.jpg", cancel=lambda: None):
        up = YouTubeUploader(FakeBackend(service), sleep=self.sleeps.append)
        return up.upload("v.mp4", META, thumbnail, on_progress=self.progress.append, check_cancel=cancel)

    def test_happy_path(self):
        svc = FakeService([(Status(0.5), None), (None, {"id": "VID"})])
        result = self.upload(svc)
        self.assertEqual(result["video_id"], "VID")
        self.assertEqual(result["url"], "https://youtu.be/VID")
        self.assertEqual(result["warnings"], [])
        kind, kw = svc.calls[0]
        body = kw["body"]
        self.assertEqual(body["snippet"]["title"], "EP04 留給狼群")
        self.assertEqual(body["status"]["privacyStatus"], "private")
        self.assertFalse(body["status"]["selfDeclaredMadeForKids"])
        self.assertNotIn("publishAt", body["status"])
        self.assertEqual(kw["media_body"][2], "video/mp4")
        self.assertEqual([c[0] for c in svc.calls], ["insert", "thumb", "playlist"])
        self.assertIn(50.0, self.progress)

    def test_retries_then_succeeds(self):
        svc = FakeService([Retriable(), Retriable(), (None, {"id": "VID"})])
        self.assertEqual(self.upload(svc)["video_id"], "VID")
        self.assertEqual(len(self.sleeps), 2)

    def test_gives_up_after_max_retries(self):
        svc = FakeService([Retriable()] * 20)
        with self.assertRaises(RuntimeError):
            self.upload(svc)

    def test_non_retriable_raises(self):
        svc = FakeService([ValueError("quotaExceeded")])
        with self.assertRaises(ValueError):
            self.upload(svc)

    def test_thumbnail_and_playlist_failures_are_warnings(self):
        svc = FakeService([(None, {"id": "VID"})], thumb=RuntimeError("not verified"), playlist=RuntimeError("bad list"))
        result = self.upload(svc)
        self.assertEqual(result["video_id"], "VID")
        self.assertEqual(len(result["warnings"]), 2)

    def test_no_thumbnail_no_playlist(self):
        svc = FakeService([(None, {"id": "VID"})])
        up = YouTubeUploader(FakeBackend(svc), sleep=self.sleeps.append)
        up.upload("v.mp4", dict(META, playlist_id=""), None, on_progress=lambda p: None, check_cancel=lambda: None)
        self.assertEqual([c[0] for c in svc.calls], ["insert"])

    def test_publish_at(self):
        svc = FakeService([(None, {"id": "VID"})])
        up = YouTubeUploader(FakeBackend(svc), sleep=self.sleeps.append)
        up.upload("v.mp4", dict(META, publish_at="2026-12-20T12:00:00Z"), None, lambda p: None, lambda: None)
        self.assertEqual(svc.calls[0][1]["body"]["status"]["publishAt"], "2026-12-20T12:00:00Z")

    def test_cancel(self):
        def cancel():
            raise Cancelled()
        with self.assertRaises(Cancelled):
            self.upload(FakeService([(Status(0.1), None)] * 5), cancel=cancel)


class AuthStatusTest(unittest.TestCase):
    def test_status_without_client_secret(self):
        with tempfile.TemporaryDirectory() as d:
            status = YouTubeAuth(d).status()
            self.assertFalse(status["client_secret"])
            self.assertFalse(status["authorized"])
            self.assertIn("client_secret_path", status)

    def test_save_client_secret_validates_and_is_private(self):
        with tempfile.TemporaryDirectory() as d:
            auth = YouTubeAuth(d)
            with self.assertRaises(ValueError):
                auth.save_client_secret(b'{"web": {}}')
            auth.save_client_secret(b'{"installed": {"client_id": "x", "client_secret": "y"}}')
            self.assertTrue(auth.status()["client_secret"])
            self.assertEqual(os.stat(auth.client_secret_path).st_mode & 0o777, 0o600)


if __name__ == "__main__":
    unittest.main()
