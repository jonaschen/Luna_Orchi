"""S11-3: suggest which episode a NotebookLM / Gemini download belongs to (pure)."""
import unittest

from luna_studio.matching import ACTIVE_WINDOW, similarity, suggest_episode
from luna_studio.naming import EpisodeKey

SCRIPTS = [
    {"rel": "第七部_EP01_火床留下的東西.md", "key": EpisodeKey(7, 1), "title": "火床留下的東西"},
    {"rel": "Ep11_The_Question_Asked_Correctly.md", "key": EpisodeKey(7, 11), "title": "The Question Asked Correctly"},
    {"rel": "Ep12_The_Map_of_Honest_Gaps.md", "key": EpisodeKey(7, 12), "title": "誠實的缺口地圖"},
    {"rel": "Ep13_Where_the_Two_Rivers_Meet.md", "key": EpisodeKey(7, 13), "title": "兩河交會之處"},
]
NOW = 100_000.0


class SimilarityTest(unittest.TestCase):
    def test_english_slug_contained(self):
        self.assertGreaterEqual(similarity("The_Question_Asked_Correctly", "Ep11_The_Question_Asked_Correctly 問"), 0.99)

    def test_chinese_bigrams(self):
        self.assertGreaterEqual(similarity("火床留下的東西", "第七部_EP01_火床留下的東西"), 0.99)
        self.assertLess(similarity("劃界與平安歸來", "第七部_EP01_火床留下的東西"), 0.2)

    def test_stopwords_and_tiny_queries_do_not_match(self):
        self.assertEqual(similarity("The_Story", "The_Story_of_Something"), 0.0)
        self.assertEqual(similarity("", "anything"), 0.0)


class SuggestTest(unittest.TestCase):
    def test_filename_episode_maps_to_season_script(self):
        s = suggest_episode("EP01_火床.m4a", SCRIPTS)
        self.assertEqual((s["key"], s["label"], s["title"], s["source"]), ("P7-EP01", "Part7 EP01", "火床留下的東西", "filename"))
        self.assertEqual(s["confidence"], 1.0)

    def test_filename_episode_without_script(self):
        s = suggest_episode("EP30_新故事.m4a", SCRIPTS)
        self.assertEqual((s["label"], s["title"], s["source"]), ("EP30", "新故事", "filename"))

    def test_title_match_english_and_chinese(self):
        s = suggest_episode("The_Question_Asked_Correctly (1).png", SCRIPTS)
        self.assertEqual((s["key"], s["source"]), ("P7-EP11", "title"))
        self.assertEqual(s["title"], "The Question Asked Correctly")
        s = suggest_episode("火床留下的東西.m4a", SCRIPTS)
        self.assertEqual((s["key"], s["source"]), ("P7-EP01", "title"))
        self.assertEqual(suggest_episode("Where_the_Two_Rivers_Meet.mp3", SCRIPTS)["key"], "P7-EP13")

    def test_partial_slug_still_matches(self):
        s = suggest_episode("Map_of_Honest_Gaps_Storyboard.png", SCRIPTS)
        self.assertEqual(s["key"], "P7-EP12")
        self.assertLess(s["confidence"], 1.0)

    def test_falls_back_to_recent_active_episode(self):
        active = {"rel": "第七部_EP01_火床留下的東西.md", "at": NOW - 600}
        s = suggest_episode("劃界與平安歸來.m4a", SCRIPTS, active=active, now=NOW)
        self.assertEqual((s["key"], s["source"]), ("P7-EP01", "active"))
        self.assertEqual(s["title"], "火床留下的東西")
        self.assertLess(s["confidence"], 0.5)

    def test_stale_or_unknown_active_is_ignored(self):
        stale = {"rel": "第七部_EP01_火床留下的東西.md", "at": NOW - ACTIVE_WINDOW - 1}
        self.assertEqual(suggest_episode("劃界與平安歸來.m4a", SCRIPTS, active=stale, now=NOW)["source"], "none")
        gone = {"rel": "deleted.md", "at": NOW}
        self.assertEqual(suggest_episode("劃界與平安歸來.m4a", SCRIPTS, active=gone, now=NOW)["source"], "none")

    def test_no_match(self):
        s = suggest_episode("劃界與平安歸來.m4a", SCRIPTS)
        self.assertEqual((s["key"], s["label"], s["source"], s["confidence"]), (None, "", "none", 0.0))
        self.assertEqual(s["title"], "劃界與平安歸來")

    def test_no_scripts(self):
        self.assertEqual(suggest_episode("Something.png", [])["source"], "none")


if __name__ == "__main__":
    unittest.main()
