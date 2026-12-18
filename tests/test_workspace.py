import os
import tempfile
import unittest

from luna_studio.workspace import SHARED_DIRNAME, Workspace
from tests.media_fixtures import touch


class WorkspaceTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        os.makedirs(os.path.join(self.root, "season1", "nested"))
        os.makedirs(os.path.join(self.root, "empty"))
        os.makedirs(os.path.join(self.root, ".hidden"))
        touch(os.path.join(self.root, "season1", "EP01 a.m4a"))
        touch(os.path.join(self.root, "season1", "nested", "x.png"))
        touch(os.path.join(self.root, ".hidden", "y.mp3"))
        self.outside = tempfile.TemporaryDirectory()
        self.ws = Workspace(self.root)

    def tearDown(self):
        self.tmp.cleanup()
        self.outside.cleanup()

    def test_defaults_to_root(self):
        self.assertEqual(self.ws.rel_dir, "")
        self.assertEqual(self.ws.dir, os.path.realpath(self.root))

    def test_set_dir_inside_root(self):
        self.ws.set_dir("season1")
        self.assertEqual(self.ws.rel_dir, "season1")

    def test_set_dir_rejects_escape(self):
        for bad in ["..", "../", "season1/../..", self.outside.name]:
            with self.assertRaises(ValueError, msg=bad):
                self.ws.set_dir(bad)

    def test_set_dir_rejects_symlink_escape(self):
        link = os.path.join(self.root, "link")
        os.symlink(self.outside.name, link)
        with self.assertRaises(ValueError):
            self.ws.set_dir("link")

    def test_set_dir_rejects_missing(self):
        with self.assertRaises(ValueError):
            self.ws.set_dir("nope")

    def test_resolve_file_name_only(self):
        self.ws.set_dir("season1")
        self.assertEqual(self.ws.resolve("EP01 a.m4a"),
                         os.path.join(os.path.realpath(self.root), "season1", "EP01 a.m4a"))
        for bad in ["../x", "nested/x.png", "", ".", "..", "/etc/passwd"]:
            with self.assertRaises(ValueError, msg=bad):
                self.ws.resolve(bad)

    def test_list_dirs_with_media(self):
        dirs = self.ws.list_dirs()
        self.assertIn("season1", dirs)
        self.assertIn("season1/nested", dirs)
        self.assertNotIn("empty", dirs)
        self.assertNotIn(".hidden", dirs)

    def test_list_dirs_includes_configured_empty_folder(self):
        os.makedirs(os.path.join(self.root, "new_season"))
        with open(os.path.join(self.root, "new_season", ".luna_studio.json"), "w") as f:
            f.write("{}")
        self.assertIn("new_season", self.ws.list_dirs())

    def test_list_files_classifies(self):
        self.ws.set_dir("season1")
        touch(os.path.join(self.ws.dir, "b.mp4"))
        touch(os.path.join(self.ws.dir, "c.partial.mp4"))
        touch(os.path.join(self.ws.dir, "notes.txt"))
        files = self.ws.list_media()
        self.assertEqual([f.name for f in files.audios], ["EP01 a.m4a"])
        self.assertEqual([f.name for f in files.videos], ["b.mp4"])
        self.assertEqual(files.images, [])



class SharedAssetsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = os.path.realpath(self.tmp.name)
        os.makedirs(os.path.join(self.root, "season1"))
        os.makedirs(os.path.join(self.root, SHARED_DIRNAME))
        touch(os.path.join(self.root, SHARED_DIRNAME, "Luna 主題曲.mp3"))
        touch(os.path.join(self.root, SHARED_DIRNAME, "封面.png"))
        touch(os.path.join(self.root, SHARED_DIRNAME, "notes.txt"))
        self.ws = Workspace(self.root, "season1")

    def tearDown(self):
        self.tmp.cleanup()

    def test_resolve_shared_from_any_season(self):
        self.assertEqual(self.ws.resolve("shared:封面.png"), os.path.join(self.root, SHARED_DIRNAME, "封面.png"))
        for bad in ["shared:../x.png", "shared:", "shared:a/b.png", "shared:.."]:
            with self.assertRaises(ValueError, msg=bad):
                self.ws.resolve(bad)

    def test_resolve_own_refuses_shared(self):
        with self.assertRaises(ValueError):
            self.ws.resolve_own("shared:封面.png")
        self.assertEqual(self.ws.resolve_own("a.png"), os.path.join(self.root, "season1", "a.png"))

    def test_list_shared(self):
        shared = self.ws.list_shared()
        self.assertEqual([f.name for f in shared.audios], ["shared:Luna 主題曲.mp3"])
        self.assertEqual([f.name for f in shared.images], ["shared:封面.png"])
        self.assertEqual(self.ws.list_media().audios, [])  # never mixed into the season's own files

    def test_shared_folder_is_not_a_season(self):
        self.assertNotIn(SHARED_DIRNAME, self.ws.list_dirs())

    def test_no_shared_folder(self):
        os.rename(os.path.join(self.root, SHARED_DIRNAME), os.path.join(self.root, "x"))
        self.assertEqual(self.ws.list_shared().images, [])


if __name__ == "__main__":
    unittest.main()
