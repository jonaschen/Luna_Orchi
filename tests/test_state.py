import json
import os
import tempfile
import unittest

from luna_studio.state import ProjectState, STATE_FILE


class ProjectStateTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, STATE_FILE)

    def tearDown(self):
        self.tmp.cleanup()

    def test_defaults(self):
        st = ProjectState(self.path)
        self.assertEqual(st.folder()["auto_music"], "outro")
        self.assertEqual(st.row("x"), {})

    def test_update_row_persists_and_none_deletes(self):
        st = ProjectState(self.path)
        st.update_row("EP01 a.m4a", {"image": "a.png", "outro": ""})
        st.update_row("EP01 a.m4a", {"image": None})
        again = ProjectState(self.path)
        self.assertEqual(again.row("EP01 a.m4a"), {"outro": ""})

    def test_meta_is_merged_not_replaced(self):
        st = ProjectState(self.path)
        st.update_row("r", {"meta": {"title": "T"}})
        st.update_row("r", {"meta": {"tags": "a,b"}})
        self.assertEqual(st.row("r")["meta"], {"title": "T", "tags": "a,b"})

    def test_folder_update_validates_auto_music(self):
        st = ProjectState(self.path)
        st.update_folder({"series_name": "露娜與八茶", "auto_music": "both"})
        self.assertEqual(ProjectState(self.path).folder()["series_name"], "露娜與八茶")
        with self.assertRaises(ValueError):
            st.update_folder({"auto_music": "loud"})
        with self.assertRaises(ValueError):
            st.update_folder({"nonsense": 1})

    def test_roles(self):
        st = ProjectState(self.path)
        st.set_role("song.m4a", "music")
        self.assertEqual(ProjectState(self.path).roles(), {"song.m4a": "music"})
        st.set_role("song.m4a", None)
        self.assertEqual(st.roles(), {})
        with self.assertRaises(ValueError):
            st.set_role("x", "drums")

    def test_corrupt_file_is_backed_up(self):
        with open(self.path, "w") as f:
            f.write("{not json")
        st = ProjectState(self.path)
        self.assertEqual(st.row("x"), {})
        self.assertTrue(os.path.exists(self.path + ".bak"))

    def test_atomic_write_is_valid_json(self):
        st = ProjectState(self.path)
        st.update_row("a", {"hidden": True})
        with open(self.path, encoding="utf-8") as f:
            self.assertTrue(json.load(f)["rows"]["a"]["hidden"])

    def test_rename_row_moves_record(self):
        st = ProjectState(self.path)
        st.update_row("old.m4a", {"image": "a.png"})
        st.rename_row("old.m4a", "new.m4a")
        self.assertEqual(st.row("new.m4a"), {"image": "a.png"})
        self.assertEqual(st.row("old.m4a"), {})


if __name__ == "__main__":
    unittest.main()
