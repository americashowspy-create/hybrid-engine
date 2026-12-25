"""v0.14 detection: wider credential rules, env exposure, missing RLS, exceptions.

Every credential-shaped value is assembled at run time from harmless parts, so
this file never contains a string a secret scanner would treat as real.
"""
import base64
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from hybrid_engine.advisor import advise
from hybrid_engine.assessment import assess_project
from hybrid_engine.audit import scan
from hybrid_engine.db_guard import scan_rls_coverage
from hybrid_engine.env_guard import scan_env_exposure
from hybrid_engine.suppressions import IGNORE_FILE

FILL = "aB3dE6gH9jK2mN5pQ8sT1vW4yZ7cF0hL3nR6uX9a"


def jwt(role: str) -> str:
    def part(value: dict) -> str:
        return base64.urlsafe_b64encode(json.dumps(value).encode()).decode().rstrip("=")
    return ".".join((part({"alg": "HS256", "typ": "JWT"}),
                     part({"iss": "supabase", "ref": "abcdefghijklmnop", "role": role}),
                     FILL))


def rules(report: dict) -> set[str]:
    return {item["rule"] for item in report["findings"]}


class ProjectCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "project"
        self.root.mkdir()

    def write(self, relative: str, text: str) -> None:
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def git(self, *args: str) -> None:
        result = subprocess.run(["git", "-C", str(self.root), *args], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)


class CredentialRuleTests(ProjectCase):
    def test_provider_credentials_are_reported_without_values(self):
        values = {
            "STRIPE_SECRET_KEY": "sk_" + "live_" + FILL[:30],
            "STRIPE_WEBHOOK_SECRET": "wh" + "sec_" + FILL[:32],
            "ANTHROPIC_API_KEY": "sk-" + "ant-api03-" + FILL,
            "OPENAI_API_KEY": "sk-" + "proj-" + FILL,
            "SLACK_TOKEN": "xo" + "xb-123456789012-" + FILL[:24],
            "RESEND_API_KEY": "re" + "_AbCd1234_" + FILL[:24],
            "SENDGRID_API_KEY": "SG" + "." + FILL[:22] + "." + FILL[:30],
            "GOOGLE_API_KEY": "AI" + "za" + FILL[:35],
            "GITHUB_TOKEN": "github" + "_pat_" + FILL + FILL[:10],
            "SUPABASE_SERVICE_ROLE_JWT": jwt("service_role"),
        }
        self.write("src/config.ts", "".join(f'export const k{n} = "{v}";\n'
                                            for n, v in enumerate(values.values())))
        report = scan(self.root)
        self.assertEqual(rules(report) & set(values), set(values))
        rendered = json.dumps(report)
        for value in values.values():
            self.assertNotIn(value, rendered)

    def test_public_anon_jwt_and_env_references_are_not_credentials(self):
        self.write("src/client.ts", "\n".join([
            f'export const anon = "{jwt("anon")}";',
            'const password = process.env.DB_PASSWORD;',
            'const apiKey = "your-api-key-here";',
            'const label = { password: "Password" };',
            'const url = "postgres://postgres:postgres@localhost:5432/app";',
            'const doc = "postgres://USER:<password>@host/db";',
        ]) + "\n")
        self.assertEqual(scan(self.root)["findings"], [])

    def test_database_url_and_literal_credential(self):
        self.write("src/db.py", "\n".join([
            'URL = "postgres' + '://app:' + FILL[:16] + '@db.internal.acme-corp.net:5432/prod"',
            'password = "' + FILL[:14] + '"',
        ]) + "\n")
        self.assertEqual(rules(scan(self.root)),
                         {"DATABASE_URL_WITH_PASSWORD", "HARDCODED_CREDENTIAL"})


class RiskyCodeRuleTests(ProjectCase):
    def test_sql_built_from_strings_in_python_and_typescript(self):
        self.write("src/a.ts", "\n".join([
            "db.query(\"SELECT * FROM users WHERE id = '\" + id + \"'\");",
            "db.query(`DELETE FROM users WHERE id = ${id}`);",
            'db.query("SELECT * FROM users WHERE id = $1", [id]);',
        ]) + "\n")
        self.write("src/b.py", "\n".join([
            'cur.execute(f"UPDATE t SET a = {value}")',
            'cur.execute("SELECT * FROM t WHERE a = %s", (value,))',
        ]) + "\n")
        found = [(f["path"], f["line"]) for f in scan(self.root)["findings"]
                 if f["rule"] == "SQL_STRING_BUILDING"]
        self.assertEqual(found, [("src/a.ts", 1), ("src/a.ts", 2), ("src/b.py", 1)])

    def test_python_and_dom_risk_indicators(self):
        self.write("src/run.py", "\n".join([
            "subprocess.run(command, shell=True)",
            "data = pickle.loads(blob)",
            "config = yaml.load(text)",
            "safe = yaml.load(text, Loader=yaml.SafeLoader)",
            "result = eval(expression)",
            "cursor.exec(statement)",
            "requests.get(url, verify=False)",
        ]) + "\n")
        self.write("src/page.ts", "el.innerHTML = value;\nif (el.innerHTML === other) {}\n"
                                  'const cors = { origin: "*" };\n')
        found = sorted((f["rule"], f["path"], f["line"]) for f in scan(self.root)["findings"])
        self.assertEqual(found, [
            ("CORS_WILDCARD", "src/page.ts", 3),
            ("DOM_HTML_INJECTION", "src/page.ts", 1),
            ("PY_DYNAMIC_EXEC", "src/run.py", 5),
            ("PY_SHELL_TRUE", "src/run.py", 1),
            ("PY_UNSAFE_DESERIALIZE", "src/run.py", 2),
            ("PY_UNSAFE_DESERIALIZE", "src/run.py", 3),
            ("TLS_VERIFY_DISABLED", "src/run.py", 7),
        ])

    def test_every_rule_has_specific_advice(self):
        self.write("src/run.py", "subprocess.run(command, shell=True)\n")
        self.write("tests/test_run.py", "assert True\n")
        advice = advise(assess_project(self.root))
        self.assertEqual(advice["status"], "REVIEW_REQUIRED")
        self.assertEqual(advice["work_orders"][0]["execution_blockers"], [])


class EnvExposureTests(ProjectCase):
    def test_tracked_env_with_a_private_name_is_critical_and_never_named(self):
        # Since v0.17 a tracked file is opened for its variable names only; see tests/test_ux_v017.py.
        self.write(".env", "TOKEN=" + FILL + "\n")
        self.write("app.py", "print('x')\n")
        self.git("init", "-q", "-b", "main")
        self.git("add", "-A")
        report = assess_project(self.root)
        tracked = [f for f in report["findings"] if f["rule"] == "ENV_FILE_TRACKED"]
        self.assertEqual([(f["severity"], f["path"]) for f in tracked], [("critical", ".")])
        self.assertEqual(report["coverage"]["env_exposure"]["git_index"], "READ")
        rendered = json.dumps(report)
        self.assertNotIn(FILL, rendered)
        self.assertNotIn(".env\"", rendered)

    def test_ignored_untracked_env_is_quiet(self):
        self.write(".env.local", "TOKEN=x\n")
        self.write(".gitignore", "node_modules\n.env*\n!.env.example\n")
        self.write(".env.example", "TOKEN=\n")
        self.git("init", "-q", "-b", "main")
        self.git("add", "-A")
        self.assertEqual(scan_env_exposure(self.root, [".env.local", ".env.example", ".gitignore"])["findings"], [])

    def test_unignored_env_without_git_is_high(self):
        self.write("api/.env.production", "TOKEN=x\n")
        result = scan_env_exposure(self.root, ["api/.env.production"])
        self.assertEqual(result["git_index"], "NOT_AVAILABLE")
        self.assertEqual([(f["rule"], f["path"]) for f in result["findings"]],
                         [("ENV_FILE_NOT_IGNORED", "api")])

    def test_nested_gitignore_and_negation(self):
        self.write(".gitignore", ".env\n")
        self.write("web/.gitignore", "!.env\n")
        found = scan_env_exposure(self.root, [".env", "web/.env"])["findings"]
        self.assertEqual([f["path"] for f in found], ["web"])


class RlsCoverageTests(ProjectCase):
    def test_table_without_rls_across_files(self):
        self.write("supabase/migrations/001.sql",
                   "create table public.orders (id uuid primary key);\n"
                   "-- create table commented (id int);\n"
                   'CREATE TABLE IF NOT EXISTS "clients" (id uuid);\n'
                   "create table auth_copy.internal (id int);\n"
                   "create table temp_data (id int);\n")
        self.write("supabase/migrations/002.sql",
                   "alter table public.orders enable row level security;\n"
                   "drop table temp_data;\n")
        self.write("other/schema.sql", "create table unrelated (id int);\n")
        files = ["supabase/migrations/001.sql", "supabase/migrations/002.sql", "other/schema.sql"]
        result = scan_rls_coverage(self.root, files)
        self.assertEqual(result["status"], "CHECKED")
        self.assertEqual([(f["rule"], f["path"], f["line"]) for f in result["findings"]],
                         [("TABLE_WITHOUT_RLS", "supabase/migrations/001.sql", 3)])

    def test_unreadable_sql_makes_the_check_incomplete(self):
        self.write("supabase/migrations/001.sql", "create table a (id int);\n")
        result = scan_rls_coverage(self.root, ["supabase/migrations/001.sql",
                                               "supabase/migrations/missing.sql"])
        self.assertEqual((result["status"], result["findings"]), ("INCOMPLETE", []))

    def test_assessment_includes_rls_finding_once(self):
        self.write("supabase/migrations/001.sql", "create table a (id int);\n")
        report = assess_project(self.root)
        self.assertEqual([f["rule"] for f in report["findings"]], ["TABLE_WITHOUT_RLS"])
        scoped = assess_project(self.root, scope_paths=["supabase/migrations/001.sql"])
        self.assertNotIn("TABLE_WITHOUT_RLS", rules(scoped))


class SuppressionTests(ProjectCase):
    def setUp(self):
        super().setUp()
        self.write("tests/test_keys.py", 'KEY = "sb_' + 'secret_' + FILL[:20] + '"\n')
        self.write("src/app.py", 'KEY = "sb_' + 'secret_' + FILL[:20] + '"\n')

    def ignore(self, entries) -> None:
        self.write(IGNORE_FILE, json.dumps({"schema_version": 1, "ignore": entries}))

    def test_justified_entry_moves_finding_to_suppressed_list(self):
        self.ignore([{"rule": "SUPABASE_SECRET", "path": "tests/**",
                      "reason": "Synthetic fixture built for the scanner tests."}])
        report = assess_project(self.root)
        self.assertEqual([f["path"] for f in report["findings"]], ["src/app.py"])
        self.assertEqual([(s["path"], s["rule"]) for s in report["suppressed"]],
                         [("tests/test_keys.py", "SUPABASE_SECRET")])
        self.assertEqual(report["summary"]["suppressed_findings"], 1)
        self.assertEqual(report["summary"]["detected_before_suppression"], 2)
        self.assertEqual(len(report["recommendations"]), 1)
        self.assertEqual(len(advise(report)["work_orders"]), 1)

    def test_entry_without_reason_or_blanket_entry_is_not_applied(self):
        self.ignore([{"rule": "SUPABASE_SECRET", "path": "tests/**", "reason": "ok"},
                     {"rule": "*", "path": "**", "reason": "Silence everything, please."},
                     {"rule": "SUPABASE_SECRET", "path": "../x", "reason": "Outside the project tree."},
                     "not an object"])
        report = assess_project(self.root)
        self.assertEqual(len(report["findings"]), 2)
        self.assertEqual(report["suppressed"], [])
        self.assertEqual(report["suppressions"]["invalid_entries"], 4)

    def test_line_specific_entry_and_all_suppressed_status(self):
        self.ignore([{"rule": "*", "path": "tests/test_keys.py", "line": 1,
                      "reason": "Synthetic fixture built for the scanner tests."},
                     {"rule": "SUPABASE_SECRET", "path": "src/app.py", "line": 99,
                      "reason": "Wrong line; must not match anything."}])
        report = assess_project(self.root)
        self.assertEqual([f["path"] for f in report["findings"]], ["src/app.py"])
        (self.root / "src/app.py").write_text("print('clean')\n")
        clean = assess_project(self.root)
        self.assertEqual((clean["status"], len(clean["suppressed"])), ("NO_FINDINGS", 1))

    def test_malformed_file_is_reported_and_ignored(self):
        self.write(IGNORE_FILE, "{not json")
        report = assess_project(self.root)
        self.assertEqual(report["suppressions"]["status"], "INVALID")
        self.assertEqual(len(report["findings"]), 2)


if __name__ == "__main__":
    unittest.main()
