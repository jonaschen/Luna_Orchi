import unittest

from luna_studio.naming import parse_name, EpisodeKey


class ParseEpisodeKeyTest(unittest.TestCase):
    def assertKey(self, filename, part, ep):
        info = parse_name(filename)
        self.assertIsNotNone(info.key, filename)
        self.assertEqual((info.key.part, info.key.ep), (part, ep), filename)

    def test_plain_ep_with_space(self):
        self.assertKey("EP04 留給狼群的冰下出口.m4a", None, 4)

    def test_ep_with_underscore(self):
        self.assertKey("EP16_允許空手而歸的狼群.m4a", None, 16)

    def test_ep_with_space_inside(self):
        self.assertKey("EP 16 The_Ledger_of_Things.mp3", None, 16)

    def test_mixed_case_ep_and_dash(self):
        self.assertKey("Ep 8 — The Long Tide Vigil.jpeg", None, 8)

    def test_new_prefix(self):
        self.assertKey("New EP23 向陽山谷暴雨演習.m4a", None, 23)

    def test_part_number(self):
        self.assertKey("New Part2 EP05 八茶與小墨的新凹槽.m4a", 2, 5)

    def test_typo_par(self):
        self.assertKey("New Par2 EP02 虎鯨與小丑魚各自的勇氣.m4a", 2, 2)

    def test_roman_part(self):
        self.assertKey("Part_V_EP22_Supper_for_Five.md", 5, 22)

    def test_chinese_part(self):
        self.assertKey("第七部_EP01_火床留下的東西.md", 7, 1)

    def test_chinese_part_with_ten(self):
        self.assertKey("第十二部_EP03_x.md", 12, 3)

    def test_chinese_episode_marker(self):
        self.assertKey("第3集 小熊.m4a", None, 3)

    def test_first_ep_wins(self):
        self.assertKey("EP01_EP03.png", None, 1)

    def test_word_before_ep(self):
        self.assertKey("Luna EP21.png", None, 21)

    def test_no_episode(self):
        for name in ["Final_一爐火三條歸路.mp4", "Choir_of_Stone.mp3", "Tales 01 學會只咬魚頭的狼.mp4",
                     "Deep_1.png", "Partial 3.png"]:
            self.assertIsNone(parse_name(name).key, name)


class ParseTitleTest(unittest.TestCase):
    def test_title_after_ep(self):
        self.assertEqual(parse_name("EP04 留給狼群的冰下出口.m4a").title, "留給狼群的冰下出口")

    def test_title_underscores_become_spaces(self):
        self.assertEqual(parse_name("EP 16 The_Ledger_of_Things.mp3").title, "The Ledger of Things")

    def test_title_strips_dash(self):
        self.assertEqual(parse_name("Ep 8 — The Long Tide Vigil.jpeg").title, "The Long Tide Vigil")

    def test_title_without_episode_is_stem(self):
        self.assertEqual(parse_name("Choir_of_Stone.mp3").title, "Choir of Stone")

    def test_title_falls_back_to_text_before_ep(self):
        self.assertEqual(parse_name("Luna EP21.png").title, "Luna")

    def test_stem_and_ext(self):
        info = parse_name("EP04 留給狼群.M4A")
        self.assertEqual(info.stem, "EP04 留給狼群")
        self.assertEqual(info.ext, ".m4a")


class EpisodeKeyTest(unittest.TestCase):
    def test_label_and_id(self):
        self.assertEqual(EpisodeKey(None, 5).label, "EP05")
        self.assertEqual(EpisodeKey(2, 5).id, "P2-EP05")
        self.assertEqual(EpisodeKey(None, 5).id, "EP05")

    def test_from_id_roundtrip(self):
        for key in [EpisodeKey(None, 7), EpisodeKey(3, 12)]:
            self.assertEqual(EpisodeKey.from_id(key.id), key)

    def test_sorting(self):
        keys = [EpisodeKey(2, 1), EpisodeKey(None, 10), EpisodeKey(None, 2)]
        self.assertEqual(sorted(keys), [EpisodeKey(None, 2), EpisodeKey(None, 10), EpisodeKey(2, 1)])



class HalfEpisodeTest(unittest.TestCase):
    """S10-1: '.5' side episodes (EP02.5) have their own key."""

    def test_parse_half(self):
        info = parse_name("EP02.5_森林線_樹上的晚餐.md")
        self.assertEqual(info.key, EpisodeKey(None, 2, True))
        self.assertEqual(info.title, "森林線 樹上的晚餐")
        self.assertEqual(parse_name("Ep01.5_The_Clan.md").key, EpisodeKey(None, 1, True))
        self.assertEqual(parse_name("Part2 EP02.5 標題.m4a").key, EpisodeKey(2, 2, True))
        self.assertEqual(parse_name("EP02 標題.m4a").key, EpisodeKey(None, 2))

    def test_label_id_display_roundtrip(self):
        key = EpisodeKey(2, 2, True)
        self.assertEqual((key.label, key.id, key.display), ("EP02.5", "P2-EP02.5", "Part2 EP02.5"))
        self.assertEqual(EpisodeKey.from_id("P2-EP02.5"), key)
        self.assertEqual(EpisodeKey.from_id("EP02.5"), EpisodeKey(None, 2, True))

    def test_not_same_episode_as_main(self):
        self.assertFalse(EpisodeKey(None, 2).same_episode(EpisodeKey(2, 2, True)))
        self.assertTrue(EpisodeKey(None, 2, True).same_episode(EpisodeKey(2, 2, True)))

    def test_sort_between(self):
        keys = [EpisodeKey(None, 3), EpisodeKey(None, 2, True), EpisodeKey(None, 2)]
        self.assertEqual(sorted(keys), [EpisodeKey(None, 2), EpisodeKey(None, 2, True), EpisodeKey(None, 3)])


if __name__ == "__main__":
    unittest.main()
