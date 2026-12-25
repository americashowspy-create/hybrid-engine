"""No score without a real reading, and a terminal that explains itself."""
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from hybrid_engine.cli import COMMAND_GROUPS, main, target_problem
from hybrid_engine.health import record_history
from hybrid_engine.project_audit import project_audit
from hybrid_engine.summary import project_audit_markdown

KEY = "sk_" + "live_51Habcdefghijklmnopqrstuv"


class UsabilityCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "project"
        self.root.mkdir()

    def write(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = main(list(args))
            except SystemExit as exc:
                code = exc.code
        return code, out.getvalue(), err.getvalue()


class ScoreTests(UsabilityCase):
    def rules(self, report):
        return {(item["rule"], item["path"]) for item in report["assessment"]["findings"]}

    def test_empty_folder_has_no_score(self):
        report = project_audit(self.root)
        self.assertIsNone(report["health"]["overall"])
        self.assertIsNone(report["health"]["grade"])
        self.assertEqual({d["score"] for d in report["health"]["dimensions"].values()}, {None})
        text = project_audit_markdown(report)
        self.assertIn("**Sem nota:** nenhum código", text)
        self.assertIn("nenhum código encontrado para analisar", text)
        self.assertNotIn("100", text)
        self.assertIn("**No score:** no code", project_audit_markdown(report, "en"))

    def test_mostly_partial_language_finds_keys_but_gives_no_score(self):
        for n in range(3):
            self.write(f"app/c{n}.php", f'<?php $k = "{KEY}";\n')
        self.write("app.js", "export const a = 1;\n")
        report = project_audit(self.root)
        self.assertIn(("STRIPE_SECRET_KEY", "app/c0.php"), self.rules(report))
        self.assertEqual(report["assessment"]["coverage"]["languages"], {"analyzed_files": 1, "limited": {"PHP": 3}})
        self.assertEqual(report["health"]["unscored_reason"], "MOSTLY_UNSUPPORTED_LANGUAGES")
        text = project_audit_markdown(report)
        self.assertIn("Leitura parcial: **PHP (3)**", text)
        self.assertIn("**Sem nota:** a maior parte", text)
        self.assertIn("Chave secreta do Stripe", text)

    def test_clean_partial_language_is_not_called_clean(self):
        self.write("Main.java", "class Main {}\n")
        self.write("Lib.java", "class Lib {}\n")
        text = project_audit_markdown(project_audit(self.root))
        self.assertIn("a maior parte do código foi lida só parcialmente", text)
        self.assertIn("**na parte que foi lida**", text)
        self.assertNotIn("Nenhuma ação urgente", text)

    def test_minor_partial_language_keeps_the_score_and_is_disclosed(self):
        for n in range(4):
            self.write(f"src/m{n}.py", f"x = {n}\n")
        self.write("android/Main.kt", "class Main\n")
        report = project_audit(self.root)
        self.assertIsInstance(report["health"]["overall"], int)
        self.assertIn("Leitura parcial: **Kotlin (1)**", project_audit_markdown(report))

    def test_component_files_get_javascript_rules(self):
        for name in ("App.vue", "App.svelte", "App.astro", "a.mjs", "b.cjs"):
            self.write("src/" + name, f'const k = "{KEY}";\neval(k);\n')
        found = self.rules(project_audit(self.root))
        for name in ("App.vue", "App.svelte", "App.astro", "a.mjs", "b.cjs"):
            self.assertIn(("STRIPE_SECRET_KEY", "src/" + name), found)
            self.assertIn(("JS_EVAL", "src/" + name), found)

    def test_sql_only_project_is_scored(self):
        self.write("supabase/migrations/1.sql", "create table t(id int);\n")
        health = project_audit(self.root)["health"]
        self.assertIsInstance(health["overall"], int)
        self.assertIsNone(health["dimensions"]["tests"]["score"])

    def test_history_accepts_going_from_no_score_to_score_and_back(self):
        history = Path(self.tmp.name) / "h.json"
        empty = project_audit(self.root)["health"]
        record_history(history, self.root, empty)
        self.write("a.py", "x = 1\n")
        scored = project_audit(self.root)["health"]
        self.assertIsNone(record_history(history, self.root, scored)["change"]["overall"])
        self.assertIsNone(record_history(history, self.root, empty)["change"]["overall"])


class TerminalTests(UsabilityCase):
    def test_folder_can_be_given_directly_or_with_target(self):
        self.write("a.py", "x = 1\n")
        for command in ("check", "map", "health", "inspect", "assess", "db-audit", "project-audit", "status"):
            direct = self.run_cli(command, str(self.root))
            self.assertEqual(direct[0], 0, command)
            if command not in ("assess", "project-audit"):
                self.assertEqual(direct, self.run_cli(command, "--target", str(self.root)), command)
        code, _, err = self.run_cli("check", str(self.root), "--target", str(self.root))
        self.assertEqual(code, 2)
        self.assertIn("uma vez só", err)

    def test_no_arguments_shows_where_to_start(self):
        code, out, _ = self.run_cli()
        self.assertEqual(code, 0)
        self.assertIn("hybrid check PASTA", out)

    def test_plain_messages_for_unusable_targets(self):
        self.write("a.py", "x = 1\n")
        for value, expected in ((str(self.root / "nada"), "não existe"), (str(self.root / "a.py"), "é um arquivo"),
                                ("https://github.com/o/r", "git clone https://github.com/o/r'"),
                                ("git@github.com:o/r.git", "git clone git@github.com:o/r.git'")):
            code, _, err = self.run_cli("check", value)
            self.assertEqual(code, 2)
            self.assertIn(expected, err)
            self.assertNotIn("Errno", err)
        self.assertIn("does not exist", self.run_cli("check", "/nada", "--lang", "en")[2])
        self.assertIsNone(target_problem(self.root, "pt"))

    def test_system_without_descriptor_reads_still_audits_the_folder(self):
        # Native Windows: the portable reader takes over instead of refusing or reading nothing.
        expected = self.run_cli("check", str(self.root))
        with mock.patch("hybrid_engine.source_io.safe_reads_available", return_value=False):
            portable = self.run_cli("check", str(self.root))
        self.assertEqual(portable, expected)
        self.assertEqual(portable[0], 0)
        self.assertIn("## Nota de saúde", portable[1])

    def test_unknown_command_suggests_the_closest(self):
        code, _, err = self.run_cli("chek")
        self.assertEqual(code, 2)
        self.assertIn("hybrid check?", err)
        self.assertIn(f"hybrid check {self.root}", self.run_cli(str(self.root))[2])

    def test_help_groups_every_command_once(self):
        _, out, _ = self.run_cli("--help")
        self.assertLess(out.index("Dia a dia"), out.index("GitHub:"))
        listed = [name for _, commands in COMMAND_GROUPS for name, _ in commands]
        self.assertEqual(len(listed), len(set(listed)))
        self.assertEqual(set(listed), registered_commands())
        self.assertIn("usage: hybrid check", self.run_cli("check", "--help")[1])

    def test_new_is_readable_and_json_when_captured(self):
        target = str(Path(self.tmp.name) / "novo")
        _, text, _ = self.run_cli("new", "--target", target, "--name", "Loja", "--format", "text")
        self.assertIn("Prévia: nada foi criado", text)
        self.assertIn("--apply", text)
        self.assertEqual(json.loads(self.run_cli("new", "--target", target, "--name", "Loja")[1])["status"], "PREVIEW")
        _, text, _ = self.run_cli("new", "--target", target, "--name", "Loja", "--guardian", "none",
                                  "--format", "text", "--apply")
        self.assertIn("Próximos passos:", text)


def registered_commands():
    """Commands known to the parser, read through its own unknown-command path."""
    with mock.patch("hybrid_engine.cli.unknown_command", side_effect=lambda name, known: ",".join(known)):
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.suppress(SystemExit):
            main(["nenhum-comando"])
    return set(err.getvalue().removeprefix("hybrid: ").strip().split(","))


if __name__ == "__main__":
    unittest.main()
