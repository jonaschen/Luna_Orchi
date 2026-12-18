"""S11-1: Markdown episode script → clean narration text (synthetic samples of the real layouts)."""
import unittest

from luna_studio.narration_text import clean_script_for_narration as clean, synopsis

FOREST_LIKE = """# 《系列甲》第二部・線A EP09
## 雪中的名字
### A Name in the Snow

> **【篇章定位】** 直接承接 EP08。
>
> **【本集時節】** 初冬・第十日。

---

## 開篇導覽｜人物與地理

### 人物介紹

| 角色 | 身分 |
|---|---|
| **小熊** | 主角 |

### 本集開始時的狀態核對
- 人數 68

## 9.1　線沒有打開

雪下了一整夜，**小熊**站在*停止石*前。

> 「先別動。」她低聲說。

她看見[一道光](https://example.com)。![圖](x.png)

<!-- 作者備註：這裡之後要改 -->

## 9.2　擔架要比希望先做好

牠們把繩子綁好。

---

*（EP09 完——接續 EP10。）*

## Continuity Notes
- 不可提前揭露名字。
"""

WOLF_LIKE = """# Ep 04 — *Two Ways to Keep Warm*
### Part Two《The Rift War》Wolf Line・Episode 4 (v1.0)

> **Story Line**: Forest — eastern meadow
> **Chapter Core**: A storm traps two scouts.

---

## Before the Story — People, Time, and Places

This episode begins after Ep 03.

### The Wolves We Follow
- Kaia

### 前情提要
三天前，狼群越過了門。

## Episode Conditions and Canon Notes
- No deaths.

## Chapter Text

### Section One: Before the Column Moves

The snow kept falling.

## Cross-Line Reference & Next Episode Preview
Next: the forest.

## Council Review Snapshot — Closing
- ok
"""


class CleanScriptTest(unittest.TestCase):
    def test_forest_layout(self):
        out = clean(FOREST_LIKE)
        self.assertTrue(out.startswith("《系列甲》第二部・線A EP09　雪中的名字\n"), out[:80])
        for kept in ("線沒有打開", "雪下了一整夜，小熊站在停止石前。", "「先別動。」她低聲說。", "她看見一道光。",
                     "擔架要比希望先做好", "（EP09 完——接續 EP10。）"):
            self.assertIn(kept, out)
        for dropped in ("篇章定位", "本集時節", "人物介紹", "| 角色", "狀態核對", "人數 68", "作者備註",
                        "Continuity", "不可提前揭露", "A Name in the Snow", "---", "**", "#", "https://", "9.1"):
            self.assertNotIn(dropped, out)

    def test_wolf_layout_keeps_recap_by_default(self):
        out = clean(WOLF_LIKE)
        self.assertTrue(out.startswith("Ep 04 — Two Ways to Keep Warm\n"), out[:60])
        for kept in ("三天前，狼群越過了門。", "Section One: Before the Column Moves", "The snow kept falling."):
            self.assertIn(kept, out)
        for dropped in ("Story Line", "Chapter Core", "Part Two《The Rift War》", "This episode begins",
                        "Kaia", "No deaths", "Chapter Text", "Next: the forest", "Council", "(v1.0)"):
            self.assertNotIn(dropped, out)

    def test_story_after_leading_note_and_rule(self):
        text = ("# Ep 10 Too Many Fish\n\n> **Status:** Final v0.3\n\n## 修訂版定位\n\n- **時間**：數日後。\n\n---\n\n"
                "The tide went out.\n\n---\n\nMore story.\n\n## 與後續正典的接口\n\n- note\n\n---\n\n- still note\n")
        out = clean(text)
        self.assertIn("The tide went out.", out)
        self.assertIn("More story.", out)
        for dropped in ("時間", "Status", "still note", "note\n"):
            self.assertNotIn(dropped, out)

    def test_narrative_heading_with_place_word_kept(self):
        out = clean("# EP01 x\n\n## 1.1　開始\n\n甲。\n\n## 1.2　替失聯者留著的位置\n\n乙。\n")
        self.assertIn("替失聯者留著的位置", out)
        self.assertIn("乙。", out)

    def test_appendix_dropped(self):
        out = clean("# EP02 x\n\n## 2.1 — Start\n\nStory.\n\n## APPENDIX C: Worldbuilding Consistency Check\n\nChecks.\n")
        self.assertIn("Story.", out)
        self.assertNotIn("Checks.", out)

    def test_chinese_ledger_and_proofreading_notes_dropped(self):
        out = clean("# EP01 x\n\n## 正文\n\n### 1. Start\n\nStory.\n\n---\n\n## 本集連續性帳\n\n- 帳\n\n---\n\n"
                    "## 作者校稿紀錄（本輪）\n\n1. **生態檢查：**真實生物學。\n")
        self.assertIn("Story.", out)
        for dropped in ("連續性", "帳", "校稿", "生態檢查"):
            self.assertNotIn(dropped, out)

    def test_options(self):
        with_guide = clean(WOLF_LIKE, skip_guide=False)
        self.assertIn("This episode begins after Ep 03.", with_guide)
        self.assertIn("Kaia", with_guide)
        self.assertNotIn("No deaths", with_guide)  # author notes are always removed
        self.assertNotIn("三天前", clean(WOLF_LIKE, keep_recap=False))

    def test_paragraphs_separated_by_one_blank_line(self):
        out = clean(FOREST_LIKE)
        self.assertNotIn("\n\n\n", out)
        self.assertTrue(out.endswith("\n"))

    def test_plain_text_passthrough(self):
        self.assertEqual(clean("第一段。\n\n第二段。"), "第一段。\n\n第二段。\n")

    def test_empty(self):
        self.assertEqual(clean(""), "")


class SynopsisTest(unittest.TestCase):
    def test_first_story_paragraphs_without_title(self):
        s = synopsis(WOLF_LIKE)
        self.assertTrue(s.startswith("三天前，狼群越過了門。"), s)
        self.assertNotIn("Ep 04", s)

    def test_cut_at_sentence_boundary(self):
        text = "# EP01 t\n\n" + "甲乙丙丁戊。" * 60
        s = synopsis(text, limit=50)
        self.assertLessEqual(len(s), 50)
        self.assertTrue(s.endswith("。"), s)

    def test_headings_not_in_synopsis(self):
        self.assertEqual(synopsis("# EP01 t\n\n## 1.1 開始\n\n故事。\n"), "故事。")

    def test_empty(self):
        self.assertEqual(synopsis(""), "")


if __name__ == "__main__":
    unittest.main()
