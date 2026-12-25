"""v0.15 hygiene and performance indicators, the architecture map and the health score."""
import contextlib
import io
import json
import tempfile
import time
import unittest
from pathlib import Path

from hybrid_engine.advisor import advise
from hybrid_engine.archmap import build_map, map_markdown
from hybrid_engine.assessment import assess_project
from hybrid_engine.cli import main
from hybrid_engine.db_guard import scan_rls_coverage
from hybrid_engine.health import compute_health, record_history
from hybrid_engine.project_audit import project_audit
from hybrid_engine.quality import Corpus, scan_quality
from hybrid_engine.summary import project_audit_markdown


class ProjectCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "project"
        self.root.mkdir()

    def write(self, relative: str, text: str = "", size: int = 0) -> None:
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        if size:
            path.write_bytes(b"\x89PNG" + b"x" * size)
        else:
            path.write_text(text, encoding="utf-8")

    def files(self) -> list[str]:
        return sorted(p.relative_to(self.root).as_posix() for p in self.root.rglob("*") if p.is_file())

    def quality(self) -> dict:
        return scan_quality(Corpus(self.root, self.files()))

    def found(self, rule: str) -> list[dict]:
        return [f for f in self.quality()["findings"] if f["rule"] == rule]

    def web_app(self) -> None:
        self.write("package.json", json.dumps({
            "name": "demo", "scripts": {"dev": "vite", "serve": "serve dist"},
            "dependencies": {"react": "^19", "zod": "^3", "left-pad": "^1", "serve": "^14",
                             "tailwindcss-animate": "^1", "@types/node": "^22"},
            "devDependencies": {"vite": "^6"}}, indent=2))
        self.write("tailwind.config.ts", 'export default { plugins: [require("tailwindcss-animate")] };\n')
        self.write("index.html", '<script type="module" src="/src/main.tsx"></script>\n<img src="/logo.png">\n')
        self.write("src/main.tsx", 'import App from "./App";\nimport "./index.css";\nconsole.log(App);\n')
        self.write("src/App.tsx", 'import { Button } from "@/components/Button";\nimport { z } from "zod";\n'
                                  'import hero from "./assets/hero.webp";\nexport default () => [Button, z, hero];\n')
        self.write("src/components/Button.tsx", 'import { cn } from "../lib/utils";\nexport const Button = cn;\n')
        self.write("src/components/Unused.tsx", "export const Unused = 1;\n")
        self.write("src/components/Legacy.tsx", "export const Legacy = 2;\n")
        self.write("src/lib/utils.ts", "export const cn = () => 1;\n")
        self.write("src/lib/dead.ts", "export const dead = 3;\n")
        self.write("src/index.css", '@import "tailwindcss";\n')
        self.write("src/App.test.tsx", 'import App from "./App";\ntest("x", () => App);\n')
        self.write("public/logo.png", size=10_000)
        self.write("public/old-banner.png", size=20_000)
        self.write("public/favicon.ico", size=1_000)
        self.write("src/assets/hero.webp", size=30_000)


class HygieneTests(ProjectCase):
    def test_orphans_grouped_by_folder_with_alias_and_entry_points_respected(self):
        self.web_app()
        orphans = self.found("ORPHAN_SOURCE_FILES")
        self.assertEqual([(f["path"], f["related_paths"]) for f in orphans], [
            ("src/components", ["src/components/Legacy.tsx", "src/components/Unused.tsx"]),
            ("src/lib", ["src/lib/dead.ts"])])
        self.assertEqual(orphans[0]["metrics"], {"files": 2})

    def test_small_or_unlinked_trees_do_not_report_orphans(self):
        for name in ("a", "b", "c", "d", "e", "f"):
            self.write(f"src/{name}.ts", f"export const {name} = 1;\n")
        self.assertEqual(self.found("ORPHAN_SOURCE_FILES"), [])

    def test_python_modules_named_in_config_or_run_as_scripts_are_not_orphans(self):
        self.write("pyproject.toml", '[project.scripts]\ntool = "pkg.cli:main"\n')
        self.write("pkg/__init__.py", "")
        self.write("pkg/cli.py", "from .core import run\nfrom . import helpers\n")
        self.write("pkg/core.py", "def run(): pass\n")
        self.write("pkg/helpers.py", "X = 1\n")
        self.write("pkg/job.py", 'if __name__ == "__main__":\n    pass\n')
        self.write("pkg/forgotten.py", "Y = 2\n")
        self.write("tests/test_core.py", "from pkg.core import run\n")
        self.assertEqual([f["related_paths"] for f in self.found("ORPHAN_SOURCE_FILES")], [["pkg/forgotten.py"]])

    def test_unused_dependency_ignores_types_config_and_script_usage(self):
        self.web_app()
        unused = self.found("UNUSED_DEPENDENCY")
        self.assertEqual(len(unused), 1)
        line = (self.root / "package.json").read_text(encoding="utf-8").splitlines()[unused[0]["line"] - 1]
        self.assertIn('"left-pad"', line)

    def test_unreferenced_assets_respect_conventions_and_run_time_names(self):
        self.web_app()
        assets = self.found("UNREFERENCED_ASSETS")
        self.assertEqual([(f["path"], f["related_paths"]) for f in assets], [("public", ["public/old-banner.png"])])
        self.write("public/fotos/a.jpg", size=5_000)
        self.write("public/fotos/b.jpg", size=5_000)
        self.write("src/lib/photo.ts", "export const url = (slug: string) => `/fotos/${slug}.jpg`;\n")
        self.assertEqual([f["path"] for f in self.found("UNREFERENCED_ASSETS")], ["public"])

    def test_near_duplicate_files_are_grouped_and_exact_copies_left_to_the_other_rule(self):
        body = "\n".join(f"export function step{n}(input: number) {{ return input * {n} + {n}; }}" for n in range(60))
        self.write("src/a/calc.ts", body + "\nexport const variant = 'a';\n")
        self.write("src/b/calc.ts", body + "\nexport const variant = 'b';\n")
        self.write("src/c/calc.ts", body + "\nexport const variant = 'b';\n")
        self.write("src/other.ts", "\n".join(f"export const value{n} = compute({n}, 'other');" for n in range(60)))
        groups = self.found("NEAR_DUPLICATE_SOURCE")
        self.assertEqual(len(groups), 1)
        self.assertEqual([groups[0]["path"]] + groups[0]["related_paths"],
                         ["src/a/calc.ts", "src/b/calc.ts", "src/c/calc.ts"])
        self.assertGreaterEqual(groups[0]["metrics"]["similarity_percent"], 85)

    def test_partial_read_withholds_absence_based_rules(self):
        self.web_app()
        self.write("src/huge.ts", "x" * (600 * 1024))
        result = self.quality()
        self.assertEqual(result["status"], "PARTIAL")
        self.assertIn("ORPHAN_SOURCE_FILES", result["rules_withheld"])
        self.assertFalse({f["rule"] for f in result["findings"]}
                         & {"ORPHAN_SOURCE_FILES", "UNUSED_DEPENDENCY", "UNREFERENCED_ASSETS"})

    def test_private_env_is_never_read_and_long_lines_stay_fast(self):
        self.write(".env", "SECRET=hero.png\n")
        self.write("src/blob.js", "a" * 400_000 + "/${x}" + "b" * 100_000 + ".png\n")
        started = time.monotonic()
        corpus = Corpus(self.root, self.files())
        scan_quality(corpus)
        self.assertLess(time.monotonic() - started, 5)
        self.assertNotIn(".env", corpus.texts)


class PerformanceTests(ProjectCase):
    def test_heavy_assets_by_folder_and_severity(self):
        self.write("public/img/small.png", size=50_000)
        self.write("public/img/big.png", size=2_000_000)
        self.write("public/img/medium.jpg", size=500_000)
        self.write("docs/screenshot.png", size=3_000_000)
        heavy = self.found("HEAVY_STATIC_ASSETS")
        self.assertEqual([(f["path"], f["severity"], f["metrics"]["files"]) for f in heavy],
                         [("public/img", "medium", 2)])
        self.assertEqual(heavy[0]["related_paths"], ["public/img/big.png", "public/img/medium.jpg"])

    def test_query_in_loop_skips_batches_and_fixed_lists(self):
        self.write("src/repo.ts", "\n".join([
            "for (const id of ids) {",
            '  const { data } = await supabase.from("orders").select("id").eq("user", id);',
            "}",
            "for (let i = 0; i < rows.length; i += 500) {",
            '  await supabase.from("orders").insert(rows.slice(i, i + 500));',
            "}",
            'for (const col of ["cpf", "email"]) {',
            '  await db.from("members").select("id").eq(col, value);',
            "}",
            "await Promise.all(items.map(async (item) => {",
            "  return prisma.user.findMany({ where: { id: item } });",
            "}));",
            "const one = await prisma.user.findMany();",
        ]) + "\n")
        self.write("src/job.py", "for user in users:\n    cursor.execute(query, (user,))\nprint('done')\n")
        self.write("tests/test_job.py", "for user in users:\n    cursor.execute(query, (user,))\n")
        self.assertEqual([(f["path"], f["line"]) for f in self.found("QUERY_IN_LOOP")],
                         [("src/job.py", 2), ("src/repo.ts", 2)])

    def test_select_all_heavy_import_and_eager_routes(self):
        self.write("src/data.ts", 'const a = supabase.from("t").select("*");\nconst b = supabase.from("t").select("id");\n'
                                  'const c = supabase.from("u").select(\'*\', { count: "exact" });\n')
        self.write("src/util.ts", 'import _ from "lodash";\nimport { format } from "date-fns";\n')
        pages = "".join(f'import Page{n} from "./pages/Page{n}";\n' for n in range(7))
        routes = "".join(f'<Route path="/p{n}" element={{<Page{n} />}} />\n' for n in range(7))
        self.write("src/App.tsx", pages + routes)
        self.write("src/Lazy.tsx", pages + "const Extra = lazy(() => import('./pages/Extra'));\n" + routes)
        select = self.found("SELECT_ALL_COLUMNS")
        self.assertEqual([(f["path"], f["line"], f["metrics"]) for f in select],
                         [("src/data.ts", 1, {"occurrences": 2})])
        self.assertEqual([(f["path"], f["line"]) for f in self.found("HEAVY_LIBRARY_IMPORT")], [("src/util.ts", 1)])
        self.assertEqual([f["path"] for f in self.found("ROUTES_NOT_LAZY")], ["src/App.tsx"])

    def test_foreign_key_without_index_across_migrations(self):
        self.write("supabase/migrations/1.sql", "\n".join([
            "create table public.users (id uuid primary key, email text unique);",
            "create table orders (",
            "  id uuid primary key,",
            "  user_id uuid not null references users(id) on delete cascade,",
            "  coupon_id uuid references coupons(id), -- comment with , comma",
            "  owner uuid,",
            "  constraint fk_owner foreign key (owner) references users(id)",
            ");",
            "create table links (a uuid references users(id), b uuid references users(id), primary key (a, b));",
        ]) + "\n")
        self.write("supabase/migrations/2.sql",
                   "create index concurrently if not exists orders_user on public.orders using btree (user_id, id);\n"
                   "alter table orders add column seller uuid references users(id);\n"
                   "create index on orders (owner);\n")
        self.write("docs/draft.sql", "create table drafts (x uuid references users(id));\n")
        found = [(f["path"][-5:], f["line"]) for f in self.found("FK_WITHOUT_INDEX")]
        self.assertEqual(found, [("1.sql", 5), ("1.sql", 9), ("2.sql", 2)])

    def test_dynamic_rls_enable_is_not_reported_as_missing(self):
        self.write("supabase/migrations/1.sql", "\n".join([
            "create table public.club_roles (id uuid primary key);",
            "create table public.club_other (id uuid primary key);",
            "DO $$ DECLARE t text; BEGIN",
            "  FOREACH t IN ARRAY ARRAY['club_roles'] LOOP",
            "    EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY', t);",
            "  END LOOP; END $$;",
        ]) + "\n")
        result = scan_rls_coverage(self.root, ["supabase/migrations/1.sql"])
        self.assertEqual([f["line"] for f in result["findings"]], [2])
        self.assertEqual(result["dynamic_enable_statements"], 1)
        self.write("supabase/migrations/2.sql",
                   "DO $$ DECLARE r record; BEGIN FOR r IN SELECT tablename FROM pg_tables LOOP\n"
                   "EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', r.tablename); END LOOP; END $$;\n")
        result = scan_rls_coverage(self.root, ["supabase/migrations/1.sql", "supabase/migrations/2.sql"])
        self.assertEqual(result["findings"], [])


class IntegrationTests(ProjectCase):
    def setUp(self):
        super().setUp()
        HygieneTests.web_app(self)
        self.write("public/big.png", size=2_000_000)
        self.write("src/main.tsx", 'import App from "./App";\nimport "./index.css";\nimport "/big.png";\nconsole.log(App);\n')

    def run_cli(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = main(list(args))
        return code, out.getvalue()

    def test_findings_reach_assessment_advisor_and_summary(self):
        report = project_audit(self.root)
        rules = {f["rule"] for f in report["assessment"]["findings"]}
        self.assertLessEqual({"ORPHAN_SOURCE_FILES", "UNUSED_DEPENDENCY", "UNREFERENCED_ASSETS",
                              "HEAVY_STATIC_ASSETS"}, rules)
        self.assertEqual(report["dimensions"]["performance_operations"], "PARTIAL_STATIC")
        orders = advise(report["assessment"])["work_orders"]
        self.assertTrue(all(not o["execution_blockers"] for o in orders))
        text = project_audit_markdown(report)
        self.assertIn("## Nota de saúde", text)
        self.assertIn("**Arquivos de código sem uso aparente** (3 arquivo(s) em 2 pasta(s))", text)
        self.assertIn("Arquivos pesados publicados no site", text)
        self.assertIn("`src/components/`", text)
        scoped = assess_project(self.root, scope_paths=["src/App.tsx"])
        self.assertEqual(scoped["coverage"]["quality"]["status"], "NOT_CHECKED_IN_SCOPED_RUN")
        self.assertNotIn("architecture_map", scoped)

    def test_health_score_dimensions_and_critical_cap(self):
        report = project_audit(self.root)
        health = report["health"]
        self.assertEqual(health["dimensions"]["database"], {"score": None, "grade": None, "findings": 0,
                                                            "applicable": False})
        self.assertEqual(health["dimensions"]["security"]["score"], 100)
        self.assertLess(health["dimensions"]["hygiene"]["score"], 100)
        self.assertLess(health["dimensions"]["performance"]["score"], 100)
        self.assertEqual(health["dimensions"]["tests"]["score"], 85)  # One test file for eight others.
        self.assertGreaterEqual(health["overall"], 90)
        (self.root / "src/key.ts").write_text('export const k = "sb_' + 'secret_' + 'aB3dE6gH9jK2mN5pQ8sT";\n')
        (self.root / "src/App.tsx").write_text('import { k } from "./key";\nexport default k;\n')
        capped = compute_health(project_audit(self.root))
        self.assertLessEqual(capped["overall"], 59)
        self.assertEqual(capped["dimensions"]["security"]["score"], 70)

    def test_history_records_change_outside_the_target(self):
        history = Path(self.tmp.name) / "history" / "demo.json"
        first = record_history(history, self.root, project_audit(self.root)["health"])
        self.assertEqual((first["entries"], first["change"]), (1, None))
        (self.root / "public/big.png").unlink()
        (self.root / "src/main.tsx").write_text('import App from "./App";\nimport "./index.css";\nconsole.log(App);\n')
        code, printed = self.run_cli("health", "--target", str(self.root), "--history", str(history))
        self.assertEqual(code, 0)
        self.assertIn("Desde a auditoria anterior", printed)
        saved = json.loads(history.read_text(encoding="utf-8"))
        self.assertEqual((saved["kind"], len(saved["entries"])), ("hybrid.health-history.v1", 2))
        self.assertGreater(saved["entries"][1]["dimensions"]["performance"],
                           saved["entries"][0]["dimensions"]["performance"])
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            self.run_cli("health", "--target", str(self.root), "--history", str(self.root / "h.json"))
        history.write_text('{"kind": "other"}')
        with self.assertRaises(ValueError):
            record_history(history, self.root, project_audit(self.root)["health"])

    def test_architecture_map_modules_dependencies_and_data_access(self):
        self.write("src/pages/Orders.tsx", 'import { cn } from "../lib/utils";\n'
                                           'export const load = () => supabase.from("orders").select("id");\n')
        self.write("api/orders.ts", 'import { cn } from "../src/lib/utils";\nexport default () => db.query("x");\n')
        data = build_map(Corpus(self.root, self.files()))
        self.assertLessEqual({"React", "Vite"}, set(data["stack"]))
        modules = {m["name"]: m for m in data["modules"]}
        self.assertEqual(modules["src/components"]["files"], 3)
        self.assertEqual(modules["src/pages"]["data_access_files"], 1)
        self.assertIn({"from": "src/components", "to": "src/lib", "imports": 1}, data["dependencies"])
        self.assertEqual(data["data_access"]["ui_examples"], ["src/pages/Orders.tsx"])
        self.assertEqual(data["totals"]["serverless_files"], 1)
        text = map_markdown(data)
        self.assertIn("```mermaid", text)
        self.assertIn("| `src/components` | 3 |", text)
        code, printed = self.run_cli("map", "--target", str(self.root), "--lang", "en")
        self.assertTrue(printed.startswith("# Architecture map"))
        out = Path(self.tmp.name) / "map.json"
        self.run_cli("map", "--target", str(self.root), "--format", "json", "--output", str(out))
        self.assertEqual(json.loads(out.read_text(encoding="utf-8"))["kind"], "hybrid.architecture-map.v1")
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            self.run_cli("map", "--target", str(self.root), "--output", str(self.root / "map.md"))


if __name__ == "__main__":
    unittest.main()
