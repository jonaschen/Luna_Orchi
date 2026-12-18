"""S10-2: git guard — only tool code may enter the public repo; no big files, media or OAuth secrets."""
import contextlib
import io
import os
import subprocess
import tempfile
import unittest

from luna_studio import gitguard as gg

FAKE_GOOGLE_SECRET = "GOCSPX-" + "a1B2" * 7
FAKE_ACCESS_TOKEN = "ya29." + "x9" * 20
# Built at runtime so this test file itself never contains a secret-looking literal (the guard scans it too).
FAKE_REFRESH_JSON = '{"refresh' + '_token": "1//0gAbCdEfGhIjKlMnOp"}'
FAKE_CLIENT_JSON = '{"client' + '_secret": "abcdefghijklmnop"}'
FAKE_PEM = "-----BEGIN " + "PRIVATE KEY-----\nMIIE"


class PathRulesTest(unittest.TestCase):
    def test_allowed_tool_paths(self):
        for path in ("luna_studio/cli.py", "tests/test_cli.py", "docs/BACKLOG.md", "README.md", "run.sh",
                     "requirements.txt", "requirements-dev.txt", "podcast_ui.py", "m4a_to_video.py", "CLAUDE.md",
                     ".gitignore", ".claude/skills/story-bible/SKILL.md", ".github/workflows/ci.yml",
                     "luna_studio/web/app.js"):
            self.assertEqual(gg.check_path(path, 1000), [], path)

    def test_outside_whitelist_blocked(self):
        for path in ("故事資料庫_Story_Projects/PROJECT_MEMORY.md", "backup/x.md", "temp/plan.md",
                     ".claude/settings.local.json", ".luna_studio.json", "notes.md", "ChatGPT_舊資料/a.md"):
            self.assertTrue(gg.check_path(path, 10), path)

    def test_media_and_archives_blocked_even_in_allowed_folders(self):
        for path in ("docs/cover.png", "tests/a.m4a", "luna_studio/web/x.mp4", "docs/pack.zip", "docs/a.docx"):
            self.assertTrue(any("媒體" in v or "封存" in v for v in gg.check_path(path, 10)), path)

    def test_size_limit(self):
        self.assertTrue(any("KB" in v for v in gg.check_path("docs/big.md", 600 * 1024)))
        self.assertEqual(gg.check_path("docs/ok.md", 400 * 1024), [])

    def test_secret_files_blocked(self):
        for path in ("docs/client_secret_123.json", "luna_studio/token.json", "tests/youtube_token.json"):
            self.assertTrue(gg.check_path(path, 10), path)


class ContentRulesTest(unittest.TestCase):
    def test_secrets_found(self):
        self.assertTrue(gg.check_content(f'cfg = "{FAKE_GOOGLE_SECRET}"'))
        self.assertTrue(gg.check_content(f"Authorization: Bearer {FAKE_ACCESS_TOKEN}"))
        self.assertTrue(gg.check_content(FAKE_REFRESH_JSON))
        self.assertTrue(gg.check_content(FAKE_CLIENT_JSON))
        self.assertTrue(gg.check_content(FAKE_PEM))

    def test_harmless_mentions_pass(self):
        self.assertEqual(gg.check_content('SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]'), [])
        self.assertEqual(gg.check_content('data = {"client_secret": "s"}  # test fixture'), [])
        self.assertEqual(gg.check_content("攔截 client_secret、refresh_token、ya29.、GOCSPX- 等字串"), [])

    def test_guard_source_and_this_test_do_not_flag_themselves(self):
        for path in (gg.__file__, __file__):
            with open(path, encoding="utf-8") as f:
                self.assertEqual(gg.check_content(f.read()), [], path)


class GitIntegrationTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = self.tmp.name
        self.git("init", "-q")
        self.git("config", "user.email", "t@example.com")
        self.git("config", "user.name", "t")

    def tearDown(self):
        self.tmp.cleanup()

    def git(self, *args):
        return subprocess.run(["git", "-C", self.repo, *args], check=True, capture_output=True, text=True).stdout

    def write(self, rel, text="x\n"):
        path = os.path.join(self.repo, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)

    def test_staged_check(self):
        self.write("luna_studio/a.py", "print(1)\n")
        self.git("add", "luna_studio/a.py")
        self.assertEqual(gg.scan_staged(self.repo), [])
        self.write("故事資料庫_Story_Projects/EP01.md")
        self.write("luna_studio/b.py", f'K = "{FAKE_GOOGLE_SECRET}"\n')
        self.git("add", "-f", "故事資料庫_Story_Projects/EP01.md", "luna_studio/b.py")
        problems = gg.scan_staged(self.repo)
        self.assertEqual({p[0] for p in problems}, {"故事資料庫_Story_Projects/EP01.md", "luna_studio/b.py"})

    def test_deleted_files_are_fine(self):
        self.write("luna_studio/a.py")
        self.git("add", "luna_studio/a.py")
        self.git("commit", "-qm", "a")
        self.git("rm", "-q", "luna_studio/a.py")
        self.assertEqual(gg.scan_staged(self.repo), [])

    def test_tree_check_for_pre_push(self):
        self.write("docs/x.md")
        self.write("temp/plan.md")
        self.git("add", "docs/x.md")
        self.git("add", "-f", "temp/plan.md")
        self.git("commit", "-qm", "a")
        self.assertEqual([p[0] for p in gg.scan_tree(self.repo)], ["temp/plan.md"])

    def test_install_hooks_keeps_foreign_hooks(self):
        hooks = os.path.join(self.repo, ".git", "hooks")
        with open(os.path.join(hooks, "pre-push"), "w") as f:
            f.write("#!/bin/sh\necho mine\n")
        result = gg.install_hooks(self.repo)
        self.assertIn("pre-commit", result["installed"])
        self.assertIn("pre-push", result["skipped"])
        with open(os.path.join(hooks, "pre-commit")) as f:
            self.assertIn("luna_studio guard --staged", f.read())
        self.assertTrue(os.access(os.path.join(hooks, "pre-commit"), os.X_OK))
        again = gg.install_hooks(self.repo)  # our own hook is updated, not skipped
        self.assertIn("pre-commit", again["installed"])

    def test_cli_exit_codes(self):
        from luna_studio import cli
        self.write("docs/x.md")
        self.git("add", "docs/x.md")
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(["guard", "--root", self.repo, "--staged"]), 0)
        self.write("backup/y.md")
        self.git("add", "-f", "backup/y.md")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(["guard", "--root", self.repo, "--staged"]), 1)
        self.assertIn("backup/y.md", out.getvalue())


if __name__ == "__main__":
    unittest.main()
