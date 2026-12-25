"""Readable project-audit summary: grouping, language, privacy and CLI wiring."""
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from hybrid_engine.cli import main
from hybrid_engine.project_audit import project_audit
from hybrid_engine.summary import project_audit_markdown

SECRET = "sb_" + "secret_" + "aB3dE6gH9jK2mN5pQ8sT"


class SummaryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "project"
        (self.root / "src").mkdir(parents=True)
        (self.root / "supabase/migrations").mkdir(parents=True)
        (self.root / "src/a.ts").write_text(f'const k = "{SECRET}";\n')
        (self.root / "src/b.ts").write_text(f'const k = "{SECRET}";\nel.innerHTML = x;\n')
        (self.root / "supabase/migrations/1.sql").write_text("create table t (id int);\n")
        (self.root / "src/a.test.ts").write_text("test('x', () => {});\n")

    def run_cli(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = main(["project-audit", "--target", str(self.root), *args])
        return code, out.getvalue()

    def test_portuguese_summary_groups_by_rule_and_priority(self):
        text = project_audit_markdown(project_audit(self.root))
        self.assertIn("## Corrigir primeiro", text)
        self.assertIn("### 1. Chave secreta do Supabase no código — crítico", text)
        self.assertIn("(2 ocorrências): `src/a.ts:1`, `src/b.ts:1`", text)
        self.assertIn("Tabela do Supabase sem RLS — alto", text)
        self.assertLess(text.index("Corrigir primeiro"), text.index("Corrigir depois"))
        self.assertIn("HTML inserido direto na página — médio", text)
        self.assertIn("não executados", text)
        self.assertNotIn(SECRET, text)

    def test_english_summary_and_clean_project(self):
        clean = Path(self.tmp.name) / "clean"
        clean.mkdir()
        (clean / "app.py").write_text("print('x')\n")
        (clean / "test_app.py").write_text("assert True\n")
        text = project_audit_markdown(project_audit(clean), "en")
        self.assertIn("no items found by the current rules", text)
        self.assertIn("This is not a security certification.", text)
        self.assertIn("Nothing urgent.", text)

    def test_suppressed_items_stay_visible_with_reason(self):
        (self.root / ".hybrid-ignore.json").write_text(json.dumps({"schema_version": 1, "ignore": [
            {"rule": "SUPABASE_SECRET", "path": "src/a.ts", "reason": "Chave sintética de demonstração."}]}))
        text = project_audit_markdown(project_audit(self.root))
        self.assertIn("## Ignorados com justificativa", text)
        self.assertIn("1 item (`SUPABASE_SECRET` × 1)", text)
        self.assertIn("(1 ocorrência): `src/b.ts:1`", text)

    def test_untrusted_path_cannot_break_out_of_code_span(self):
        report = project_audit(self.root)
        report["assessment"]["findings"][0]["path"] = "a`b\n# injected"
        text = project_audit_markdown(report)
        self.assertNotIn("\n# injected", text)
        self.assertIn("`a'b # injected:", text)

    def test_cli_markdown_and_summary_file_outside_target(self):
        code, printed = self.run_cli("--format", "markdown")
        self.assertEqual(code, 0)
        self.assertTrue(printed.startswith("# Auditoria do projeto — resumo"))
        summary = Path(self.tmp.name) / "out" / "resumo.md"
        report = Path(self.tmp.name) / "out" / "report.json"
        code, printed = self.run_cli("--output", str(report), "--summary", str(summary), "--lang", "en")
        self.assertEqual(json.loads(printed)["summary"], str(summary.resolve()))
        self.assertTrue(summary.read_text(encoding="utf-8").startswith("# Project audit — summary"))
        self.assertEqual(json.loads(report.read_text(encoding="utf-8"))["kind"], "hybrid.project-audit.v1")
        with self.assertRaises(SystemExit) as error, contextlib.redirect_stderr(io.StringIO()):
            self.run_cli("--summary", str(self.root / "resumo.md"))
        self.assertEqual(error.exception.code, 2)
        self.assertFalse((self.root / "resumo.md").exists())


if __name__ == "__main__":
    unittest.main()
