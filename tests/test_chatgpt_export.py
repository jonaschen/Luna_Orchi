"""S9-4: ChatGPT data export (conversations.json) → one Markdown file per conversation, grouped by story line.

Synthetic data only (public repo).
"""
import json
import os
import tempfile
import unittest
import zipfile

from luna_studio import chatgpt_export as cx


def node(nid, parent, children, role=None, parts=None, ctype="text", t=None, hidden=False, attachments=None):
    msg = None
    if role:
        meta = {}
        if hidden:
            meta["is_visually_hidden_from_conversation"] = True
        if attachments:
            meta["attachments"] = attachments
        msg = {"id": nid, "author": {"role": role}, "create_time": t,
               "content": {"content_type": ctype, "parts": parts or []}, "metadata": meta}
    return nid, {"id": nid, "message": msg, "parent": parent, "children": children}


def conversation(title="世界觀討論", current="a2", ctime=1755777000.0):
    mapping = dict([
        node("root", None, ["sys"]),
        node("sys", "root", ["u1"], role="system", parts=[""], hidden=True),
        node("u1", "sys", ["a1", "a1b"], role="user", parts=["請擴充小熊與松鼠的世界觀"], t=ctime,
             attachments=[{"id": "file-ABC", "name": "設定.md"}]),
        node("a1", "u1", [], role="assistant", parts=["舊的分支回答"]),
        node("a1b", "u1", ["tool"], role="assistant", parts=["{\"search\": 1}"], ctype="code"),
        node("tool", "a1b", ["a2"], role="tool", parts=["工具輸出"]),
        node("a2", "tool", [], role="assistant", parts=["## 角色\n\n| 角色 | 個性 |\n|---|---|\n| 小熊 | 溫和 |"]),
    ])
    return {"title": title, "create_time": ctime, "update_time": ctime + 60, "mapping": mapping,
            "current_node": current, "conversation_id": "c-1"}


class LinearizeTest(unittest.TestCase):
    def test_follows_current_branch_and_keeps_visible_user_assistant_text(self):
        turns = cx.linear_turns(conversation())
        self.assertEqual([t.role for t in turns], ["user", "assistant"])
        self.assertEqual(turns[0].text, "請擴充小熊與松鼠的世界觀")
        self.assertIn("| 小熊 | 溫和 |", turns[1].text)
        self.assertEqual(turns[0].attachments, ["設定.md"])

    def test_multimodal_parts_keep_text_and_mark_images(self):
        conv = conversation()
        conv["mapping"]["u1"]["message"]["content"] = {
            "content_type": "multimodal_text",
            "parts": [{"content_type": "image_asset_pointer", "asset_pointer": "file-service://file-IMG"}, "看這張圖"]}
        turns = cx.linear_turns(conv)
        self.assertEqual(turns[0].text, "〔圖片〕\n\n看這張圖")

    def test_missing_current_node_falls_back_to_latest_leaf(self):
        conv = conversation(current=None)
        self.assertEqual(cx.linear_turns(conv)[-1].text.splitlines()[0], "## 角色")


class ClassifyTest(unittest.TestCase):
    RULES = {"森林線": ["小熊", "松鼠"], "海洋線": ["虎鯨"], "其他故事": ["世界觀", "故事"]}

    def test_line_with_most_hits_wins_and_generic_last(self):
        line, hits = cx.classify_text("小熊和松鼠的世界觀，還有一隻虎鯨", self.RULES)
        self.assertEqual(line, "森林線")
        self.assertEqual(hits, ["小熊", "松鼠", "虎鯨", "世界觀"])

    def test_generic_only(self):
        self.assertEqual(cx.classify_text("寫一個睡前故事", self.RULES)[0], "其他故事")

    def test_no_match(self):
        self.assertEqual(cx.classify_text("幫我寫 Python", self.RULES), (None, []))

    def test_case_insensitive_latin(self):
        self.assertEqual(cx.classify_text("Orca song", {"海洋線": ["orca"]})[0], "海洋線")


class RenderTest(unittest.TestCase):
    def test_markdown_and_filename(self):
        conv = conversation(title="擴充/世界觀: 第一版")
        md = cx.render_markdown(conv, cx.linear_turns(conv), "森林線", ["小熊"])
        self.assertTrue(md.startswith("# 擴充/世界觀: 第一版\n"))
        self.assertIn("- 建立：2025-08-21", md)
        self.assertIn("### 🧑 我", md)
        self.assertIn("### 🤖 ChatGPT", md)
        self.assertIn("📎 附件：設定.md", md)
        self.assertEqual(cx.safe_filename(conv), "2025-08-21_擴充_世界觀_ 第一版.md")


class ExportTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.zip = os.path.join(self.tmp.name, "export.zip")
        self.out = os.path.join(self.tmp.name, "out")
        convs = [conversation(), conversation(title="Python 問題", ctime=1755000000.0)]
        convs[1]["conversation_id"] = "c-2"
        convs[1]["mapping"]["u1"]["message"]["content"]["parts"] = ["幫我除錯"]
        convs[1]["mapping"]["u1"]["message"]["metadata"] = {}
        convs[1]["mapping"]["a2"]["message"]["content"]["parts"] = ["好的"]
        with zipfile.ZipFile(self.zip, "w") as z:
            z.writestr("conversations.json", json.dumps(convs, ensure_ascii=False))
            z.writestr("file-ABC-設定.md", "附件內容")
        self.rules = {"森林線": ["小熊"], "其他故事": ["世界觀"]}

    def tearDown(self):
        self.tmp.cleanup()

    def test_export_writes_matching_conversations_index_and_attachments(self):
        report = cx.export(self.zip, self.out, self.rules)
        self.assertEqual((report["total"], report["exported"], report["skipped"]), (2, 1, 1))
        path = os.path.join(self.out, "森林線", "2025-08-21_世界觀討論.md")
        self.assertTrue(os.path.isfile(path))
        with open(os.path.join(self.out, "森林線", "附件", "2025-08-21_世界觀討論", "設定.md"), encoding="utf-8") as f:
            self.assertEqual(f.read(), "附件內容")
        with open(os.path.join(self.out, "00_索引.md"), encoding="utf-8") as f:
            index = f.read()
        self.assertIn("世界觀討論", index)
        self.assertNotIn("Python 問題", index)

    def test_rerun_is_idempotent_and_never_overwrites_edited_files(self):
        cx.export(self.zip, self.out, self.rules)
        path = os.path.join(self.out, "森林線", "2025-08-21_世界觀討論.md")
        with open(path, "a", encoding="utf-8") as f:
            f.write("\n我的筆記\n")
        report = cx.export(self.zip, self.out, self.rules)
        self.assertEqual(report["unchanged"], 0)
        self.assertEqual(report["kept_edited"], 1)
        with open(path, encoding="utf-8") as f:
            self.assertIn("我的筆記", f.read())

    def test_include_all(self):
        report = cx.export(self.zip, self.out, self.rules, include_unmatched=True)
        self.assertEqual(report["exported"], 2)
        self.assertTrue(os.path.isdir(os.path.join(self.out, "未分類")))

    def test_rejects_zip_path_traversal_in_attachments(self):
        with zipfile.ZipFile(self.zip, "a") as z:
            z.writestr("../file-ABC-evil.md", "x")
        cx.export(self.zip, self.out, self.rules)
        self.assertFalse(os.path.exists(os.path.join(self.tmp.name, "file-ABC-evil.md")))


if __name__ == "__main__":
    unittest.main()


class ChatgptCliTest(ExportTest):
    def run_cli(self, *args):
        import contextlib
        import io
        from luna_studio import cli
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = cli.main(["chatgpt-import", "--root", self.tmp.name, "--zip", self.zip, *args])
        return code, out.getvalue()

    def test_default_out_and_rules_file(self):
        out = os.path.join(self.tmp.name, cx.DEFAULT_DIRNAME)
        os.makedirs(out)
        with open(os.path.join(out, cx.RULES_FILE), "w", encoding="utf-8") as f:
            json.dump(self.rules, f, ensure_ascii=False)
        code, text = self.run_cli()
        self.assertEqual(code, 0)
        self.assertIn("整理 1", text)
        self.assertTrue(os.path.isfile(os.path.join(out, cx.INDEX)))

    def test_missing_rules_is_input_error(self):
        code, _ = self.run_cli("--out", self.out)
        self.assertEqual(code, 2)
