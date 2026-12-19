import os
import tempfile
import time
import unittest

from luna_studio.importer import build_import_name, scan_downloads
from luna_studio.scripts import find_script_dirs, parse_cast, parse_script_meta, scan_scripts
from tests.media_fixtures import touch


class ScriptMetaTest(unittest.TestCase):
    def test_h1_and_italic_subtitle(self):
        text = "# 織潮星・第七部《微語林的一年》EP01　火床留下的東西\n\n*What the Fire Bed Kept*\n*初稿 v0.1｜中文導讀*\n\n---\n"
        meta = parse_script_meta(text)
        self.assertEqual(meta["title"], "織潮星・第七部《微語林的一年》EP01　火床留下的東西")
        self.assertEqual(meta["subtitle"], "What the Fire Bed Kept")

    def test_episode_heading_under_series_h1(self):
        text = "# 露娜與八茶 第二部 回聲以北\n\n## EP03 倒著升起的星雨\n\n*The Stars That Rose from Below*\n\n## 開篇介紹\n"
        meta = parse_script_meta(text)
        self.assertEqual(meta["title"], "EP03 倒著升起的星雨")
        self.assertEqual(meta["episode_title"], "倒著升起的星雨")
        self.assertEqual(meta["series_title"], "露娜與八茶 第二部 回聲以北")
        self.assertEqual(meta["subtitle"], "The Stars That Rose from Below")

    def test_episode_title_from_h1(self):
        meta = parse_script_meta("# 織潮星・第五部 EP22　五位的晚餐\n\n*Supper for Five*\n")
        self.assertEqual(meta["episode_title"], "五位的晚餐")
        self.assertEqual(meta["series_title"], "")
        meta = parse_script_meta("# EP01　第三聲沒有來\n\n*The Third Call*\n")
        self.assertEqual(meta["episode_title"], "第三聲沒有來")

    def test_episode_marker_at_end_of_h1_title_in_next_heading(self):
        meta = parse_script_meta("# 《系列甲》第二部・線A EP09\n## 雪中的名字\n### A Name in Snow\n\n> 篇章定位\n")
        self.assertEqual(meta["episode_title"], "雪中的名字")
        self.assertEqual(meta["series_title"], "《系列甲》第二部・線A")
        meta = parse_script_meta("# *Series A*, Part II — Thread, EP10\n## First, Let Us See\n")
        self.assertEqual(meta["episode_title"], "First, Let Us See")

    def test_half_episode_and_emphasis_in_heading(self):
        meta = parse_script_meta("# Ep 1.5 — *The Night Falls*\n### Part Two\n")
        self.assertEqual(meta["episode_title"], "The Night Falls")
        meta = parse_script_meta("# 《系列乙》EP16 · 湖畔（By the Water）\n")
        self.assertEqual(meta["episode_title"], "湖畔（By the Water）")
        meta = parse_script_meta("# Ep 04 — *Two Ways/Three Ways*\n")
        self.assertEqual(meta["episode_title"], "Two Ways/Three Ways")

    def test_no_heading(self):
        self.assertEqual(parse_script_meta("just text"),
                         {"title": "", "subtitle": "", "episode_title": "", "series_title": ""})

    def test_bom_and_h2_ignored(self):
        meta = parse_script_meta("﻿## not title\n# Real\n")
        self.assertEqual(meta["title"], "Real")


class ParseCastTest(unittest.TestCase):
    def test_bold_list_items(self):
        text = ("# EP01\n\n### 登場人物\n- **霧歌 Mistcaller、斷潮 Tidebreak：**三狼搜索隊。\n"
                "- **露娜 Luna：**潮歌家族虎鯨。\n- **礁居夥伴：**透明蝦。\n\n## 1.1 開始\n- **不是角色：**正文\n")
        self.assertEqual(parse_cast(text), ["霧歌 Mistcaller", "斷潮 Tidebreak", "露娜 Luna", "礁居夥伴"])

    def test_table_first_column(self):
        text = ("# EP01\n## Key Characters／本集主要角色\n| Character | Identity |\n| :--- | :--- |\n"
                "| **Oqi／歐奇** | Brown bear |\n| Gorm | 狼 |\n\n## Geography\n| 地點 | 說明 |\n|---|---|\n| 白石 | x |\n")
        self.assertEqual(parse_cast(text), ["Oqi／歐奇", "Gorm"])

    def test_nested_under_before_the_story(self):
        text = "# EP\n## Before the Story\n### The Wolves We Follow\n- **Kaia** — pathfinder\n- Tarn: elder\n"
        self.assertEqual(parse_cast(text), ["Kaia", "Tarn"])

    def test_several_names_in_one_item(self):
        text = "# EP\n### Characters\n- **Gorm, Sarka, Vik, and the hearth speakers:** x\n- **Pip and Clove** — twins\n"
        self.assertEqual(parse_cast(text), ["Gorm", "Sarka", "Vik", "the hearth speakers", "Pip", "Clove"])

    def test_no_section(self):
        self.assertEqual(parse_cast("# EP01\n本文"), [])


class ScanScriptsTest(unittest.TestCase):
    def test_scan_keyed_markdown(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "Episodes"))
            with open(os.path.join(d, "Episodes", "Part_V_EP02_Two.md"), "w", encoding="utf-8") as f:
                f.write("# Two Visitors\n*sub*\n")
            touch(os.path.join(d, "Episodes", "EP01_One.md"))
            touch(os.path.join(d, "全集.md"))
            touch(os.path.join(d, "EP03.png"))
            entries = scan_scripts(d)
            self.assertEqual([e.rel for e in entries], ["Episodes/EP01_One.md", "Episodes/Part_V_EP02_Two.md"])
            self.assertEqual(entries[1].key.id, "P5-EP02")
            self.assertEqual(entries[1].title, "Two Visitors")
            self.assertEqual(entries[0].title, "One")

    def test_archive_folders_skipped(self):
        with tempfile.TemporaryDirectory() as d:
            touch(os.path.join(d, "Ep01_a.md"))
            for archive in ("_Archive_舊版與重複檔", "舊版_2026"):
                os.makedirs(os.path.join(d, archive))
                touch(os.path.join(d, archive, "Ep01_a_v1.md"))
            self.assertEqual([e.rel for e in scan_scripts(d)], ["Ep01_a.md"])


def put(root, rel):
    os.makedirs(os.path.dirname(os.path.join(root, rel)), exist_ok=True)
    touch(os.path.join(root, rel))


class FindScriptDirsTest(unittest.TestCase):
    def test_lists_folders_holding_episode_scripts(self):
        with tempfile.TemporaryDirectory() as root:
            for rel in ("DB/Line/Part_1/EP01_a.md", "DB/Line/Part_1/EP02_b.md", "Series/分集正文/EP01.md",
                        "DB/Line/_Archive_old/EP01.md", "DB/Line/Part_1/舊版_x/EP01.md", ".hidden/EP01.md",
                        "backup/copy/EP01.md", "Notes/readme.md", "Media/EP01 a.m4a"):
                put(root, rel)
            found = find_script_dirs(root)
            self.assertEqual(found, [{"dir": "DB/Line/Part_1", "episodes": 2},
                                     {"dir": "Series/分集正文", "episodes": 1}])

    def test_depth_limit(self):
        with tempfile.TemporaryDirectory() as root:
            put(root, "a/b/c/EP01.md")
            self.assertEqual(find_script_dirs(root, max_depth=2), [])
            self.assertEqual(find_script_dirs(root, max_depth=3)[0]["dir"], "a/b/c")


class ImportNameTest(unittest.TestCase):
    def test_label_and_title(self):
        self.assertEqual(build_import_name("EP05", "虎鯨的新家", ".m4a"), "EP05 虎鯨的新家.m4a")

    def test_unsafe_characters_removed(self):
        self.assertEqual(build_import_name("EP05", 'a/b:c*?"<>|', ".png"), "EP05 a b c.png")

    def test_empty_title_and_label(self):
        self.assertEqual(build_import_name("", "", ".mp3"), "untitled.mp3")
        self.assertEqual(build_import_name("Part2 EP01", "", ".png"), "Part2 EP01.png")


class ScanDownloadsTest(unittest.TestCase):
    def test_recent_media_only_and_skip_imported(self):
        with tempfile.TemporaryDirectory() as d:
            touch(os.path.join(d, "Luna_s_Gentle_Ocean_Journey.png"))
            touch(os.path.join(d, "EP07 虎鯨的洋流告別.m4a"))
            touch(os.path.join(d, "Theme_Song.mp3"))
            touch(os.path.join(d, "movie.torrent"))
            old = touch(os.path.join(d, "old.png"))
            past = time.time() - 30 * 86400
            os.utime(old, (past, past))
            entries = scan_downloads(d, days=7, imported=set(), music_exts=[".mp3"])
            names = {e["name"]: e for e in entries}
            self.assertEqual(set(names), {"Luna_s_Gentle_Ocean_Journey.png", "EP07 虎鯨的洋流告別.m4a", "Theme_Song.mp3"})
            self.assertEqual(names["Theme_Song.mp3"]["role"], "music")
            self.assertEqual(names["EP07 虎鯨的洋流告別.m4a"]["role"], "narration")
            self.assertEqual(names["EP07 虎鯨的洋流告別.m4a"]["key"], "EP07")
            self.assertEqual(names["Luna_s_Gentle_Ocean_Journey.png"]["role"], "image")
            skip = {names["Theme_Song.mp3"]["fingerprint"]}
            again = scan_downloads(d, days=7, imported=skip, music_exts=[".mp3"])
            self.assertNotIn("Theme_Song.mp3", {e["name"] for e in again})

    def test_missing_dir(self):
        self.assertEqual(scan_downloads("/nonexistent/x", 7, set(), [".mp3"]), [])


if __name__ == "__main__":
    unittest.main()
