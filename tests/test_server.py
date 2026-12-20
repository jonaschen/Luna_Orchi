import json
import os
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request

from luna_studio.config import SettingsStore
from luna_studio.server import make_server
from luna_studio.service import StudioService
from tests.media_fixtures import HAS_FFMPEG, make_image, make_tone, touch


class ServerTestBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = os.path.join(self.tmp.name, "root")
        self.season = os.path.join(self.root, "s1")
        os.makedirs(self.season)
        touch(os.path.join(self.season, "EP01 a.m4a"))
        self.svc = StudioService(self.root, SettingsStore(os.path.join(self.tmp.name, "cfg")))
        self.svc.settings.update({"render": {"resolution": "320x180"}})
        self.httpd = make_server(self.svc, "127.0.0.1", 0)
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.svc.queue.cancel()
        self.svc.queue.wait_idle(10)
        self.tmp.cleanup()

    def request(self, method, path, body=None, headers=None, raw=None):
        url = f"http://127.0.0.1:{self.port}{path}"
        hdrs = {"X-Luna-Studio": "1"}
        hdrs.update(headers or {})
        data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
        req = urllib.request.Request(url, data=data, method=method, headers=hdrs)
        try:
            with urllib.request.urlopen(req) as resp:
                return resp.status, resp.read(), dict(resp.headers)
        except urllib.error.HTTPError as e:
            return e.code, e.read(), dict(e.headers)

    def json(self, method, path, body=None, **kw):
        status, data, _ = self.request(method, path, body, **kw)
        return status, json.loads(data or b"null")


class ServerApiTest(ServerTestBase):
    def test_index_served(self):
        status, body, headers = self.request("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn(b"Luna Studio", body)
        status, js, _ = self.request("GET", "/static/app.js")
        self.assertEqual(status, 200)
        status, _, _ = self.request("GET", "/static/../server.py")
        self.assertEqual(status, 404)

    def test_workdir_and_board(self):
        status, data = self.json("POST", "/api/workdir", {"path": "s1"})
        self.assertEqual(status, 200)
        status, board = self.json("GET", "/api/board")
        self.assertEqual(board["stories"][0]["id"], "EP01 a.m4a")

    def test_bad_workdir_400(self):
        status, data = self.json("POST", "/api/workdir", {"path": "../.."})
        self.assertEqual(status, 400)
        self.assertIn("error", data)

    def test_post_requires_custom_header(self):
        status, _, _ = self.request("POST", "/api/workdir", {"path": "s1"}, headers={"X-Luna-Studio": ""})
        self.assertEqual(status, 403)

    def test_foreign_host_rejected(self):
        status, _, _ = self.request("GET", "/api/board", headers={"Host": "evil.example:80"})
        self.assertEqual(status, 403)

    def test_row_update_and_role(self):
        self.json("POST", "/api/workdir", {"path": "s1"})
        status, _ = self.json("POST", "/api/row", {"id": "EP01 a.m4a", "patch": {"hidden": True}})
        self.assertEqual(status, 200)
        _, board = self.json("GET", "/api/board")
        self.assertTrue(board["stories"][0]["hidden"])
        status, _ = self.json("POST", "/api/role", {"file": "EP01 a.m4a", "role": "music"})
        _, board = self.json("GET", "/api/board")
        self.assertEqual(board["music"][0]["id"], "EP01 a.m4a")

    def test_upload_delete_and_range(self):
        self.json("POST", "/api/workdir", {"path": "s1"})
        status, data = self.json("POST", "/api/upload", raw=b"0123456789",
                                 headers={"X-File-Name": "%E5%9C%96.png"})
        self.assertEqual((status, data["filename"]), (200, "圖.png"))
        status, body, headers = self.request("GET", "/files/%E5%9C%96.png", headers={"Range": "bytes=2-4"})
        self.assertEqual((status, body), (206, b"234"))
        self.assertEqual(headers["Content-Range"], "bytes 2-4/10")
        status, body, _ = self.request("GET", "/files/%E5%9C%96.png", headers={"Range": "bytes=7-"})
        self.assertEqual(body, b"789")
        status, _ = self.json("POST", "/api/delete", {"filename": "圖.png"})
        self.assertEqual(status, 200)
        status, _, _ = self.request("GET", "/files/%E5%9C%96.png")
        self.assertEqual(status, 404)

    def test_shared_assets_served_but_not_deletable(self):
        shared = os.path.join(self.root, "shared_assets")
        os.makedirs(shared)
        touch(os.path.join(shared, "片頭.mp3"), b"intro")
        self.json("POST", "/api/workdir", {"path": "s1"})
        status, body, _ = self.request("GET", "/files/shared%3A%E7%89%87%E9%A0%AD.mp3")
        self.assertEqual((status, body), (200, b"intro"))
        status, _, _ = self.request("GET", "/files/shared%3A..%2Fs1%2FEP01%20a.m4a")
        self.assertIn(status, (400, 404))
        status, _ = self.json("POST", "/api/delete", {"filename": "shared:片頭.mp3"})
        self.assertNotEqual(status, 200)
        self.assertTrue(os.path.exists(os.path.join(shared, "片頭.mp3")))

    def test_schedule_endpoint(self):
        self.json("POST", "/api/workdir", {"path": "s1"})
        status, data = self.json("POST", "/api/schedule", {"ids": ["EP01 a.m4a"], "start": "2099-01-01T12:00:00Z",
                                                           "every_days": 3})
        self.assertEqual((status, data["scheduled"][0]["publish_at"]), (200, "2099-01-01T12:00:00Z"))
        status, data = self.json("POST", "/api/schedule", {"ids": ["EP01 a.m4a"], "start": "2000-01-01T00:00:00Z",
                                                           "every_days": 3})
        self.assertEqual(status, 400)
        status, _ = self.json("POST", "/api/schedule", {"ids": ["EP01 a.m4a"], "clear": True})
        self.assertEqual(status, 200)

    def test_files_traversal_blocked(self):
        status, _, _ = self.request("GET", "/files/..%2F..%2Fetc%2Fpasswd")
        self.assertIn(status, (400, 404))

    def test_settings_roundtrip(self):
        status, s = self.json("GET", "/api/settings")
        self.assertEqual(s["render"]["resolution"], "320x180")
        status, err = self.json("POST", "/api/settings", {"patch": {"render": {"crf": 99}}})
        self.assertEqual(status, 400)

    def test_unknown_route_404(self):
        status, _, _ = self.request("GET", "/api/nope")
        self.assertEqual(status, 404)


@unittest.skipUnless(HAS_FFMPEG, "ffmpeg not installed")
class ServerRenderTest(ServerTestBase):
    def test_render_via_api(self):
        os.remove(os.path.join(self.season, "EP01 a.m4a"))
        make_tone(os.path.join(self.season, "EP01 a.m4a"), 2)
        make_image(os.path.join(self.season, "EP01 a.png"))
        self.json("POST", "/api/workdir", {"path": "s1"})
        status, data = self.json("POST", "/api/render", {"ids": ["EP01 a.m4a"]})
        self.assertEqual(status, 200)
        deadline = time.time() + 60
        while time.time() < deadline:
            _, jobs = self.json("GET", "/api/jobs")
            if jobs["tasks"] and jobs["tasks"][0]["status"] not in ("queued", "running"):
                break
            time.sleep(0.1)
        self.assertEqual(jobs["tasks"][0]["status"], "done", jobs)


if __name__ == "__main__":
    unittest.main()


class ServerScriptsImportTest(ServerTestBase):
    def test_scripts_follow_the_work_folder(self):
        """Switching the work folder switches the series of story scripts shown in tab 1."""
        for season, story in (("s1", "a"), ("s2", "b")):
            os.makedirs(os.path.join(self.root, season), exist_ok=True)
            os.makedirs(os.path.join(self.root, "stories_" + story))
            with open(os.path.join(self.root, "stories_" + story, f"EP01_{story}.md"), "w", encoding="utf-8") as f:
                f.write(f"# 系列{story}\n內容")
            self.json("POST", "/api/workdir", {"path": season})
            self.json("POST", "/api/folder", {"patch": {"scripts_dir": "stories_" + story}})
        self.json("POST", "/api/workdir", {"path": "s1"})
        self.assertEqual(self.json("GET", "/api/scripts")[1]["scripts"][0]["title"], "系列a")
        self.json("POST", "/api/workdir", {"path": "s2"})
        self.assertEqual(self.json("GET", "/api/scripts")[1]["scripts"][0]["title"], "系列b")

    def test_script_dirs_endpoint(self):
        os.makedirs(os.path.join(self.root, "stories"))
        touch(os.path.join(self.root, "stories", "EP01_x.md"))
        status, data = self.json("GET", "/api/script-dirs")
        self.assertEqual(status, 200)
        self.assertEqual(data["dirs"], [{"dir": "stories", "episodes": 1}])
        status, html, _ = self.request("GET", "/")
        self.assertIn(b'id="script-dir-dialog"', html)

    def test_scripts_tab_has_its_own_folder_switch(self):
        status, html, _ = self.request("GET", "/")
        self.assertIn(b'id="scripts-workdir"', html)
        status, js, _ = self.request("GET", "/static/workflow.js")
        self.assertIn(b"workdir-changed", js)

    def test_scripts_and_import_endpoints(self):
        stories = os.path.join(self.root, "stories")
        os.makedirs(stories)
        with open(os.path.join(stories, "EP01_x.md"), "w", encoding="utf-8") as f:
            f.write("# 標題\n內容")
        downloads = os.path.join(self.tmp.name, "dl")
        os.makedirs(downloads)
        touch(os.path.join(downloads, "Cover.png"), b"png")
        self.svc.settings.update({"downloads_dir": downloads})
        self.json("POST", "/api/workdir", {"path": "s1"})
        self.json("POST", "/api/folder", {"patch": {"scripts_dir": "stories"}})
        status, data = self.json("GET", "/api/scripts")
        self.assertEqual(data["scripts"][0]["title"], "標題")
        self.assertEqual(data["active"], "")
        status, data = self.json("GET", "/api/theme-prompt?rel=EP01_x.md")
        self.assertIn("內容", data["text"])
        self.json("POST", "/api/script-active", {"rel": "EP01_x.md"})
        self.assertEqual(self.json("GET", "/api/scripts")[1]["active"], "EP01_x.md")
        status, body, headers = self.request("GET", "/script-file?rel=EP01_x.md")
        self.assertEqual(status, 200)
        self.assertIn("attachment", headers["Content-Disposition"])
        status, _, _ = self.request("GET", "/script-file?rel=../s1/EP01%20a.m4a")
        self.assertEqual(status, 404)
        status, body, _ = self.request("GET", "/download-file?name=Cover.png")
        self.assertEqual(body, b"png")
        status, data = self.json("GET", "/api/downloads")
        self.assertEqual([i["name"] for i in data["items"]], ["Cover.png"])
        status, data = self.json("POST", "/api/import", {"items": [
            {"name": "Cover.png", "label": "EP01", "title": "封面", "role": "image"}]})
        self.assertEqual(data["imported"], ["EP01 封面.png"])


class ServerYouTubeTest(ServerTestBase):
    def test_status_and_secret_upload(self):
        status, data = self.json("GET", "/api/youtube/status")
        self.assertFalse(data["client_secret"])
        status, data = self.json("POST", "/api/youtube/client-secret", raw=b'{"installed":{"client_id":"a","client_secret":"b"}}')
        self.assertEqual(status, 200)
        self.assertTrue(data["client_secret"])
        status, data = self.json("POST", "/api/youtube/client-secret", raw=b'nope')
        self.assertEqual(status, 400)

    def test_meta_and_publish_guard(self):
        self.json("POST", "/api/workdir", {"path": "s1"})
        status, data = self.json("GET", "/api/meta?id=EP01%20a.m4a")
        self.assertEqual(data["computed"]["title"], "EP01 a")
        self.svc.state().update_row("EP01 a.m4a", {"youtube": {"video_id": "X"}})
        status, data = self.json("POST", "/api/publish", {"ids": ["EP01 a.m4a"]})
        self.assertEqual(status, 400)
        self.assertIn("已上傳過", data["error"])


class KeepAliveBodyTest(ServerTestBase):
    """A POST route that ignores its JSON body must not leave the body on a keep-alive connection
    (the browser's next request was parsed as '{}GET ...' → 501 "Unsupported method ('{}GET')")."""

    def test_unread_post_body_does_not_corrupt_next_request(self):
        import http.client
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            conn.request("POST", "/api/youtube/disconnect", body=b"{}",
                         headers={"X-Luna-Studio": "1", "Content-Type": "application/json"})
            first = conn.getresponse()
            first.read()
            self.assertEqual(first.status, 200)
            conn.request("GET", "/api/youtube/status")
            second = conn.getresponse()
            second.read()
            self.assertEqual(second.status, 200)
        finally:
            conn.close()
