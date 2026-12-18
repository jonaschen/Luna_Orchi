import unittest

from luna_studio.metadata import build_metadata, fill_template, format_chapters, parse_tags

YT = {"privacy": "private", "category_id": "24", "made_for_kids": False, "language": "zh-TW",
      "notify_subscribers": False, "title_template": "{ep} {title}",
      "description_template": "{series}｜{ep} {title}\n\n{script_subtitle}",
      "music_title_template": "{title}｜{series} 主題曲", "music_description_template": "{series} 主題曲",
      "tags": "睡前故事, podcast"}
FOLDER = {"series_name": "露娜與八茶", "playlist_id": "PL123", "tags": "虎鯨", "title_template": "", "description_template": ""}


def story(**kw):
    row = {"id": "EP04 留給狼群.m4a", "kind": "story", "ep": "EP04", "part": None, "title": "留給狼群", "meta": {}}
    row.update(kw)
    return row


class ChaptersTest(unittest.TestCase):
    def test_intro_story_outro(self):
        tl = [("intro", 0.0, 20.0), ("main", 20.5, 600.0), ("outro", 621.0, 90.0)]
        self.assertEqual(format_chapters(tl, "留給狼群"), "00:00 片頭曲\n00:20 留給狼群\n10:21 片尾曲")

    def test_hours(self):
        tl = [("intro", 0.0, 20.0), ("main", 20.0, 3700.0), ("outro", 3720.0, 60.0)]
        self.assertEqual(format_chapters(tl, "x").splitlines()[-1], "1:02:00 片尾曲")

    def test_youtube_rules_or_nothing(self):
        self.assertEqual(format_chapters([("main", 0.0, 600.0)], "x"), "")                       # < 3 chapters
        self.assertEqual(format_chapters([("intro", 0.0, 20.0), ("main", 20.0, 600.0)], "x"), "")
        short = [("intro", 0.0, 5.0), ("main", 5.0, 600.0), ("outro", 605.0, 60.0)]
        self.assertEqual(format_chapters(short, "x"), "")                                        # chapter < 10 s


class FillTemplateTest(unittest.TestCase):
    def test_unknown_placeholders_blank_and_braces_safe(self):
        self.assertEqual(fill_template("{ep} {nope} {title}", {"ep": "EP1", "title": "x"}), "EP1  x")
        self.assertEqual(fill_template("{ {ep} }", {"ep": "E"}), "{ E }")


class BuildMetadataTest(unittest.TestCase):
    def test_story_defaults(self):
        m = build_metadata(story(), FOLDER, YT, {"subtitle": "The Way", "episode_title": "冰下", "title": "EP04 冰下"})
        self.assertEqual(m["title"], "EP04 留給狼群")
        self.assertEqual(m["description"], "露娜與八茶｜EP04 留給狼群\n\nThe Way")
        self.assertEqual(m["tags"], ["睡前故事", "podcast", "虎鯨"])
        self.assertEqual((m["privacy"], m["playlist_id"], m["category_id"]), ("private", "PL123", "24"))
        self.assertFalse(m["made_for_kids"])

    def test_synopsis_cast_chapters_placeholders(self):
        yt = dict(YT, description_template="{synopsis}\n角色：{cast}\n\n{chapters}")
        m = build_metadata(story(), FOLDER, yt, {"synopsis": "三天前。", "cast": ["露娜 Luna", "八茶"]},
                           chapters="00:00 片頭曲\n00:20 x\n10:21 片尾曲")
        self.assertEqual(m["description"], "三天前。\n角色：露娜 Luna、八茶\n\n00:00 片頭曲\n00:20 x\n10:21 片尾曲")
        m = build_metadata(story(), FOLDER, yt, {})
        self.assertEqual(m["description"], "角色：")

    def test_folder_template_overrides_global(self):
        m = build_metadata(story(), dict(FOLDER, title_template="【{series}】{title}"), YT, {})
        self.assertEqual(m["title"], "【露娜與八茶】留給狼群")

    def test_row_meta_overrides_everything(self):
        row = story(meta={"title": "自訂標題", "tags": "a, b", "privacy": "unlisted", "description": "D"})
        m = build_metadata(row, FOLDER, YT, {})
        self.assertEqual((m["title"], m["description"], m["tags"], m["privacy"]), ("自訂標題", "D", ["a", "b"], "unlisted"))

    def test_music_templates(self):
        row = {"id": "Theme.mp3", "kind": "music", "ep": "", "part": None, "title": "Gentle Tide", "meta": {}}
        m = build_metadata(row, FOLDER, YT, {})
        self.assertEqual(m["title"], "Gentle Tide｜露娜與八茶 主題曲")

    def test_title_sanitized_and_truncated(self):
        m = build_metadata(story(meta={"title": "<b>" + "長" * 150}), FOLDER, YT, {})
        self.assertNotIn("<", m["title"])
        self.assertEqual(len(m["title"]), 100)

    def test_empty_title_falls_back_to_filename(self):
        m = build_metadata(story(meta={"title": "   "}), FOLDER, YT, {})
        self.assertEqual(m["title"], "EP04 留給狼群")

    def test_description_byte_limit(self):
        m = build_metadata(story(meta={"description": "字" * 3000}), FOLDER, YT, {})
        self.assertLessEqual(len(m["description"].encode("utf-8")), 5000)

    def test_publish_at_forces_private(self):
        m = build_metadata(story(meta={"privacy": "public", "publish_at": "2026-12-20T20:00:00+08:00"}), FOLDER, YT, {})
        self.assertEqual(m["privacy"], "private")
        self.assertEqual(m["publish_at"], "2026-12-20T12:00:00Z")

    def test_bad_values_rejected(self):
        with self.assertRaises(ValueError):
            build_metadata(story(meta={"privacy": "friends"}), FOLDER, YT, {})
        with self.assertRaises(ValueError):
            build_metadata(story(meta={"publish_at": "tomorrow"}), FOLDER, YT, {})


class ParseTagsTest(unittest.TestCase):
    def test_dedupe_and_limit(self):
        self.assertEqual(parse_tags("a, b，a ,, c"), ["a", "b", "c"])
        tags = parse_tags(",".join(f"tag{i:03d}" for i in range(200)))
        self.assertLessEqual(sum(len(t) + 1 for t in tags), 500)

    def test_angle_brackets_removed(self):
        self.assertEqual(parse_tags("<x>,y"), ["x", "y"])


if __name__ == "__main__":
    unittest.main()
