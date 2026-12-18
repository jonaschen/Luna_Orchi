import os
import tempfile
import unittest

from luna_studio.config import SettingsStore


class SettingsStoreTest(unittest.TestCase):
    def test_defaults_and_deep_update(self):
        with tempfile.TemporaryDirectory() as d:
            s = SettingsStore(d)
            self.assertEqual(s.get()["render"]["fps"], 2)
            s.update({"render": {"fps": 4}})
            again = SettingsStore(d).get()
            self.assertEqual(again["render"]["fps"], 4)
            self.assertEqual(again["render"]["crf"], 18)
            self.assertFalse(again["render"]["loudnorm"])
            s.update({"render": {"loudnorm": True}})
            self.assertTrue(SettingsStore(d).render_settings().loudnorm)

    def test_invalid_render_settings_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            s = SettingsStore(d)
            with self.assertRaises(ValueError):
                s.update({"render": {"preset": "nope"}})
            self.assertEqual(s.get()["render"]["preset"], "veryfast")

    def test_unknown_top_level_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(ValueError):
                SettingsStore(d).update({"bogus": 1})

    def test_file_is_private(self):
        with tempfile.TemporaryDirectory() as d:
            s = SettingsStore(d)
            s.update({"render": {"fps": 3}})
            mode = os.stat(os.path.join(d, "settings.json")).st_mode & 0o777
            self.assertEqual(mode, 0o600)


if __name__ == "__main__":
    unittest.main()
