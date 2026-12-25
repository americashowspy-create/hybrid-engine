"""Guardian 0.14: one-step finish, real test evidence, history and restore."""
import os
import contextlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from hybrid_engine.guardian import (CHECKPOINT_DIR, GuardianError, finish, history, history_text,
                                    install, main, onboard, restore, status, upgrade, verify)


def git(root, *args):
    r = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True)
    if r.returncode:
        raise AssertionError(f"git {args}: {r.stderr}")
    return r.stdout.strip()


class GuardianV014Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "demo"
        (self.root / "tests").mkdir(parents=True)
        git(self.root, "init", "-b", "main")
        git(self.root, "config", "user.email", "test@example.invalid")
        git(self.root, "config", "user.name", "Guardian Tests")
        (self.root / "app.py").write_text("VALUE = 1\n")
        (self.root / "pyproject.toml").write_text("[project]\nname = 'demo'\nversion = '0'\n")
        (self.root / "tests/test_app.py").write_text(
            "import unittest, app\n\nclass T(unittest.TestCase):\n"
            "    def test_value(self):\n        self.assertEqual(app.VALUE % 2, 1)\n")
        (self.root / ".gitignore").write_text("__pycache__/\n")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-m", "baseline")
        install(str(self.root), apply=True)
        git(self.root, "add", "-A")
        git(self.root, "commit", "-m", "guardian")
        git(self.root, "checkout", "-b", "feature/demo")
        self.target = str(self.root)

    def context(self, name):
        return (self.root / ".hybrid-guardian/context" / name).read_text(encoding="utf-8")

    def change(self, value=3):
        (self.root / "app.py").write_text(f"VALUE = {value}\n")

    def test_install_prefills_context_and_keeps_project_edits(self):
        architecture = self.context("ARCHITECTURE.md")
        self.assertIn("Detected at install (NOT_VERIFIED)", architecture)
        self.assertIn("Stack signals: Python", architecture)
        self.assertIn("Test files: 1", architecture)
        self.assertIn("Commit: `", self.context("CURRENT_STATE.md"))
        edited = self.root / ".hybrid-guardian/context/ARCHITECTURE.md"
        edited.write_text("# Ours\n")
        again = install(self.target, apply=True)
        self.assertEqual((again["new_files"], edited.read_text(encoding="utf-8")), ([], "# Ours\n"))

    def test_finish_reports_every_missing_step_at_once(self):
        self.change()
        blocked = finish(self.target, "main", "change")
        self.assertEqual(blocked["status"], "BLOCKED")
        self.assertEqual(len(blocked["issues"]), 3)
        self.assertIn("onboard --target .", blocked["next"][0])
        self.assertIn("--update-docs", blocked["next"][1])
        self.assertEqual(git(self.root, "status", "--porcelain"), "M app.py")

    @unittest.skipIf(os.name == "nt", "the Guardian is not adapted to native Windows yet; use WSL for it")
    def test_finish_update_docs_and_real_tests(self):
        onboard(self.target, agent="Claude", acknowledge=True, apply=True)
        self.change()
        preview = finish(self.target, "main", "Valor ímpar novo", update_docs=True, run_tests=True)
        self.assertEqual((preview["status"], preview["tests"]), ("PREVIEW", "WILL_RUN"))
        self.assertNotIn("Valor ímpar novo", self.context("HANDOFF.md"))
        done = finish(self.target, "main", "Valor ímpar novo", update_docs=True, run_tests=True, apply=True)
        self.assertEqual((done["status"], done["tests"], done["tests_source"]),
                         ("COMMITTED", "PASSED", "executed_by_guardian"))
        self.assertEqual(done["tests_evidence"]["exit_code"], 0)
        for name in ("HANDOFF.md", "CURRENT_STATE.md"):
            self.assertIn("## Work log", self.context(name))
            self.assertIn("— Claude\n\nValor ímpar novo", self.context(name))
        saved = json.loads((self.root / done["checkpoint"]).read_text(encoding="utf-8"))
        self.assertEqual(saved["tests_evidence"]["command"][1:], ["-m", "unittest", "discover", "-s", "tests"])
        self.assertEqual(verify(self.target, "main", ci=True)["status"], "PASSED")
        self.assertEqual(git(self.root, "status", "--porcelain"), "")

    def test_failing_tests_block_and_leave_nothing_behind(self):
        onboard(self.target, agent="Claude", acknowledge=True, apply=True)
        self.change(value=4)
        before = (git(self.root, "status", "--porcelain"), git(self.root, "rev-parse", "HEAD"),
                  self.context("HANDOFF.md"))
        blocked = finish(self.target, "main", "quebra", update_docs=True, run_tests=True, apply=True)
        self.assertEqual((blocked["status"], blocked["tests"], blocked["committed"]),
                         ("BLOCKED", "FAILED", False))
        self.assertIn("AssertionError", blocked["output_tail"])
        self.assertEqual(list((self.root / CHECKPOINT_DIR).glob("*.json")), [])
        self.assertEqual((git(self.root, "status", "--porcelain"), git(self.root, "rev-parse", "HEAD"),
                          self.context("HANDOFF.md")), before)

    @unittest.skipIf(os.name == "nt", "the Guardian is not adapted to native Windows yet; use WSL for it")
    def test_explicit_test_command_and_files_created_by_tests(self):
        onboard(self.target, agent="Claude", acknowledge=True, apply=True)
        self.change()
        with self.assertRaisesRegex(GuardianError, "Unbalanced"):
            finish(self.target, "main", "x", update_docs=True, test_command='python "oops', apply=True)
        with self.assertRaisesRegex(GuardianError, "not found"):
            finish(self.target, "main", "x", update_docs=True, test_command="no-such-binary-xyz", apply=True)
        maker = f'{sys.executable} -c "open(\'leftover.log\', \'w\').write(\'x\')"'
        blocked = finish(self.target, "main", "x", update_docs=True, test_command=maker, apply=True)
        self.assertEqual(blocked["status"], "BLOCKED")
        self.assertIn("leftover.log", blocked["issues"][0])
        self.assertNotIn("## Work log", self.context("HANDOFF.md"))
        self.assertEqual(list((self.root / CHECKPOINT_DIR).glob("*.json")), [])

    def test_push_reports_failure_without_losing_the_commit(self):
        onboard(self.target, agent="Claude", acknowledge=True, apply=True)
        self.change()
        done = finish(self.target, "main", "sem remoto", update_docs=True, push=True, apply=True)
        self.assertEqual((done["status"], done["pushed"]), ("COMMITTED", False))
        self.assertIn("git push -u origin feature/demo", done["next"])
        remote = Path(self.tmp.name) / "remote.git"
        subprocess.run(["git", "init", "--bare", "-q", str(remote)], check=True)
        git(self.root, "remote", "add", "origin", str(remote))
        again = finish(self.target, "main", "sem remoto", push=True, apply=True)
        self.assertEqual((again["status"], again["pushed"]), ("UP_TO_DATE", True))
        self.assertEqual(git(remote, "rev-parse", "feature/demo"), git(self.root, "rev-parse", "HEAD"))

    def test_history_and_restore_never_discard_work(self):
        onboard(self.target, agent="Claude", acknowledge=True, apply=True)
        self.change(3)
        first = finish(self.target, "main", "primeira versão", update_docs=True, run_tests=True, apply=True)
        self.change(5)
        second = finish(self.target, "main", "segunda versão", update_docs=True, tests="NOT_RUN", apply=True)
        log = history(self.target)
        self.assertEqual([e["note"] for e in log["checkpoints"]], ["segunda versão", "primeira versão"])
        self.assertEqual([e["commit"] for e in log["checkpoints"]], [second["head"], first["head"]])
        self.assertEqual([e["tests_source"] for e in log["checkpoints"]], ["declared", "executed_by_guardian"])
        text = history_text(log)
        self.assertIn("PASSED*", text)
        self.assertIn("Claude: primeira versão", text)
        first_id = log["checkpoints"][1]["id"]
        preview = restore(self.target, first_id)
        self.assertEqual((preview["status"], git(self.root, "branch", "--show-current")),
                         ("PREVIEW", "feature/demo"))
        (self.root / "app.py").write_text("VALUE = 7\n")
        with self.assertRaisesRegex(GuardianError, "Commit or stash"):
            restore(self.target, first_id, apply=True)
        git(self.root, "checkout", "--", "app.py")
        done = restore(self.target, first_id, apply=True)
        self.assertEqual(done["status"], "RESTORED")
        self.assertEqual(git(self.root, "branch", "--show-current"), f"restore/{first_id}")
        self.assertEqual((self.root / "app.py").read_text(encoding="utf-8"), "VALUE = 3\n")
        self.assertEqual(git(self.root, "rev-parse", "feature/demo"), second["head"])
        with self.assertRaisesRegex(GuardianError, "already exists"):
            restore(self.target, first_id, apply=True)
        for bad in ("../x", "20260101T000000Z-00000000"):
            with self.assertRaises(GuardianError):
                restore(self.target, bad, apply=True)

    def test_status_warns_about_tracked_secret_like_files(self):
        self.assertEqual(status(self.target)["warnings"], [])
        (self.root / ".env").write_text("X=1\n")
        git(self.root, "add", "-f", ".env")
        report = status(self.target)
        self.assertEqual(report["tracked_secret_like_files"], [".env"])
        self.assertEqual(len(report["warnings"]), 1)

    def test_cli_history_text_restore_preview_and_upgrade_noop(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(main(["history", "--target", self.target, "--format", "text"]), 0)
        self.assertTrue(out.getvalue().startswith("0 of 0 checkpoints"))
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(main(["restore", "--target", self.target, "--checkpoint", "nope"]), 2)
        self.assertIn("Invalid checkpoint ID", err.getvalue())
        self.assertEqual(upgrade(self.target)["status"], "UP_TO_DATE")


if __name__ == "__main__":
    unittest.main()
