"""Guarding projects is opt-in and must not silently modify target or main."""
import os
import contextlib
import io
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from hybrid_engine.cli import main as cli_main
from hybrid_engine.guardian import (GuardianError, install, main, save_checkpoint, onboard,
                                    finish, merge, status, upgrade, verify, GUARD_SCRIPT, CHECKPOINT_DIR, VERSION,
                                    _agent_section, _text_sha256)


def git(root, *args):
    r = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True)
    if r.returncode:
        raise AssertionError(f"git {args}: {r.stderr}")
    return r.stdout.strip()


class GuardianTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "demo"
        self.root.mkdir()
        git(self.root, "init", "-b", "main")
        git(self.root, "config", "user.email", "test@example.invalid")
        git(self.root, "config", "user.name", "Guardian Tests")
        (self.root / "app.py").write_text("print('old')\n")
        git(self.root, "add", ".")
        git(self.root, "commit", "-m", "baseline")
        self.base = git(self.root, "rev-parse", "HEAD")
        git(self.root, "checkout", "-b", "feature/demo")

    def install(self, **kwargs):
        return install(str(self.root), **kwargs)

    def setup_feature(self, mode="protected"):
        self.install(mode=mode, apply=True, owner="@maintainer" if mode == "strict" else None)
        onboard(str(self.root), agent="Codex", acknowledge=True, apply=True)
        (self.root / "app.py").write_text("print('new')\n")

    def test_preview_is_non_mutating(self):
        before = sorted(p.relative_to(self.root).as_posix() for p in self.root.rglob("*"))
        preview = self.install()
        after = sorted(p.relative_to(self.root).as_posix() for p in self.root.rglob("*"))
        self.assertEqual(preview["status"], "PREVIEW")
        self.assertEqual(before, after)
        self.assertIn(GUARD_SCRIPT, preview["new_files"])

    def test_install_keeps_preexisting_agents_instructions(self):
        (self.root / "AGENTS.md").write_text("# Existing\nNever alter billing.\n")
        self.install(apply=True)
        doc = (self.root / "AGENTS.md").read_text(encoding="utf-8")
        self.assertIn("Never alter billing.", doc)
        self.assertIn("HYBRID_GUARDIAN_START", doc)
        self.assertIn("Read `.hybrid-guardian/context/ARCHITECTURE.md`", doc)
        self.assertTrue((self.root / ".github/workflows/hybrid-guardian.yml").exists())
        self.assertTrue((self.root / ".hybrid-guardian/context/DECISIONS.md").exists())
        self.assertEqual(self.install(apply=True)["new_files"], [])

    def test_existing_guard_file_is_never_overwritten(self):
        p = self.root / ".github/workflows/hybrid-guardian.yml"
        p.parent.mkdir(parents=True)
        p.write_text("# custom\n")
        with self.assertRaisesRegex(GuardianError, "Refusing to overwrite"):
            self.install(apply=True)
        self.assertEqual(p.read_text(encoding="utf-8"), "# custom\n")
        self.assertFalse((self.root / GUARD_SCRIPT).exists())

    def test_symlink_attack_is_rejected(self):
        outside = Path(self.tmp.name) / "outside"
        outside.mkdir()
        (self.root / ".hybrid-guardian").symlink_to(outside, target_is_directory=True)
        with self.assertRaisesRegex(GuardianError, "symlink"):
            self.install(apply=True)
        self.assertEqual(list(outside.iterdir()), [])

    def test_strict_requires_owner(self):
        with self.assertRaisesRegex(GuardianError, "requires --owner"):
            self.install(mode="strict", apply=True)
        self.install(mode="strict", owner="@maintainer", apply=True)
        self.assertIn("@maintainer", (self.root / ".github/CODEOWNERS").read_text(encoding="utf-8"))

    def test_valid_checkpoint_and_ci_verification(self):
        self.setup_feature()
        check = save_checkpoint(str(self.root), self.base, "Updated application behavior", apply=True)
        self.assertEqual(check["status"], "SAVED_LOCALLY")
        self.assertTrue((self.root / check["path"]).is_file())
        data = json.loads((self.root / check["path"]).read_text(encoding="utf-8"))
        self.assertIn("app.py", data["changed_paths"])
        self.assertNotIn(check["path"], data["changed_paths"])
        git(self.root, "add", ".")
        git(self.root, "commit", "-m", "feat: update with checkpoint")
        result = verify(str(self.root), self.base, ci=True)
        self.assertEqual(result["status"], "PASSED")
        self.assertEqual(result["valid_checkpoints"], [check["path"]])
        self.assertEqual(status(str(self.root))["checkpoints"], 1)

    def test_fails_without_checkpoint(self):
        self.setup_feature()
        git(self.root, "add", ".")
        git(self.root, "commit", "-m", "feat: change without checkpoint")
        result = verify(str(self.root), self.base, ci=True)
        self.assertEqual(result["status"], "BLOCKED")
        self.assertEqual(result["valid_checkpoints"], [])

    def test_fails_after_changes_without_new_checkpoint(self):
        self.setup_feature()
        c = save_checkpoint(str(self.root), self.base, "Initial change", apply=True)
        git(self.root, "add", ".")
        git(self.root, "commit", "-m", "feat: checkpoint")
        self.assertEqual(verify(str(self.root), self.base, ci=True)["status"], "PASSED")
        (self.root / "app.py").write_text("print('edited since checkpoint')\n")
        git(self.root, "add", ".")
        git(self.root, "commit", "-m", "feat: uncheckpointed edit")
        self.assertEqual(verify(str(self.root), self.base, ci=True)["status"], "BLOCKED")
        updated = save_checkpoint(str(self.root), self.base, "Update after new edit", apply=True)
        git(self.root, "add", updated["path"])
        git(self.root, "commit", "-m", "chore: newest checkpoint")
        self.assertEqual(verify(str(self.root), self.base, ci=True)["status"], "PASSED")

    def test_fails_when_changed_file_added_after_checkpoint(self):
        self.setup_feature()
        c = save_checkpoint(str(self.root), self.base, "First change", apply=True)
        (self.root / "extra.py").write_text("x = 1\n")
        git(self.root, "add", ".")
        git(self.root, "commit", "-m", "feat: unrecorded extra")
        self.assertEqual(verify(str(self.root), self.base, ci=True)["status"], "BLOCKED")

    def test_new_deleted_files_recorded_without_contents(self):
        self.setup_feature()
        (self.root / "new.py").write_text("SUPERSECRET = 'do not emit'\n")
        (self.root / "app.py").unlink()
        checkpoint = save_checkpoint(str(self.root), self.base, "Added and deleted", apply=True)
        data = json.loads((self.root / checkpoint["path"]).read_text(encoding="utf-8"))
        self.assertEqual(data["content_sha256"]["app.py"], "DELETED")
        self.assertNotIn("do not emit", json.dumps(data))
        git(self.root, "add", ".")
        git(self.root, "commit", "-m", "feat: new and deleted")
        self.assertEqual(verify(str(self.root), self.base, ci=True)["status"], "PASSED")

    def test_guided_mode_reports_missing_checkpoint_but_does_not_block(self):
        self.setup_feature(mode="guided")
        git(self.root, "add", ".")
        git(self.root, "commit", "-m", "feat: guided")
        self.assertEqual(verify(str(self.root), self.base, ci=True)["status"], "PASSED")

    def test_strict_mode_fails_if_tests_marked_failed(self):
        self.setup_feature(mode="strict")
        saved = save_checkpoint(str(self.root), self.base, "Failure known", tests="FAILED", apply=True)
        git(self.root, "add", ".")
        git(self.root, "commit", "-m", "test: failure")
        result = verify(str(self.root), self.base, ci=True)
        self.assertEqual(result["status"], "BLOCKED")
        self.assertIn("FAILED tests", " ".join(result["issues"]))

    def test_reject_invalid_branch_owner_or_changed_budget(self):
        with self.assertRaises(GuardianError):
            self.install(default_branch="main; echo HACK", apply=True)
        with self.assertRaises(GuardianError):
            self.install(owner="not-an-owner", apply=True)
        self.setup_feature()
        with patch("hybrid_engine.guardian.MAX_CHANGED_FILES", 1):
            with self.assertRaisesRegex(GuardianError, "exceeds"):
                save_checkpoint(str(self.root), self.base, "Too large")

    def test_protected_mode_requires_agent_onboarding_before_checkpoint(self):
        self.install(apply=True)
        (self.root / "app.py").write_text("print('changed')\n")
        with self.assertRaisesRegex(GuardianError, "No new onboarding"):
            save_checkpoint(str(self.root), self.base, "Missing onboarding", apply=True)
        with self.assertRaisesRegex(GuardianError, "--acknowledge"):
            onboard(str(self.root), "Codex", acknowledge=False, apply=True)
        response = onboard(str(self.root), "Codex", acknowledge=True, apply=True)
        self.assertEqual(response["status"], "RECORDED_LOCALLY")
        self.assertTrue((self.root / response["path"]).exists())
        cp = save_checkpoint(str(self.root), self.base, "Now acknowledged", apply=True)
        self.assertTrue((self.root / cp["path"]).exists())
        git(self.root, "add", ".")
        git(self.root, "commit", "-m", "feat: protected record")
        self.assertEqual(verify(str(self.root), self.base, ci=True)["status"], "PASSED")

    def test_enforces_handoff_and_state_after_initial_install(self):
        self.install(apply=True)
        git(self.root, "add", ".")
        git(self.root, "commit", "-m", "chore: install guardian")
        installed_sha = git(self.root, "rev-parse", "HEAD")
        onboard(str(self.root), agent="New Developer", acknowledge=True, apply=True)
        (self.root / "app.py").write_text("print('changed')\n")
        cp = save_checkpoint(str(self.root), installed_sha, "App changed", apply=True)
        git(self.root, "add", ".")
        git(self.root, "commit", "-m", "feat: app without updated docs")
        result = verify(str(self.root), installed_sha, ci=True)
        self.assertEqual(result["status"], "BLOCKED")
        self.assertIn("HANDOFF.md", " ".join(result["issues"]))
        self.assertIn("CURRENT_STATE.md", " ".join(result["issues"]))

        (self.root / ".hybrid-guardian/context/HANDOFF.md").write_text(
            "# Handoff\nThe app changed in this branch.\n")
        (self.root / ".hybrid-guardian/context/CURRENT_STATE.md").write_text(
            "# State\nThe app now prints changed.\n")
        cp = save_checkpoint(str(self.root), installed_sha, "Updated state and handoff", apply=True)
        git(self.root, "add", ".")
        git(self.root, "commit", "-m", "docs: update handoff with checkpoint")
        self.assertEqual(verify(str(self.root), installed_sha, ci=True)["status"], "PASSED")

    def test_cli_can_run_saved_installed_script(self):
        self.install(apply=True)
        script = self.root / GUARD_SCRIPT
        result = subprocess.run(["python3", str(script), "status", "--target", str(self.root)],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["mode"], "protected")

    def test_public_cli_guardian_integration(self):
        self.install(apply=True)
        with contextlib.redirect_stdout(io.StringIO()) as stdout:
            code = cli_main(["guardian", "status", "--target", str(self.root)])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(stdout.getvalue())["mode"], "protected")
        with contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaises(SystemExit) as raised:
                cli_main(["guardian", "init", "--help"])
        self.assertEqual(raised.exception.code, 0)

    def test_cli_status_and_invalid_note(self):
        self.setup_feature()
        with contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(main(["status", "--target", str(self.root)]), 0)
        self.assertEqual(json.loads(output.getvalue())["status"], "INSTALLED")
        with self.assertRaisesRegex(GuardianError, "cannot be empty"):
            save_checkpoint(str(self.root), self.base, "   ")

    def ready_feature(self):
        """Guardian already on main; feature branch with docs, onboarding and a change."""
        self.install(apply=True)
        git(self.root, "add", "-A")
        git(self.root, "commit", "-m", "guardian")
        git(self.root, "branch", "-f", "main", "HEAD")
        onboard(str(self.root), agent="Codex", acknowledge=True, apply=True)
        (self.root / "app.py").write_text("print('new')\n")
        for name in ("HANDOFF.md", "CURRENT_STATE.md"):
            with (self.root / ".hybrid-guardian/context" / name).open("a") as out:
                out.write("updated\n")

    def checkpoints(self):
        return list((self.root / CHECKPOINT_DIR).glob("*.json"))

    def test_finish_preview_then_commit_then_up_to_date(self):
        self.ready_feature()
        before = git(self.root, "status", "--porcelain")
        self.assertEqual(finish(str(self.root), "main", "change")["status"], "PREVIEW")
        self.assertEqual(git(self.root, "status", "--porcelain"), before)
        done = finish(str(self.root), "main", "change", tests="PASSED", message="feat: x", apply=True)
        self.assertEqual(done["status"], "COMMITTED")
        self.assertEqual(git(self.root, "status", "--porcelain"), "")
        self.assertEqual(git(self.root, "log", "-1", "--format=%s"), "feat: x")
        self.assertEqual(verify(str(self.root), "main", ci=True)["status"], "PASSED")
        self.assertEqual(finish(str(self.root), "main", "again", apply=True)["status"], "UP_TO_DATE")

    def test_finish_refreshes_checkpoint_after_merging_main(self):
        self.ready_feature()
        finish(str(self.root), "main", "change", apply=True)
        git(self.root, "checkout", "main")
        (self.root / "app.py").write_text("print('old')\n# main\n")
        git(self.root, "commit", "-am", "main moved")
        git(self.root, "checkout", "feature/demo")
        subprocess.run(["git", "-C", str(self.root), "merge", "main"], capture_output=True)
        with self.assertRaisesRegex(GuardianError, "conflicts"):
            finish(str(self.root), "main", "merge", apply=True)
        (self.root / "app.py").write_text("print('new')\n# main\n")
        git(self.root, "add", "app.py")
        self.assertEqual(finish(str(self.root), "main", "merge", apply=True)["status"], "COMMITTED")

    def test_finish_blocked_gate_leaves_nothing_behind(self):
        self.ready_feature()
        git(self.root, "checkout", "--", ".hybrid-guardian/context/HANDOFF.md")
        before = (git(self.root, "status", "--porcelain"), git(self.root, "rev-parse", "HEAD"))
        self.assertEqual(finish(str(self.root), "main", "x", apply=True)["status"], "BLOCKED")
        self.assertEqual(self.checkpoints(), [])
        self.assertEqual((git(self.root, "status", "--porcelain"), git(self.root, "rev-parse", "HEAD")), before)

    def test_finish_refuses_untracked_secrets_and_default_branch(self):
        self.ready_feature()
        (self.root / "extra.mp3").write_text("x")
        with self.assertRaisesRegex(GuardianError, "extra.mp3"):
            finish(str(self.root), "main", "x", apply=True)
        (self.root / ".env.production").write_text("x")
        with self.assertRaisesRegex(GuardianError, "secret"):
            finish(str(self.root), "main", "x", include_untracked=True, apply=True)
        (self.root / ".env.production").rename(self.root / ".env.example")
        self.assertEqual(finish(str(self.root), "main", "x", include_untracked=True, apply=True)["status"],
                         "COMMITTED")
        git(self.root, "checkout", "main")
        with self.assertRaisesRegex(GuardianError, "feature branch"):
            finish(str(self.root), "main", "x", apply=True)

    def test_finish_detects_hook_that_rewrites_files(self):
        self.ready_feature()
        hook = self.root / ".git/hooks/pre-commit"
        hook.parent.mkdir(exist_ok=True)
        hook.write_text("#!/bin/sh\necho '# hook' >> app.py\ngit add app.py\n")
        hook.chmod(0o755)
        self.assertEqual(finish(str(self.root), "main", "x", apply=True)["status"], "BLOCKED")

    def make_legacy(self):
        """Turn the install into an older one whose managed files are pristine."""
        self.ready_feature()
        guard = self.root / ".hybrid-guardian"
        (guard / "guardian.py").write_text("# old release\n")
        agents = self.root / "AGENTS.md"
        agents.write_text("# Mine\n" + agents.read_text(encoding="utf-8").replace("mandatory project", "old project")
                          + "\nMy footer\n")
        manifest = json.loads((guard / "manifest.json").read_text(encoding="utf-8"))
        manifest["managed_sha256"][GUARD_SCRIPT] = _text_sha256("# old release\n")
        manifest["managed_sha256"]["AGENTS.md"] = _text_sha256(
            _agent_section(agents.read_text(encoding="utf-8"), "AGENTS.md"))
        (guard / "manifest.json").write_text(json.dumps(manifest))
        policy = json.loads((guard / "policy.json").read_text(encoding="utf-8"))
        policy.update(guardian_version="0.12.0", team_note="keep me")
        (guard / "policy.json").write_text(json.dumps(policy))
        git(self.root, "add", "-A")
        git(self.root, "commit", "-m", "older guardian")

    @unittest.skipIf(os.name == "nt", "the Guardian is not adapted to native Windows yet; use WSL for it")
    def test_upgrade_preserves_project_content(self):
        self.make_legacy()
        preview = upgrade(str(self.root))
        self.assertEqual(preview["status"], "PREVIEW")
        self.assertEqual(git(self.root, "status", "--porcelain"), "")
        self.assertEqual(upgrade(str(self.root), apply=True)["status"], "UPGRADED")
        changed = set(git(self.root, "diff", "--name-only").splitlines())
        self.assertEqual(changed, {GUARD_SCRIPT, "AGENTS.md", ".hybrid-guardian/manifest.json",
                                   ".hybrid-guardian/policy.json"})
        text = (self.root / "AGENTS.md").read_text(encoding="utf-8")
        self.assertTrue(text.startswith("# Mine\n") and text.endswith("\nMy footer\n"))
        self.assertIn("mandatory project", text)
        policy = json.loads((self.root / ".hybrid-guardian/policy.json").read_text(encoding="utf-8"))
        self.assertEqual((policy["team_note"], policy["mode"], policy["guardian_version"]),
                         ("keep me", "protected", VERSION))
        self.assertEqual(upgrade(str(self.root))["status"], "UP_TO_DATE")

    @unittest.skipIf(os.name == "nt", "the Guardian is not adapted to native Windows yet; use WSL for it")
    def test_upgrade_blocks_customized_files_without_consent(self):
        self.make_legacy()
        (self.root / GUARD_SCRIPT).write_text("# our own fork\n")
        git(self.root, "commit", "-am", "custom")
        blocked = upgrade(str(self.root), apply=True)
        self.assertEqual((blocked["status"], blocked["customized_files"]), ("BLOCKED", [GUARD_SCRIPT]))
        self.assertEqual(git(self.root, "status", "--porcelain"), "")
        self.assertEqual(upgrade(str(self.root), replace_customized=True, apply=True)["status"], "UPGRADED")

    @unittest.skipIf(os.name == "nt", "the Guardian is not adapted to native Windows yet; use WSL for it")
    def test_upgrade_refuses_default_branch_dirty_files_and_downgrade(self):
        self.make_legacy()
        with (self.root / "AGENTS.md").open("a") as out:
            out.write("pending edit\n")
        with self.assertRaisesRegex(GuardianError, "Commit or discard"):
            upgrade(str(self.root), apply=True)
        git(self.root, "checkout", "--", "AGENTS.md")
        git(self.root, "branch", "-f", "main", "HEAD")
        git(self.root, "checkout", "main")
        with self.assertRaisesRegex(GuardianError, "feature branch"):
            upgrade(str(self.root), apply=True)
        policy = self.root / ".hybrid-guardian/policy.json"
        policy.write_text(policy.read_text(encoding="utf-8").replace("0.12.0", "99.0.0"))
        with self.assertRaisesRegex(GuardianError, "newer"):
            upgrade(str(self.root))

    def test_upgrade_does_not_add_removed_agent_section(self):
        self.make_legacy()
        (self.root / "CLAUDE.md").write_text("# only ours\n")
        git(self.root, "commit", "-am", "no section")
        self.assertEqual(upgrade(str(self.root), apply=True)["skipped_files"], ["CLAUDE.md"])
        self.assertEqual((self.root / "CLAUDE.md").read_text(encoding="utf-8"), "# only ours\n")

    def fake_github(self, **changes):
        sha = "a" * 40
        gate = {"name": "guardian-gate", "status": "completed", "conclusion": "success",
                "app": {"slug": "github-actions"}}
        gate.update(changes.pop("gate", {}))
        pr = {"state": "open", "draft": False, "mergeable": True,
              "base": {"ref": "main"}, "head": {"sha": sha}, **changes}
        calls = []

        def api(path, *args):
            calls.append((path, args))
            if path.endswith("/merge"):
                return {"merged": True, "sha": "b" * 40}
            if "/check-runs" in path:
                return {"total_count": 1, "check_runs": [gate]}
            if path.endswith("/status"):
                return {"total_count": 0, "state": "pending"}
            return pr
        return calls, patch("hybrid_engine.guardian._gh_api", side_effect=api)

    def test_merge_needs_green_gate_and_apply_and_pins_sha(self):
        self.install(apply=True)
        calls, api = self.fake_github()
        with api:
            self.assertEqual(merge(str(self.root), 7, "o/r")["status"], "READY")
            self.assertFalse(any(path.endswith("/merge") for path, _ in calls))
            self.assertEqual(merge(str(self.root), 7, "o/r", apply=True)["status"], "MERGED")
        self.assertIn("sha=" + "a" * 40, calls[-1][1])

    def test_merge_blocks_every_unsafe_state(self):
        self.install(apply=True)
        for bad in ({"gate": {"status": "in_progress", "conclusion": None}},
                    {"gate": {"conclusion": "failure"}}, {"gate": {"conclusion": "skipped"}},
                    {"gate": {"name": "other"}}, {"gate": {"app": {"slug": "impostor"}}},
                    {"draft": True}, {"mergeable": None}, {"state": "closed"},
                    {"base": {"ref": "dev"}}):
            with self.subTest(bad=bad):
                calls, api = self.fake_github(**bad)
                with api:
                    self.assertEqual(merge(str(self.root), 7, "o/r", apply=True)["status"], "BLOCKED")
                self.assertFalse(any(path.endswith("/merge") for path, _ in calls))

    def test_git_failure_while_listing_changes_is_a_clean_error(self):
        self.setup_feature()
        real = subprocess.run

        def broken(cmd, **kwargs):
            if "diff" in cmd:
                if kwargs.get("check"):
                    raise subprocess.CalledProcessError(128, cmd)
                return subprocess.CompletedProcess(cmd, 128, b"", b"")
            return real(cmd, **kwargs)
        from hybrid_engine.guardian import _all_changed_paths
        with patch("hybrid_engine.guardian.subprocess.run", side_effect=broken):
            with self.assertRaisesRegex(GuardianError, "changed paths"):
                _all_changed_paths(self.root, "main", ci=False)


if __name__ == "__main__":
    unittest.main()
