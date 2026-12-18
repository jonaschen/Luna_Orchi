"""S11-4: a new season folder from the story DB (pure planning)."""
import unittest

from luna_studio.seasons import MEDIA_ROOT, plan_season, season_choices, season_title


def _ep(rel, ep):
    return {"rel": rel, "name": rel.rsplit("/", 1)[-1], "part": None, "ep": ep, "half": False,
            "label": f"EP{ep:02d}", "title": ""}


INDEX = {"root": "/db", "lines": [
    {"dir": "00_世界觀正典與跨線設定", "episodes": [], "parts": []},
    {"dir": "02_狼群線_Wolf_Line", "parts": [], "episodes": [
        _ep("02_狼群線_Wolf_Line/Part_2_第二部_入侵篇/Ep01_a.md", 1),
        _ep("02_狼群線_Wolf_Line/Part_2_第二部_入侵篇/Ep12_b.md", 12),
        _ep("02_狼群線_Wolf_Line/Part_1_第一部_蒼林海岸/Ep03_c.md", 3)]},
    {"dir": "03_海洋線_Ocean_Line", "parts": [], "episodes": [
        _ep("03_海洋線_Ocean_Line/Part_2_第二部_新版/EP01_x.md", 1)]},
]}


class SeasonTitleTest(unittest.TestCase):
    def test_names(self):
        self.assertEqual(season_title("02_狼群線_Wolf_Line", "Part_2_第二部_入侵篇"), "狼群線・第二部 入侵篇")
        self.assertEqual(season_title("01_森林線_Forest_Line", "Part_1_第一部"), "森林線・第一部")
        self.assertEqual(season_title("05_Sky_Line", "Part_3_Clouds"), "Sky Line・Clouds")
        self.assertEqual(season_title("04_跨線合流與後續部別", "00_第二部雙視角寫作工作區_Part2_Dual_Perspective"),
                         "跨線合流與後續部別・第二部雙視角寫作工作區")


class SeasonChoicesTest(unittest.TestCase):
    def test_one_choice_per_episode_folder(self):
        choices = season_choices(INDEX)
        self.assertEqual([c["dir"] for c in choices], [
            "02_狼群線_Wolf_Line/Part_1_第一部_蒼林海岸",
            "02_狼群線_Wolf_Line/Part_2_第二部_入侵篇",
            "03_海洋線_Ocean_Line/Part_2_第二部_新版"])
        wolf2 = choices[1]
        self.assertEqual((wolf2["title"], wolf2["episodes"], wolf2["latest"]), ("狼群線・第二部 入侵篇", 2, "EP12"))


class PlanSeasonTest(unittest.TestCase):
    def test_plan(self):
        plan = plan_season(INDEX, "故事資料庫_Story_Projects", "02_狼群線_Wolf_Line/Part_2_第二部_入侵篇")
        self.assertEqual(plan, {
            "media_dir": f"{MEDIA_ROOT}/狼群線・第二部 入侵篇",
            "scripts_dir": "故事資料庫_Story_Projects/02_狼群線_Wolf_Line/Part_2_第二部_入侵篇",
            "series_name": "狼群線・第二部 入侵篇"})

    def test_media_never_inside_story_db(self):
        plan = plan_season(INDEX, "故事資料庫_Story_Projects", "03_海洋線_Ocean_Line/Part_2_第二部_新版")
        self.assertFalse(plan["media_dir"].startswith("故事資料庫_Story_Projects"))

    def test_unknown_season_rejected(self):
        for bad in ("../etc", "02_狼群線_Wolf_Line/Part_9", ""):
            with self.assertRaises(ValueError):
                plan_season(INDEX, "故事資料庫_Story_Projects", bad)


if __name__ == "__main__":
    unittest.main()
