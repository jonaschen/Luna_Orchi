import unittest

from luna_studio.board import build_board, classify_audio
from luna_studio.workspace import FileEntry, MediaListing

FOLDER = {"auto_music": "outro", "default_image": None, "default_intro": None, "default_outro": None}


def listing(images=(), audios=(), videos=(), mtimes=None):
    mtimes = mtimes or {}
    mk = lambda n: FileEntry(n, 1, mtimes.get(n, 100.0))
    return MediaListing([mk(n) for n in images], [mk(n) for n in audios], [mk(n) for n in videos])


def row_of(board, rid):
    return next(r for r in board["stories"] + board["music"] if r["id"] == rid)


class ClassifyTest(unittest.TestCase):
    def test_by_extension_and_override(self):
        self.assertEqual(classify_audio("a.m4a", {}, [".mp3"]), "narration")
        self.assertEqual(classify_audio("a.mp3", {}, [".mp3"]), "music")
        self.assertEqual(classify_audio("a.m4a", {"a.m4a": "music"}, [".mp3"]), "music")
        self.assertEqual(classify_audio("a.mp3", {"a.mp3": "ignore"}, [".mp3"]), "ignore")


class BoardMatchingTest(unittest.TestCase):
    def build(self, files, rows=None, folder=None, roles=None, scripts=None):
        return build_board(files, {"folder": dict(FOLDER, **(folder or {})), "rows": rows or {},
                                   "roles": roles or {}}, music_exts=[".mp3"], scripts=scripts or [])

    def test_one_row_per_narration_with_matched_assets(self):
        b = self.build(listing(images=["EP04 The road.png", "EP05 x.png"],
                               audios=["EP04 留給狼群的冰下出口.m4a", "EP04 Theme.mp3"]))
        self.assertEqual([r["id"] for r in b["stories"]], ["EP04 留給狼群的冰下出口.m4a"])
        r = b["stories"][0]
        self.assertEqual(r["ep"], "EP04")
        self.assertEqual(r["title"], "留給狼群的冰下出口")
        self.assertEqual(r["image"], "EP04 The road.png")
        self.assertEqual(r["image_source"], "auto")
        self.assertEqual(r["outro"], "EP04 Theme.mp3")
        self.assertIsNone(r["intro"])
        self.assertEqual(r["output"], "EP04 留給狼群的冰下出口.mp4")
        self.assertEqual([m["id"] for m in b["music"]], ["EP04 Theme.mp3"])

    def test_part_aware_matching(self):
        b = self.build(listing(images=["New Part2 EP05 a.png", "New Part3 EP05 b.png"],
                               audios=["New Part3 EP05 c.m4a"]))
        self.assertEqual(b["stories"][0]["image"], "New Part3 EP05 b.png")

    def test_fallback_to_same_episode_number(self):
        b = self.build(listing(images=["EP05 a.png"], audios=["New Part2 EP05 c.m4a"]))
        self.assertEqual(b["stories"][0]["image"], "EP05 a.png")

    def test_ambiguous_flagged(self):
        b = self.build(listing(images=["EP05 a.png", "EP05 b.png"], audios=["EP05 c.m4a"]))
        r = b["stories"][0]
        self.assertTrue(r["image_ambiguous"])
        self.assertEqual(r["image_candidates"], ["EP05 a.png", "EP05 b.png"])

    def test_folder_default_image_when_no_match(self):
        b = self.build(listing(images=["cover.png"], audios=["沒有編號.m4a"]),
                       folder={"default_image": "cover.png"})
        self.assertEqual(b["stories"][0]["image"], "cover.png")
        self.assertEqual(b["stories"][0]["image_source"], "default")

    def test_overrides_win_and_empty_means_none(self):
        b = self.build(listing(images=["EP04 a.png", "other.png"], audios=["EP04 x.m4a", "EP04 t.mp3"]),
                       rows={"EP04 x.m4a": {"image": "other.png", "outro": ""}})
        r = b["stories"][0]
        self.assertEqual((r["image"], r["image_source"]), ("other.png", "override"))
        self.assertIsNone(r["outro"])

    def test_override_to_missing_file_reported(self):
        b = self.build(listing(audios=["EP04 x.m4a"]), rows={"EP04 x.m4a": {"image": "gone.png"}})
        r = b["stories"][0]
        self.assertIsNone(r["image"])
        self.assertIn("gone.png", " ".join(r["warnings"]))

    def test_auto_music_modes(self):
        files = listing(audios=["EP04 x.m4a", "EP04 t.mp3"])
        both = self.build(files, folder={"auto_music": "both"})["stories"][0]
        self.assertEqual((both["intro"], both["outro"]), ("EP04 t.mp3", "EP04 t.mp3"))
        none = self.build(files, folder={"auto_music": "none"})["stories"][0]
        self.assertEqual((none["intro"], none["outro"]), (None, None))

    def test_folder_default_intro(self):
        b = self.build(listing(audios=["EP04 x.m4a", "主題曲.mp3"]), folder={"default_intro": "主題曲.mp3"})
        self.assertEqual(b["stories"][0]["intro"], "主題曲.mp3")

    def test_render_status(self):
        files = listing(images=["EP04 a.png"], audios=["EP04 x.m4a", "EP05 y.m4a"],
                        videos=["EP04 x.mp4", "EP05 y.mp4"],
                        mtimes={"EP04 x.mp4": 200.0, "EP05 y.mp4": 50.0})
        b = self.build(files)
        self.assertEqual(row_of(b, "EP04 x.m4a")["render_status"], "done")
        self.assertEqual(row_of(b, "EP05 y.m4a")["render_status"], "stale")

    def test_not_rendered(self):
        b = self.build(listing(audios=["EP04 x.m4a"]))
        self.assertEqual(b["stories"][0]["render_status"], "none")

    def test_role_override_moves_file_between_tables(self):
        b = self.build(listing(audios=["EP04 x.m4a", "Song.m4a", "old.mp3"]),
                       roles={"Song.m4a": "music", "old.mp3": "ignore"})
        self.assertEqual([r["id"] for r in b["stories"]], ["EP04 x.m4a"])
        self.assertEqual([r["id"] for r in b["music"]], ["Song.m4a"])

    def test_sorted_by_episode_then_name(self):
        b = self.build(listing(audios=["EP10 a.m4a", "EP2 b.m4a", "無編號.m4a", "Part2 EP01 c.m4a"]))
        self.assertEqual([r["id"] for r in b["stories"]], ["EP2 b.m4a", "EP10 a.m4a", "Part2 EP01 c.m4a", "無編號.m4a"])

    def test_hidden_and_youtube_passthrough(self):
        b = self.build(listing(audios=["EP04 x.m4a"]),
                       rows={"EP04 x.m4a": {"hidden": True, "youtube": {"video_id": "abc"}}})
        r = b["stories"][0]
        self.assertTrue(r["hidden"])
        self.assertEqual(r["youtube"]["video_id"], "abc")

    def test_script_match(self):
        b = self.build(listing(audios=["EP04 x.m4a"]),
                       scripts=[("EP04", "/s/EP04_a.md"), ("EP05", "/s/EP05_b.md")])
        self.assertEqual(b["stories"][0]["script"], "/s/EP04_a.md")

    def test_pending_scripts_without_narration(self):
        b = self.build(listing(images=["P7 EP02 封面.png"], audios=["EP01 x.m4a", "Other.m4a"]),
                       rows={"Other.m4a": {"script": "/s/EP03_c.md"}},
                       scripts=[("P7-EP01", "/s/EP01_a.md"), ("P7-EP02", "/s/EP02_b.md"),
                                ("P7-EP03", "/s/EP03_c.md"), ("P7-EP02.5", "/s/EP02.5_d.md")])
        pending = b["pending"]
        self.assertEqual([p["script"] for p in pending], ["/s/EP02_b.md", "/s/EP02.5_d.md"])
        self.assertEqual((pending[0]["key"], pending[0]["ep"], pending[0]["label"]), ("P7-EP02", "EP02", "Part7 EP02"))
        self.assertEqual(pending[0]["title"], "b")
        self.assertEqual(pending[0]["image"], "P7 EP02 封面.png")
        self.assertIsNone(pending[1]["image"])

    def test_no_scripts_no_pending(self):
        self.assertEqual(self.build(listing(audios=["EP01 x.m4a"]))["pending"], [])

    def test_shared_assets_as_defaults_and_overrides(self):
        shared = listing(images=["shared:封面.png"], audios=["shared:主題曲.mp3"], mtimes={"shared:主題曲.mp3": 500.0})
        folder = {"default_image": "shared:封面.png", "default_outro": "shared:主題曲.mp3"}
        b = build_board(listing(audios=["EP01 a.m4a", "EP02 b.m4a"]),
                        {"folder": dict(FOLDER, **folder), "rows": {"EP02 b.m4a": {"intro": "shared:主題曲.mp3"}},
                         "roles": {}}, music_exts=[".mp3"], shared=shared)
        self.assertEqual([r["id"] for r in b["stories"]], ["EP01 a.m4a", "EP02 b.m4a"])  # shared audio is no row
        self.assertEqual(b["music"], [])
        r1, r2 = row_of(b, "EP01 a.m4a"), row_of(b, "EP02 b.m4a")
        self.assertEqual((r1["image"], r1["image_source"]), ("shared:封面.png", "default"))
        self.assertEqual((r1["outro"], r1["outro_source"]), ("shared:主題曲.mp3", "default"))
        self.assertEqual((r2["intro"], r2["intro_source"]), ("shared:主題曲.mp3", "override"))
        self.assertEqual(r2["warnings"], [])

    def test_shared_asset_change_changes_render_signature(self):
        folder = {"default_image": "shared:封面.png"}
        sig = lambda t: row_of(build_board(listing(audios=["EP01 a.m4a"]), {"folder": dict(FOLDER, **folder)},
                                           music_exts=[".mp3"],
                                           shared=listing(images=["shared:封面.png"], mtimes={"shared:封面.png": t})),
                               "EP01 a.m4a")["render_sig"]
        self.assertNotEqual(sig(1.0), sig(2.0))

    def test_half_episode_is_its_own_row(self):
        b = self.build(listing(images=["EP02 a.png", "EP02.5 b.png"], audios=["EP02 主篇.m4a", "EP02.5 間章.m4a"]),
                       scripts=[("EP02", "/s/EP02_a.md"), ("EP02.5", "/s/EP02.5_b.md")])
        main, half = row_of(b, "EP02 主篇.m4a"), row_of(b, "EP02.5 間章.m4a")
        self.assertEqual((main["ep"], half["ep"]), ("EP02", "EP02.5"))
        self.assertEqual((main["image"], half["image"]), ("EP02 a.png", "EP02.5 b.png"))
        self.assertEqual((main["script"], half["script"]), ("/s/EP02_a.md", "/s/EP02.5_b.md"))
        self.assertNotIn("output_conflict", half.get("warnings", []))

    def test_music_row_image(self):
        b = self.build(listing(images=["EP04 a.png"], audios=["EP04 t.mp3", "Free.mp3"]),
                       folder={"default_image": "EP04 a.png"})
        self.assertEqual(row_of(b, "EP04 t.mp3")["image"], "EP04 a.png")
        self.assertEqual(row_of(b, "Free.mp3")["image_source"], "default")
        self.assertEqual(row_of(b, "Free.mp3")["kind"], "music")


if __name__ == "__main__":
    unittest.main()
