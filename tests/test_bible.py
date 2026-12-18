"""S8-1: story-bible index over the existing 故事資料庫 layout (synthetic names only — public repo)."""
import os
import tempfile
import unittest

from luna_studio import bible
from tests.media_fixtures import touch


def write(path, text="# t\n"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


class ClassifyTest(unittest.TestCase):
    def test_kinds(self):
        self.assertEqual(bible.classify("A/01_世界觀與設定/世界觀架構.md"), "setting")
        self.assertEqual(bible.classify("A/x/角色_正典登記.md"), "setting")
        self.assertEqual(bible.classify("A/02_大綱與篇章規劃/大綱.md"), "outline")
        self.assertEqual(bible.classify("A/02_大綱與分鏡/分鏡腳本.md"), "outline")
        self.assertEqual(bible.classify("W/第二部_線B大綱Review.md"), "outline")
        self.assertEqual(bible.classify("A/03_第一部正文_Ep01-Ep12/EP4_Some_Title.md"), "episode")
        self.assertEqual(bible.classify("A/02_章節草稿/第二十章_某家草稿.md"), "draft")
        self.assertEqual(bible.classify("A/03_正文/Prequel_Story.md"), "other")

    def test_episode_numbers_with_half_and_part(self):
        e = bible.episode_ref("B/05_第二部正文_Ep01-Ep12/Ep01.5_Night.md")
        self.assertEqual((e.part, e.ep, e.half), (2, 1, True))
        self.assertEqual(e.label, "EP01.5")
        e = bible.episode_ref("C/04_第二部 某界/Part_Two_EP04_Road.md")
        self.assertEqual((e.part, e.ep, e.half), (2, 4, False))
        e = bible.episode_ref("C/03_編年史正文_EP11-EP22/EP14_Meadow.md")
        self.assertEqual((e.part, e.ep), (None, 14))
        self.assertIsNone(bible.episode_ref("C/x/Prequel.md"))

    def test_versions_and_copies(self):
        self.assertEqual(bible.doc_identity("世界觀架構_v2.md"), ("世界觀架構", (2,), False))
        self.assertEqual(bible.doc_identity("世界觀：架構.md"), ("世界觀_架構", (1,), False))
        self.assertEqual(bible.doc_identity("分集大綱_v1.2.md"), ("分集大綱", (1, 2), False))
        self.assertEqual(bible.doc_identity("設定 (1).md"), ("設定", (1,), True))


class CanonLogTest(unittest.TestCase):
    def test_creates_section_then_appends(self):
        text = "# 記憶庫\n\n## Ⅲ. 目錄\n- a\n"
        once = bible.add_canon_entry(text, "2026-12-18", "線A", "新增角色 X", "A/EP05.md")
        self.assertIn(bible.CANON_HEADING, once)
        self.assertTrue(once.startswith(text.rstrip("\n")))
        self.assertIn("- 2026-12-18｜線A｜新增角色 X（來源：A/EP05.md）", once)
        twice = bible.add_canon_entry(once, "2026-12-19", "線B", "地名 Y 定名")
        self.assertEqual(twice.count(bible.CANON_HEADING), 1)
        self.assertLess(twice.index("2026-12-18"), twice.index("2026-12-19"))

    def test_appends_inside_section_not_after_next_heading(self):
        text = f"# M\n\n{bible.CANON_HEADING}\n- 2026-01-01｜A｜舊\n\n## Ⅴ. 其他\n- z\n"
        out = bible.add_canon_entry(text, "2026-12-18", "A", "新")
        self.assertLess(out.index("新"), out.index("## Ⅴ."))

    def test_rejects_multiline_or_empty(self):
        with self.assertRaises(ValueError):
            bible.add_canon_entry("", "2026-12-18", "A", "")
        with self.assertRaises(ValueError):
            bible.add_canon_entry("", "2026-12-18", "A", "a\nb")

    def test_append_to_file_atomic_with_backup(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "PROJECT_MEMORY.md")
            write(path, "# M\n")
            bible.append_canon_log(path, "2026-12-18", "A", "x")
            with open(path, encoding="utf-8") as f:
                self.assertIn("｜A｜x", f.read())
            with open(path + ".bak", encoding="utf-8") as f:
                self.assertEqual(f.read(), "# M\n")


class IndexTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        r = self.root = self.tmp.name
        write(os.path.join(r, "PROJECT_MEMORY.md"))
        write(os.path.join(r, "README.md"))
        # an old line whose files all reappear in a fuller line → superseded
        for base in ("01_線A", "01_線A_完整版"):
            write(os.path.join(r, base, "01_世界觀與設定", "世界觀架構.md"))
            write(os.path.join(r, base, "01_世界觀與設定", "世界觀架構_v2.md"))
            write(os.path.join(r, base, "03_第一部正文_Ep01-Ep12", "EP4_Four.md"))
        full = os.path.join(r, "01_線A_完整版")
        write(os.path.join(full, "01_世界觀與設定", "世界觀架構_v2 (1).md"))
        write(os.path.join(full, "02_大綱與篇章規劃", "分集大綱_v1.2.md"))
        write(os.path.join(full, "02_大綱與篇章規劃", "分集大綱_v2.0.md"))
        write(os.path.join(full, "05_第二部正文_Ep01-Ep12", "Ep01_One.md"))
        write(os.path.join(full, "05_第二部正文_Ep01-Ep12", "Ep01.5_Half.md"))
        write(os.path.join(full, "05_第二部正文_Ep01-Ep12", "Ep03_Three.md"))
        write(os.path.join(full, "05_第二部正文_Ep01-Ep12", "drive-download-1", "Ep03_Three.md"))
        write(os.path.join(full, "_Archive_舊版與重複檔", "Part_1", "EP99_Old.md"))
        write(os.path.join(full, "05_第二部正文_Ep01-Ep12", "舊版_第二部正文", "EP98_Old.md"))
        touch(os.path.join(full, "05_第二部正文_Ep01-Ep12", "drive-download-1.zip"))
        self.index = bible.build_index(r)

    def tearDown(self):
        self.tmp.cleanup()

    def line(self, name):
        return next(l for l in self.index["lines"] if l["dir"] == name)

    def test_memory_and_lines(self):
        self.assertEqual(self.index["memory"], "PROJECT_MEMORY.md")
        self.assertEqual(self.line("01_線A")["superseded_by"], "01_線A_完整版")
        self.assertIsNone(self.line("01_線A_完整版")["superseded_by"])

    def test_current_settings_skip_old_versions_and_copies(self):
        settings = self.line("01_線A_完整版")["settings"]
        current = [d["rel"] for d in settings if d["current"]]
        self.assertEqual(current, ["01_線A_完整版/01_世界觀與設定/世界觀架構_v2.md"])
        outlines = [d["rel"] for d in self.line("01_線A_完整版")["outlines"] if d["current"]]
        self.assertEqual(outlines, ["01_線A_完整版/02_大綱與篇章規劃/分集大綱_v2.0.md"])

    def test_episodes_latest_and_next_per_part(self):
        line = self.line("01_線A_完整版")
        labels = [(e["part"], e["label"]) for e in line["episodes"]]
        self.assertEqual(labels, [(1, "EP04"), (2, "EP01"), (2, "EP01.5"), (2, "EP03")])  # drive-download skipped
        self.assertEqual(line["parts"], [{"part": 1, "latest": "EP04", "next": "EP05"},
                                         {"part": 2, "latest": "EP03", "next": "EP04"}])

    def test_copy_only_group_keeps_lowest_copy(self):
        write(os.path.join(self.root, "05_跨線設定", "x", "報告 (3).md"))
        write(os.path.join(self.root, "05_跨線設定", "x", "報告 (2).md"))
        line = next(l for l in bible.build_index(self.root)["lines"] if l["dir"] == "05_跨線設定")
        self.assertEqual([d["name"] for d in line["settings"] if d["current"]], ["報告 (2).md"])

    def test_missing_root_rejected(self):
        with self.assertRaises(ValueError):
            bible.build_index(os.path.join(self.root, "missing"))


class CheckScriptTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        r = self.root = self.tmp.name
        write(os.path.join(r, "01_線A", "05_第二部正文", "EP01_One.md"))
        write(os.path.join(r, "01_線A", "05_第二部正文", "EP02_Two.md"))
        write(os.path.join(r, "01_線A_舊", "05_第二部正文", "EP01_One.md"))
        self.index = bible.build_index(r)

    def tearDown(self):
        self.tmp.cleanup()

    def check(self, rel, text=None):
        if text is None:  # heading carries the same episode number as the filename
            text = f"# 系列名 第二部 {bible.episode_ref(rel).label}\n## 本集標題\n\n> 篇章定位\n\n正文\n"
        return bible.check_script(self.index, rel, text)

    def test_good_next_episode(self):
        r = self.check("01_線A/05_第二部正文/EP03_Three.md")
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["warnings"], [])
        self.assertEqual((r["line"], r["part"], r["label"], r["title"]), ("01_線A", 2, "EP03", "本集標題"))
        self.assertTrue(r["ok"])

    def test_filename_without_episode_number(self):
        r = self.check("01_線A/05_第二部正文/Three.md", "# EP03\n")
        self.assertFalse(r["ok"])
        self.assertTrue(any("檔名" in e for e in r["errors"]))

    def test_heading_episode_must_match_filename(self):
        r = self.check("01_線A/05_第二部正文/EP03_Three.md", "# EP04 x\n")
        self.assertTrue(any("不一致" in e for e in r["errors"]))

    def test_heading_without_episode_number(self):
        r = self.check("01_線A/05_第二部正文/EP03_Three.md", "# 只有系列名\n\n正文\n")
        self.assertFalse(r["ok"])
        self.assertTrue(any("標題" in e for e in r["errors"]))

    def test_duplicate_episode_in_line(self):
        r = self.check("01_線A/05_第二部正文/EP02_Another.md")
        self.assertTrue(any("EP02" in e for e in r["errors"]))

    def test_rewriting_same_file_is_not_duplicate(self):
        r = self.check("01_線A/05_第二部正文/EP02_Two.md")
        self.assertEqual(r["errors"], [])

    def test_gap_is_warning(self):
        r = self.check("01_線A/05_第二部正文/EP05_Five.md")
        self.assertTrue(r["ok"])
        self.assertTrue(any("EP03" in w for w in r["warnings"]))

    def test_superseded_or_outside_line(self):
        r = self.check("01_線A_舊/05_第二部正文/EP03_x.md")
        self.assertTrue(any("01_線A" in e for e in r["errors"]))
        r = self.check("EP03_x.md", "# EP03\n")
        self.assertFalse(r["ok"])


class BibleCliTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.tmp.name, "db")
        write(os.path.join(self.db, "PROJECT_MEMORY.md"), "# M\n")
        write(os.path.join(self.db, "01_線A", "正文", "EP02_Two.md"))

    def tearDown(self):
        self.tmp.cleanup()

    def run_cli(self, *args):
        import contextlib, io
        from luna_studio import cli
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = cli.main(["bible", "--root", self.tmp.name, "--db", self.db, *args])
        return code, out.getvalue()

    def test_index_json(self):
        import json
        code, out = self.run_cli("--json")
        self.assertEqual(code, 0)
        data = json.loads(out)
        self.assertEqual(data["lines"][0]["parts"], [{"part": None, "latest": "EP02", "next": "EP03"}])

    def test_text_summary_lists_next_episode(self):
        code, out = self.run_cli()
        self.assertIn("01_線A", out)
        self.assertIn("EP03", out)

    def test_canon_log(self):
        code, _ = self.run_cli("--log", "新增地名 Y", "--line", "線A", "--source", "01_線A/正文/EP02_Two.md",
                               "--date", "2026-12-18")
        self.assertEqual(code, 0)
        with open(os.path.join(self.db, "PROJECT_MEMORY.md"), encoding="utf-8") as f:
            self.assertIn("- 2026-12-18｜線A｜新增地名 Y（來源：01_線A/正文/EP02_Two.md）", f.read())

    def test_check_file(self):
        import json
        path = os.path.join(self.db, "01_線A", "正文", "EP03_Three.md")
        write(path, "# EP03 標題\n\n正文\n")
        code, out = self.run_cli("--check", path, "--json")
        self.assertEqual(code, 0)
        self.assertTrue(json.loads(out)["ok"])
        write(path, "# 無集數\n")
        code, _ = self.run_cli("--check", path)
        self.assertEqual(code, 2)

    def test_default_dir_is_root_story_db(self):
        import contextlib, io
        from luna_studio import cli
        os.rename(self.db, os.path.join(self.tmp.name, bible.DEFAULT_DIRNAME))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = cli.main(["bible", "--root", self.tmp.name])
        self.assertEqual(code, 0)
        self.assertIn("01_線A", out.getvalue())


if __name__ == "__main__":
    unittest.main()
