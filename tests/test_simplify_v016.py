"""v0.16: one entry command, compact low-priority view, lockfiles and Guardian wording."""
import contextlib
import io
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from hybrid_engine.cli import main
from hybrid_engine.guardian import install
from hybrid_engine.project_audit import project_audit
from hybrid_engine.summary import project_audit_markdown


class SimplifyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "project"
        (self.root / "src/lib").mkdir(parents=True)
        (self.root / "package.json").write_text(json.dumps(
            {"name": "demo", "dependencies": {"react": "^19", "left-pad": "^1"}}, indent=2))
        (self.root / "package-lock.json").write_text("{}\n")
        (self.root / "src/main.tsx").write_text('import { a } from "./lib/a";\nel.innerHTML = a;\n')
        for name in ("a", "b", "c", "d", "e"):
            (self.root / f"src/lib/{name}.ts").write_text(f"export const {name} = 1;\n")
        (self.root / "src/main.test.tsx").write_text("test('x', () => {});\n")

    def run_cli(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = main(list(args))
        return code, out.getvalue()

    def test_check_is_one_readable_answer(self):
        code, text = self.run_cli("check", "--target", str(self.root))
        self.assertEqual(code, 0)
        for expected in ("# Auditoria do projeto — resumo", "## Nota de saúde", "## Corrigir depois",
                         "HTML inserido direto na página", "## Mapa do projeto (resumo)", "- Tecnologias: React"):
            self.assertIn(expected, text)
        self.assertIn("item(ns) de prioridade baixa: ", text)
        self.assertIn("Biblioteca instalada e não usada (1)", text)
        self.assertIn("repita o comando com `--full`", text)
        self.assertNotIn("`package.json:", text)
        self.assertLess(text.index("## Nota de saúde"), text.index("## Mapa do projeto"))

    def test_full_lists_low_priority_and_english_works(self):
        _, full = self.run_cli("check", "--target", str(self.root), "--full")
        self.assertIn("**Biblioteca instalada e não usada** (1 ocorrência)", full)
        self.assertIn("`package.json:", full)
        _, english = self.run_cli("check", "--target", str(self.root), "--lang", "en")
        self.assertIn("## Project map (brief)", english)
        self.assertIn("low-priority item(s)", english)

    def test_check_history_outside_target_only(self):
        history = Path(self.tmp.name) / "h.json"
        self.run_cli("check", "--target", str(self.root), "--history", str(history))
        _, second = self.run_cli("check", "--target", str(self.root), "--history", str(history))
        self.assertIn("Desde a auditoria anterior", second)
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            self.run_cli("check", "--target", str(self.root), "--history", str(self.root / "h.json"))

    def test_project_audit_markdown_is_compact_on_screen_and_complete_in_file(self):
        summary = Path(self.tmp.name) / "resumo.md"
        report = Path(self.tmp.name) / "r.json"
        _, screen = self.run_cli("project-audit", "--target", str(self.root), "--format", "markdown")
        self.assertIn("repita o comando com `--full`", screen)
        self.run_cli("project-audit", "--target", str(self.root), "--output", str(report), "--summary", str(summary))
        self.assertIn("`package.json:", summary.read_text(encoding="utf-8"))
        self.assertEqual(project_audit_markdown(project_audit(self.root)), summary.read_text(encoding="utf-8"))

    def test_oversized_lockfile_does_not_make_the_audit_incomplete(self):
        (self.root / "package-lock.json").write_text('{"x": "' + "a" * 400_000 + '"}\n')
        report = project_audit(self.root)
        self.assertEqual(report["coverage_summary"]["effective_status"], "BOUNDED_COMPLETE")
        self.assertEqual(report["coverage_summary"]["unreadable_or_oversized_files"], 0)
        self.assertFalse(report["health"]["provisional"])
        (self.root / "src/huge.ts").write_text("x" * 400_000)
        self.assertEqual(project_audit(self.root)["coverage_summary"]["effective_status"], "INCOMPLETE")

    def test_help_points_to_check_and_guardian_discourages_registration_prs(self):
        out = io.StringIO()
        with self.assertRaises(SystemExit), contextlib.redirect_stdout(out):
            main(["--help"])
        self.assertIn("hybrid check --target PATH", out.getvalue())
        self.assertIn("START HERE", out.getvalue())
        subprocess.run(["git", "init", "-q", "-b", "main", str(self.root)], check=True)
        install(str(self.root), apply=True)
        self.assertIn("Do not open\n   a follow-up PR only to record that a PR was merged",
                      (self.root / "AGENTS.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
