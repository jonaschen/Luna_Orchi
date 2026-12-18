"""S10-3: run.sh workstation commands — sync (rclone bisync), backup (guard + tests + push), venv refresh."""
import contextlib
import io
import os
import subprocess
import tempfile
import unittest

from luna_studio import workstation as ws


class RequirementsStampTest(unittest.TestCase):
    def test_changed_until_stamped(self):
        with tempfile.TemporaryDirectory() as d:
            req, stamp = os.path.join(d, "requirements.txt"), os.path.join(d, ".stamp")
            with open(req, "w") as f:
                f.write("a>=1\n")
            self.assertTrue(ws.requirements_changed(req, stamp))
            ws.stamp_requirements(req, stamp)
            self.assertFalse(ws.requirements_changed(req, stamp))
            with open(req, "a") as f:
                f.write("b>=2\n")
            self.assertTrue(ws.requirements_changed(req, stamp))


class BisyncCommandTest(unittest.TestCase):
    def test_argv(self):
        argv = ws.bisync_argv("/r/故事資料庫_Story_Projects", "gdrive:故事資料庫_Story_Projects")
        self.assertEqual(argv[:4], ["rclone", "bisync", "/r/故事資料庫_Story_Projects", "gdrive:故事資料庫_Story_Projects"])
        for flag in ("--drive-skip-gdocs", "--exclude", "*.docx", "*.bak", "*.tmp"):
            self.assertIn(flag, argv)
        self.assertNotIn("--dry-run", argv)
        self.assertIn("--dry-run", ws.bisync_argv("/l", "r:", dry_run=True))


class FakeRunner:
    def __init__(self, codes=None):
        self.calls, self.codes = [], codes or {}

    def __call__(self, argv, **kw):
        self.calls.append(argv)
        code = next((c for k, c in self.codes.items() if k in " ".join(argv)), 0)
        return subprocess.CompletedProcess(argv, code, "", "")


class SyncTest(unittest.TestCase):
    def test_runs_bisync_then_reports(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "db"))
            run = FakeRunner()
            result = ws.sync(os.path.join(d, "db"), "gdrive:db", runner=run, which=lambda n: "/bin/" + n)
            self.assertTrue(result["ok"])
            self.assertEqual(run.calls[0][:2], ["rclone", "bisync"])

    def test_missing_rclone_or_folder(self):
        with self.assertRaises(ValueError):
            ws.sync("/nope", "gdrive:db", runner=FakeRunner(), which=lambda n: None)
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(ValueError):
                ws.sync(d, "gdrive:db", runner=FakeRunner(), which=lambda n: "/bin/x" if n != "rclone" else None)

    def test_failure_reported(self):
        with tempfile.TemporaryDirectory() as d:
            result = ws.sync(d, "gdrive:db", runner=FakeRunner({"bisync": 2}), which=lambda n: "/bin/" + n)
            self.assertFalse(result["ok"])


class BackupTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = self.tmp.name
        self.remote = os.path.join(d, "remote.git")
        self.repo = os.path.join(d, "repo")
        subprocess.run(["git", "init", "-q", "--bare", self.remote], check=True)
        subprocess.run(["git", "init", "-q", "-b", "main", self.repo], check=True)
        for k, v in (("user.email", "t@example.com"), ("user.name", "t")):
            self.git("config", k, v)
        self.git("remote", "add", "origin", self.remote)
        self.commit("docs/a.md", "a\n")
        self.git("push", "-q", "origin", "main")

    def tearDown(self):
        self.tmp.cleanup()

    def git(self, *args):
        return subprocess.run(["git", "-C", self.repo, *args], check=True, capture_output=True, text=True).stdout

    def commit(self, rel, text, force=False):
        path = os.path.join(self.repo, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(text)
        self.git("add", *(["-f"] if force else []), rel)
        self.git("commit", "-qm", rel)

    def test_pushes_when_guard_and_tests_pass(self):
        self.commit("docs/b.md", "b\n")
        result = ws.backup(self.repo, test_argv=["true"])
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["pushed"], 1)
        remote_head = subprocess.run(["git", "--git-dir", self.remote, "rev-parse", "main"],
                                     capture_output=True, text=True).stdout.strip()
        self.assertEqual(remote_head, self.git("rev-parse", "HEAD").strip())

    def test_blocks_on_guard(self):
        self.commit("故事資料庫_Story_Projects/EP01.md", "x\n", force=True)
        result = ws.backup(self.repo, test_argv=["true"])
        self.assertFalse(result["ok"])
        self.assertEqual(result["stage"], "guard")

    def test_blocks_on_failing_tests(self):
        self.commit("docs/b.md", "b\n")
        result = ws.backup(self.repo, test_argv=["false"])
        self.assertEqual((result["ok"], result["stage"]), (False, "tests"))

    def test_nothing_to_push_and_dirty_tree_reported(self):
        with open(os.path.join(self.repo, "docs", "a.md"), "w") as f:
            f.write("changed\n")
        result = ws.backup(self.repo, test_argv=["true"])
        self.assertTrue(result["ok"])
        self.assertEqual(result["pushed"], 0)
        self.assertEqual(result["uncommitted"], ["docs/a.md"])

    def test_cli(self):
        from luna_studio import cli
        self.commit("docs/b.md", "b\n")
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = cli.main(["backup", "--root", self.repo, "--test-cmd", "true"])
        self.assertEqual(code, 0, out.getvalue())
        self.assertIn("已推送 1 個 commit", out.getvalue())



class RunShTest(unittest.TestCase):
    def test_syntax_and_dispatch_list_matches_cli(self):
        from luna_studio import cli
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        path = os.path.join(here, "run.sh")
        self.assertEqual(subprocess.run(["bash", "-n", path]).returncode, 0)
        with open(path, encoding="utf-8") as f:
            text = f.read()
        for command in cli.COMMANDS:
            if command != "serve":
                self.assertIn(command, text, f"run.sh does not dispatch '{command}'")


if __name__ == "__main__":
    unittest.main()
