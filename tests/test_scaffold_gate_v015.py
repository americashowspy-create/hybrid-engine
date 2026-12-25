"""v0.15: the new-project command and the Guardian credential gate."""
import os
import base64
import contextlib
import io
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from hybrid_engine.cli import main
from hybrid_engine.guardian import (GuardianError, finish, install, onboard, save_checkpoint, status,
                                    upgrade, verify)
from hybrid_engine.project_audit import project_audit
from hybrid_engine.scaffold import new_project

FILL = "aB3dE6gH9jK2mN5pQ8sT1vW4yZ7cF0hL3nR6uX9a"


def git(root, *args):
    r = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True)
    if r.returncode:
        raise AssertionError(f"git {args}: {r.stderr}")
    return r.stdout.strip()


class NewProjectTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "novo projeto"

    def test_preview_writes_nothing(self):
        result = new_project(self.root, "Loja Nova")
        self.assertEqual(result["status"], "PREVIEW")
        self.assertIn(".github/workflows/ci.yml", result["files_to_create"])
        self.assertFalse(self.root.exists())

    def test_apply_creates_base_guardian_and_a_clean_first_audit(self):
        result = new_project(self.root, "Loja Nova", apply=True)
        self.assertEqual((result["status"], result["guardian"]), ("CREATED", "INSTALLED"))
        self.assertEqual(git(self.root, "branch", "--show-current"), "main")
        ignore = (self.root / ".gitignore").read_text(encoding="utf-8")
        self.assertIn(".env\n", ignore)
        self.assertIn("!.env.example", ignore)
        self.assertIn("node_modules/", ignore)
        self.assertIn("# Requisitos — Loja Nova", (self.root / "docs/REQUISITOS.md").read_text(encoding="utf-8"))
        self.assertIn(".hybrid-guardian/context/", (self.root / "README.md").read_text(encoding="utf-8"))
        self.assertTrue((self.root / ".hybrid-guardian/guardian.py").is_file())
        state = status(str(self.root))
        self.assertEqual((state["status"], state["head"], state["warnings"]), ("INSTALLED", None, []))
        (self.root / ".env").write_text("TOKEN=" + FILL + "\n")
        report = project_audit(self.root)
        self.assertEqual(report["assessment"]["findings"], [])
        self.assertIsNone(report["health"]["overall"])  # No application code yet: nothing to score.
        self.assertEqual(report["health"]["unscored_reason"], "NO_CODE_FOUND")
        git(self.root, "config", "user.email", "t@example.invalid")
        git(self.root, "config", "user.name", "T")
        git(self.root, "add", "-A")
        self.assertNotIn(".env\n", git(self.root, "ls-files") + "\n")

    def test_existing_files_are_kept_and_reruns_are_idempotent(self):
        self.root.mkdir()
        (self.root / "README.md").write_text("# Meu\n")
        (self.root / ".gitignore").write_text("x\n")
        first = new_project(self.root, "Meu", stack="python", mode="none", lang="en", apply=True)
        self.assertEqual(sorted(first["existing_files_kept"]), [".gitignore", "README.md"])
        self.assertEqual(((self.root / "README.md").read_text(encoding="utf-8"), (self.root / ".gitignore").read_text(encoding="utf-8")),
                         ("# Meu\n", "x\n"))
        self.assertEqual(first["guardian"], "NOT_REQUESTED")
        self.assertFalse((self.root / ".hybrid-guardian").exists())
        self.assertIn("unittest discover", (self.root / ".github/workflows/ci.yml").read_text(encoding="utf-8"))
        self.assertIn("# Requirements — Meu", (self.root / "docs/REQUISITOS.md").read_text(encoding="utf-8"))
        second = new_project(self.root, "Meu", stack="python", mode="none", lang="en", apply=True)
        self.assertEqual(second["files_to_create"], [])
        generic = new_project(Path(self.tmp.name) / "g", "G", stack="generic", mode="none")
        self.assertNotIn(".github/workflows/ci.yml", generic["files_to_create"])

    def test_invalid_input_and_cli(self):
        for bad in ("", "a" * 81, "nome\ncom quebra <script>"):
            with self.assertRaises(ValueError):
                new_project(self.root, bad)
        target = Path(self.tmp.name) / "file.txt"
        target.write_text("x")
        with self.assertRaises(ValueError):
            new_project(target, "X", apply=True)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = main(["new", "--target", str(self.root), "--name", "Via CLI", "--guardian", "guided"])
        self.assertEqual((code, json.loads(out.getvalue())["status"]), (0, "PREVIEW"))
        with self.assertRaises(SystemExit) as error, contextlib.redirect_stderr(io.StringIO()):
            main(["new", "--target", str(target), "--name", "X", "--apply"])
        self.assertEqual(error.exception.code, 2)


@unittest.skipIf(os.name == "nt", "the Guardian is not adapted to native Windows yet; use WSL for it")
class CredentialGateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "demo"
        (self.root / "src").mkdir(parents=True)
        git(self.root, "init", "-b", "main")
        git(self.root, "config", "user.email", "test@example.invalid")
        git(self.root, "config", "user.name", "Guardian Tests")
        (self.root / "src/app.ts").write_text("export const a = 1;\n")
        (self.root / "src/legacy.ts").write_text('export const old = "sk_' + 'live_' + FILL[:30] + '";\n')
        git(self.root, "add", "-A")
        git(self.root, "commit", "-m", "baseline")
        install(str(self.root), apply=True)
        git(self.root, "add", "-A")
        git(self.root, "commit", "-m", "guardian")
        git(self.root, "checkout", "-b", "feature/x")
        self.target = str(self.root)
        onboard(self.target, agent="Claude", acknowledge=True, apply=True)

    def ready(self, text: str, name: str = "src/app.ts") -> None:
        (self.root / name).write_text(text)
        for doc in ("HANDOFF.md", "CURRENT_STATE.md"):
            path = self.root / ".hybrid-guardian/context" / doc
            path.write_text(path.read_text(encoding="utf-8") + "\n- change\n")

    def test_clean_change_and_pre_existing_credential_pass(self):
        self.ready("export const a = 2;\n")
        (self.root / "src/legacy.ts").write_text((self.root / "src/legacy.ts").read_text(encoding="utf-8") + "export const b = 1;\n")
        save_checkpoint(self.target, "main", "ok", apply=True)
        self.assertEqual(verify(self.target, "main")["status"], "PASSED")

    def test_introduced_credential_blocks_without_revealing_it(self):
        secret = "gh" + "p_" + FILL
        self.ready(f'export const a = 2;\nexport const token = "{secret}";\n')
        save_checkpoint(self.target, "main", "x", apply=True)
        result = verify(self.target, "main")
        self.assertEqual(result["status"], "BLOCKED")
        self.assertEqual(len(result["issues"]), 1)
        self.assertIn("src/app.ts:2 (GITHUB_TOKEN)", result["issues"][0])
        self.assertNotIn(secret, json.dumps(result))
        git(self.root, "add", "-A")
        git(self.root, "commit", "-m", "x")
        self.assertEqual(verify(self.target, "main", ci=True)["status"], "BLOCKED")

    def test_service_role_jwt_blocks_and_anon_jwt_passes(self):
        def jwt(role):
            part = lambda v: base64.urlsafe_b64encode(json.dumps(v).encode()).decode().rstrip("=")  # noqa: E731
            return ".".join((part({"alg": "HS256", "typ": "JWT"}), part({"iss": "supabase", "role": role}), FILL))
        self.ready(f'export const anon = "{jwt("anon")}";\n')
        save_checkpoint(self.target, "main", "anon", apply=True)
        self.assertEqual(verify(self.target, "main")["status"], "PASSED")
        self.ready(f'export const svc = "{jwt("service_role")}";\n')
        save_checkpoint(self.target, "main", "svc", apply=True)
        issues = verify(self.target, "main")["issues"]
        self.assertTrue(any("SUPABASE_SERVICE_ROLE_JWT" in issue for issue in issues))

    def test_finish_reports_the_gate_before_writing_anything(self):
        self.ready('export const k = "sk_' + 'live_' + FILL[:30] + '";\n')
        before = git(self.root, "status", "--porcelain")
        result = finish(self.target, "main", "x", apply=True)
        self.assertEqual((result["status"], result["committed"]), ("BLOCKED", False))
        self.assertTrue(any("STRIPE_SECRET_KEY" in issue for issue in result["issues"]))
        self.assertEqual(git(self.root, "status", "--porcelain"), before)
        self.assertEqual(list((self.root / ".hybrid-guardian/checkpoints").glob("*.json")), [])

    def test_added_secret_file_is_blocked_in_ci(self):
        self.ready("export const a = 3;\n")
        (self.root / "config").mkdir()
        (self.root / "config/server.pem").write_text("not a real key\n")
        (self.root / ".env.example").write_text("TOKEN=\n")
        save_checkpoint(self.target, "main", "x", apply=True)
        git(self.root, "add", "-A")
        git(self.root, "commit", "-m", "x")
        result = verify(self.target, "main", ci=True)
        self.assertEqual([i.split(":")[0] for i in result["issues"]], ["secret-like file added by this change"])
        self.assertIn("config/server.pem", result["issues"][0])

    def test_justified_exception_and_policy_opt_out(self):
        fixture = 'export const fake = "AK' + 'IA' + "ABCDEFGHIJKLMNOP" + '";\n'
        self.ready("export const a = 4;\n")
        (self.root / "tests").mkdir()
        (self.root / "tests/keys.test.ts").write_text(fixture)
        (self.root / ".hybrid-ignore.json").write_text(json.dumps({"schema_version": 1, "ignore": [
            {"rule": "AWS_ACCESS_KEY", "path": "tests/**", "reason": "Synthetic value for scanner tests."},
            {"rule": "*", "path": "**", "reason": "A blanket entry must not be honored."}]}))
        save_checkpoint(self.target, "main", "x", apply=True)
        self.assertEqual(verify(self.target, "main")["status"], "PASSED")
        (self.root / "src/real.ts").write_text(fixture)
        save_checkpoint(self.target, "main", "y", apply=True)
        self.assertEqual(verify(self.target, "main")["status"], "BLOCKED")
        policy_path = self.root / ".hybrid-guardian/policy.json"
        policy = json.loads(policy_path.read_text(encoding="utf-8"))
        policy["secret_gate"] = False
        policy_path.write_text(json.dumps(policy, indent=2) + "\n")
        save_checkpoint(self.target, "main", "z", apply=True)
        self.assertEqual(verify(self.target, "main")["status"], "PASSED")

    def test_guardian_folder_and_long_lines_are_not_scanned(self):
        self.ready("export const a = 5;\n" + "x" * 5000 + "sk_" + "live_" + FILL[:30] + "\n")
        save_checkpoint(self.target, "main", "x", apply=True)
        self.assertEqual(verify(self.target, "main")["status"], "PASSED")
        self.assertEqual(upgrade(self.target)["status"], "UP_TO_DATE")
        with self.assertRaises(GuardianError):
            verify(self.target, "no-such-ref")


if __name__ == "__main__":
    unittest.main()
