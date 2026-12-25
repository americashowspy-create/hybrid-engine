"""Deterministic, offline project assessment; no application code execution or network."""
from __future__ import annotations

import hashlib
import html
from pathlib import Path

from .audit import LOCKFILES, SCANNABLE, SKIP_DIRS, language_coverage, scan
from .db_guard import scan_database, scan_rls_coverage
from .env_guard import scan_env_exposure
from .archmap import build_map
from .quality import Corpus, scan_quality
from .suppressions import apply_suppressions, load_suppressions
from .source_io import read_source, SourceReader
from .structure import analyze_structure, is_generated
from .packages import analyze_packages
from .enumeration import Enumeration, enumerate_tree

MAX_FILES = 250
MAX_BYTES = 256 * 1024
LONG_FILE_LINES = 500
DUPLICATE_MIN_BYTES = 1024
SOURCE_SUFFIXES = frozenset({".py", ".js", ".jsx", ".ts", ".tsx", ".go", ".rs"})
SCAN_NAMES = frozenset({"Dockerfile", "pyproject.toml", "requirements.txt", "package.json",
                        "tsconfig.json", "vite.config.ts", "vite.config.js"})
LOCKFILES = ("package-lock.json", "npm-shrinkwrap.json", "pnpm-lock.yaml",
             "yarn.lock", "bun.lock", "bun.lockb")
SEVERITY_ORDER = {"critical": 0, "high": 1, "medium": 2, "low": 3}
GUIDANCE = {
    "CONFLICTING_JS_LOCKFILES": (
        "Different package managers have lockfiles beside the same manifest.",
        "Confirm supported installation workflows; retain intentional multiple-manager support or propose one consistent policy.",
        "Document supported managers and verify the authorized clean-install workflow without changing unrelated workspaces."),
    "PACKAGE_MANAGER_LOCK_MISMATCH": (
        "Declared package manager differs from the observed lockfile manager.",
        "Review packageManager and workspace ownership; propose a consistent manager/lockfile pair without installing during assessment.",
        "Manifest declarations and the supported lockfile agree, with workspace behavior documented."),
    "LOCAL_IMPORT_CYCLE": (
        "Observed local import references form a strongly connected component.",
        "Review the cited component and dependency directions; confirm runtime relevance before proposing a small interface extraction.",
        "Relevant imports and tests succeed; document whether the cycle is intentional or removed."),
    "HIGH_LOCAL_FAN_OUT": (
        "The module references at least ten locally resolved source dependencies.",
        "Inspect whether this is an intentional composition root or concentrated coordination; preserve interfaces and compare change cost.",
        "Document the dependency role and preserve import and behavior tests."),
    "CONCENTRATED_CONTROL_FLOW": (
        "Python AST observed at least thirty branch points across at least five definitions.",
        "Review the measured control flow and definition boundaries; select one independently testable behavior if extraction is justified.",
        "Branch-specific regression tests preserve behavior; any extraction has an explicit benefit."),
    "REACT_HTML_INJECTION": (
        "A React HTML rendering sink was observed; exploitability is not established.",
        "Trace the HTML source, interpolation and sanitizer. Static trusted HTML may need no change; "
        "test untrusted paths before choosing sanitization or text rendering.",
        "Document the trust boundary and test hostile HTML where input is untrusted."),
    "LARGE_SOURCE_FILE": (
        "Review whether this file combines unrelated responsibilities.",
        "Identify coherent modules and propose a small behavior-preserving split.",
        "Existing behavior and relevant tests remain unchanged."),
    "EXACT_DUPLICATE_SOURCE": (
        "Two eligible source files have identical content.",
        "Verify the files serve the same purpose before proposing consolidation.",
        "Imports, build outputs and affected tests continue working."),
    "NO_TESTS_DETECTED": (
        "No conventional test files were seen in the bounded source inventory.",
        "Locate the actual test strategy and add a small regression test if absent.",
        "A documented and runnable test covers one critical behavior."),
    "MISSING_JS_LOCKFILE": (
        "A package manifest has no applicable recognized lockfile.",
        "Identify the intended package manager and commit its reproducible lockfile.",
        "A clean install follows the project's supported package manager."),
    "PUBLIC_PRIVILEGED_CONFIG": (
        "A client-exposed variable name appears to reference privileged credentials.",
        "Verify actual exposure; keep privileged credentials on the server.",
        "No privileged value reaches client bundles or public responses."),
    "PERMISSIVE_SQL_POLICY": (
        "A static SQL policy may permit unrestricted row access.",
        "Review intended roles and effective RLS/GRANT settings in an authorized environment.",
        "Role-specific access tests confirm intended isolation."),
    "RLS_DISABLED": (
        "SQL appears to disable row-level security.",
        "Review role permissions, intended access and effective RLS before changing SQL.",
        "Authorized access tests confirm expected row isolation."),
    "DESTRUCTIVE_MIGRATION": (
        "A migration contains a potentially destructive statement.",
        "Review data preservation, backups and a tested rollback on a disposable database.",
        "Migration and rollback are validated outside production."),
    "ENV_FILE_TRACKED": (
        "A private environment file is recorded in the Git index; its values may be in the history.",
        "Without printing values, confirm which credentials the file holds. Stop tracking the file, add an ignore rule, "
        "and obtain separate authorization to rotate every credential it contained; removing the file does not revoke them.",
        "The file is untracked and ignored, and rotation of each exposed credential is recorded privately."),
    "ENV_FILE_TRACKED_PUBLIC": (
        "An environment file is recorded in the Git index, and every variable in it carries a public browser prefix. "
        "Only the current file is read; earlier versions in the Git history are not.",
        "Confirm that none of those values is secret: everything under a public prefix reaches every visitor. "
        "Prefer a value-free example file in Git. Stop tracking the file only after the same variables are set in "
        "the hosting service, because some projects build from the tracked file.",
        "No value in the file is secret, and the project still builds wherever it is deployed."),
    "ENV_FILE_NOT_IGNORED": (
        "A private environment file is not covered by any .gitignore rule.",
        "Add an ignore rule for private environment files and keep a value-free example file for documentation.",
        "Git reports the file as ignored and no private environment file is tracked."),
    "TABLE_WITHOUT_RLS": (
        "A public-schema table is created without row-level security in the Supabase SQL sources.",
        "Check the effective live state with an authorized read-only query, then propose ENABLE ROW LEVEL SECURITY "
        "with explicit role-specific policies in a reviewed migration; do not apply it during assessment.",
        "Authorized access tests show that anonymous and unrelated users cannot read or change the table."),
    "SQL_STRING_BUILDING": (
        "SQL text appears to be assembled with string interpolation.",
        "Trace every interpolated value to its origin. Where any part can come from a request or user, "
        "replace interpolation with parameters or the query builder's bound values.",
        "A regression test proves that hostile input is treated as data, not as SQL."),
    "DATABASE_URL_WITH_PASSWORD": (
        "A database connection URL in source appears to embed a password.",
        "Confirm privately whether the password is real. Move the URL to server-side configuration and, "
        "if it was real, obtain separate authorization to rotate it.",
        "No connection password remains in source or history going forward; rotation is recorded privately."),
    "HARDCODED_CREDENTIAL": (
        "A credential-like literal is assigned directly in source.",
        "Confirm privately whether the value is a real secret; move real secrets to server-side configuration "
        "and rotate them with separate authorization.",
        "The literal is removed or documented as non-secret; any real secret is rotated."),
    "DOM_HTML_INJECTION": (
        "HTML is written into the page through a raw DOM sink.",
        "Trace the value's origin; use text assignment for plain text or a maintained sanitizer for trusted markup.",
        "A test with hostile markup shows that scripts do not execute."),
    "PY_SHELL_TRUE": (
        "A command is executed through a shell.",
        "Verify that no external input reaches the command; prefer an argument list without a shell.",
        "A test shows that shell metacharacters in input are not interpreted."),
    "PY_UNSAFE_DESERIALIZE": (
        "An unsafe deserialization API is used.",
        "Confirm that the data never comes from an untrusted source; prefer a data-only format or a safe loader.",
        "Untrusted input is rejected or parsed with a data-only loader, covered by a test."),
    "PY_DYNAMIC_EXEC": (
        "Code is evaluated dynamically.",
        "Trace the evaluated text to its origin and replace evaluation with a bounded parser where input is external.",
        "External input cannot reach dynamic evaluation, covered by a test."),
    "JS_EVAL": (
        "Dynamic code evaluation was observed; input provenance is unknown.",
        "Trace arguments to eval and determine whether input is attacker-controlled; prefer a bounded parser when applicable.",
        "Document input provenance and test rejection of executable untrusted input."),
    "TLS_VERIFY_DISABLED": (
        "TLS certificate verification appears to be disabled.",
        "Confirm whether the code path can run outside local development; restore verification and trust the correct CA instead.",
        "Production paths verify certificates; any development-only exception is explicit and isolated."),
    "CORS_WILDCARD": (
        "A wildcard CORS origin is configured.",
        "Confirm that the endpoint is public and never combined with credentials; otherwise list allowed origins.",
        "Private or credentialed endpoints reject unlisted origins, covered by a test."),
    "ORPHAN_SOURCE_FILES": (
        "No other file that was read imports or names these source files.",
        "Search for dynamic uses (string paths, routing tables, build configuration, external callers). "
        "If none exists, propose removing the files in their own small change.",
        "The build and the relevant tests pass without the files, or their real entry point is documented."),
    "UNUSED_DEPENDENCY": (
        "A declared runtime dependency is not imported or named by any file that was read.",
        "Confirm that no plugin, script or configuration loads it by name. If unused, remove it with the "
        "package manager so that the lockfile is updated in the same change.",
        "Install, build and tests pass after removal, and the lockfile reflects it."),
    "UNREFERENCED_ASSETS": (
        "Static files in a shipped directory are not named by any file that was read.",
        "Check names built at run time, content stored in the database or CMS, and links from outside the site. "
        "Remove only what is confirmed unused, keeping originals elsewhere if they have value.",
        "The affected pages render every image, font and media file after the removal."),
    "NEAR_DUPLICATE_SOURCE": (
        "Source files share most of their significant lines.",
        "Compare the copies and decide whether the difference is intentional. Where it is not, extract the "
        "shared part once and keep only the real variation in each caller.",
        "Behavior of every former copy is covered by a test or a recorded manual check."),
    "HEAVY_STATIC_ASSETS": (
        "Large static files are shipped from this directory.",
        "Measure what the affected pages actually download. Resize and convert images to a modern format, "
        "compress media, subset fonts, and load below-the-fold media on demand.",
        "A before/after measurement of transferred bytes for the affected pages is recorded."),
    "ROUTES_NOT_LAZY": (
        "Every routed screen is imported up front in the router file.",
        "Load rarely visited screens on demand with the framework's lazy loading, keeping the landing route eager.",
        "The initial bundle is smaller in a recorded build comparison and every route still opens."),
    "HEAVY_LIBRARY_IMPORT": (
        "A large library is imported as a whole.",
        "Import only the members that are used, or replace the library with a lighter equivalent where it is "
        "used for one or two helpers.",
        "A recorded build comparison shows the change in bundle size; behavior is unchanged."),
    "QUERY_IN_LOOP": (
        "A data-access call appears inside a loop.",
        "Confirm how many iterations occur in practice. Where the loop grows with data, fetch the rows in one "
        "query (an IN filter, a join or a batch call) and combine them in memory.",
        "A test or trace shows a fixed number of queries regardless of the number of items."),
    "SELECT_ALL_COLUMNS": (
        "Queries request every column of a table.",
        "List the columns the caller uses, especially on tables with large or sensitive fields.",
        "The query names its columns and the consuming code still receives what it needs."),
    "FK_WITHOUT_INDEX": (
        "A foreign-key column has no index starting with it in the SQL sources.",
        "Check the live schema and query plans with authorized read-only access. Where joins or cascades use "
        "the column, propose an index in a reviewed migration; do not apply it during assessment.",
        "An authorized query plan shows the index in use, and the migration has a rollback."),
}
DEFAULT_GUIDANCE = (
    "The source contains a heuristic indicator, not a verified defect.",
    "Inspect the cited location and confirm applicability before proposing a small fix.",
    "A targeted test or authorized inspection confirms the behavior after review.",
)


def _inventory(root: Path, tree: Enumeration, *,
               selected_paths: set[str] | None = None) -> tuple[list[str], int, int, bool, bool]:
    """Find bounded eligible files without opening any real .env file."""
    found: list[str] = []
    ignored_sensitive = 0
    skipped = 0
    truncated = False
    has_tests = False
    for rel in tree.files:
        path = root / rel
        name = path.name
        rel = path.relative_to(root).as_posix()
        if selected_paths is not None and rel not in selected_paths:
            continue
        if path.is_symlink():
            skipped += 1  # A regular inventory entry changed before reading.
            continue
        if name.startswith(".env"):
            ignored_sensitive += 1
            continue
        if name in LOCKFILES:
            continue  # Presence is read by the package checks; an oversized lockfile is not a coverage gap.
        suffix = path.suffix.lower()
        if suffix not in SCANNABLE and suffix not in {".toml", ".prisma", ".rules"} and name not in SCAN_NAMES:
            continue
        if len(found) >= MAX_FILES:
            truncated = True
            break
        try:
            if path.stat().st_size > MAX_BYTES:
                skipped += 1
                continue
        except OSError:
            skipped += 1
            continue
        found.append(rel)
        has_tests = has_tests or (suffix in SOURCE_SUFFIXES and _is_test_source(rel))
    skipped += tree.errors + tree.special_files_excluded
    truncated = truncated or tree.truncated
    return found, skipped, ignored_sensitive, truncated, has_tests


def _is_test_source(path: str) -> bool:
    """Identify ordinary test paths; real credential matches still remain findings."""
    parts = Path(path).parts
    name = parts[-1] if parts else ""
    return (any(part in ("test", "tests", "__tests__") for part in parts[:-1])
            or name.startswith("test_")
            or name.endswith(("_test.py", ".test.js", ".test.ts", ".test.tsx",
                              ".spec.js", ".spec.ts", ".spec.tsx", ".test.jsx", ".spec.jsx",
                              "_test.go", "_test.rs")))


def _is_generated_supabase_types(path: Path, source: str) -> bool:
    """Narrow signature; a filename alone is insufficient to classify generated code."""
    return (path.name == "database.types.ts"
            and "export type Database =" in source
            and "__InternalSupabase" in source)


def _finding(source: str, rule: str, severity: str, category: str,
             path: str, line: int, message: str) -> dict:
    key = f"{source}:{rule}:{path}:{line}"
    return {
        "id": hashlib.sha256(key.encode("utf-8")).hexdigest()[:16],
        "source": source, "rule": rule, "severity": severity,
        "category": category, "confidence": "suspected",
        "context": "test_source" if _is_test_source(path) else "application_source",
        "path": path, "line": line, "message": message,
    }


def _architecture(root: Path, candidates: list[str], *, has_tests: bool,
                  inventory_truncated: bool, reader=read_source) -> tuple[list[dict], int, int]:
    results: list[dict] = []
    hashes: dict[str, str] = {}
    source_count = 0
    skipped = 0
    generated_size_excluded = 0
    for rel in candidates:
        path = root / rel
        if path.suffix.lower() not in SOURCE_SUFFIXES:
            continue
        try:
            content = reader(root, rel, MAX_BYTES)
            if b"\x00" in content:
                skipped += 1
                continue
            source = content.decode("utf-8")
        except (OSError, UnicodeDecodeError):
            skipped += 1
            continue
        if is_generated(rel, source):
            if len(source.splitlines()) > LONG_FILE_LINES and _is_generated_supabase_types(path, source):
                generated_size_excluded += 1
            continue
        source_count += 1
        line_count = len(source.splitlines())
        if line_count > LONG_FILE_LINES:
            results.append(_finding(
                "architecture", "LARGE_SOURCE_FILE", "low", "architecture",
                rel, 1, f"Source file has {line_count} lines; review cohesion before refactoring."))
        if len(content) >= DUPLICATE_MIN_BYTES:
            digest = hashlib.sha256(content).hexdigest()
            if digest in hashes:
                duplicate = _finding(
                    "architecture", "EXACT_DUPLICATE_SOURCE", "medium", "architecture",
                    rel, 1, "Eligible source is byte-identical to another file; verify intent.")
                duplicate["related_paths"] = [hashes[digest]]
                results.append(duplicate)
            else:
                hashes[digest] = rel
    if source_count and not has_tests and not inventory_truncated:
        results.append(_finding(
            "architecture", "NO_TESTS_DETECTED", "low", "quality",
            ".", 1, "No conventional test files found in the bounded inventory; verify test coverage."))
    return results, skipped, generated_size_excluded


def assess_project(target: Path, *, scope_paths: list[str] | None = None,
                   enumeration: Enumeration | None = None,
                   reader: SourceReader | None = None) -> dict:
    """Inspect source conservatively; optional exact-file batches share the root."""
    root = Path(target).expanduser().resolve(strict=True)
    if not root.is_dir():
        raise ValueError("Target must be a directory")
    reader = reader or SourceReader(root)
    tree = enumeration if enumeration is not None else enumerate_tree(root, SKIP_DIRS)
    selected = None if scope_paths is None else set(scope_paths)
    if selected is not None:
        if len(selected) != len(scope_paths) or len(selected) > MAX_FILES:
            raise ValueError("Scoped assessment requires unique paths within the file budget")
        if not selected.issubset(tree.files):
            raise ValueError("Scoped assessment paths must be enumerated regular files")
    candidates, skipped, ignored_sensitive, truncated, has_tests = _inventory(
        root, tree, selected_paths=selected)
    general = scan(root, include_paths=set(candidates), enumeration=tree, reader=reader)
    database = scan_database(root, enumeration=tree, reader=reader,
                             include_paths=selected)
    architecture, arch_skipped, generated_size_excluded = _architecture(
        root, candidates, has_tests=has_tests or selected is not None,
        inventory_truncated=truncated, reader=reader)
    findings = [
        _finding("audit", item["rule"], item["severity"], "security",
                 item["path"], item["line"], item["message"])
        for item in general["findings"]
    ]
    findings.extend(
        _finding("db_guard", item["rule"], item["severity"], item["category"],
                 item["path"], item["line"], item["message"])
        for item in database["findings"])
    findings.extend(architecture)
    packages = analyze_packages(root, tree.files, reader=reader)
    for issue in packages['issues']:
        finding = _finding('architecture', issue['rule'], 'medium', 'quality',
                           issue['path'], 1, GUIDANCE[issue['rule']][0])
        finding['related_paths'] = issue['related_paths']
        findings.append(finding)
    structure = analyze_structure(root, candidates, reader=reader)
    for issue in structure['issues']:
        finding = _finding('architecture', issue['rule'], 'low', 'architecture',
                           issue['path'], issue['line'], GUIDANCE[issue['rule']][0])
        finding['related_paths'] = issue['related_paths']
        finding['metrics'] = issue['metrics']
        findings.append(finding)
    # Whole-project checks run once, on the unscoped assessment, so that batch
    # limits cannot hide a tracked environment file or an ENABLE statement.
    env_exposure = {"private_env_files": ignored_sensitive, "git_index": "NOT_CHECKED",
                    "tracked_files": 0, "tracked_files_with_public_names_only": 0,
                    "values_read": False, "truncated": False, "findings": []}
    rls_coverage = {"status": "NOT_CHECKED_IN_SCOPED_RUN", "findings": []}
    if selected is None:
        env_exposure = scan_env_exposure(root, tree.files)
        findings.extend(
            _finding("audit", item["rule"], item["severity"], "security",
                     item["path"], item["line"], item["message"])
            for item in env_exposure["findings"])
        rls_coverage = scan_rls_coverage(root, tree.files, reader=reader)
        findings.extend(
            _finding("db_guard", item["rule"], item["severity"], item["category"],
                     item["path"], item["line"], item["message"])
            for item in rls_coverage["findings"])
    quality = {"status": "NOT_CHECKED_IN_SCOPED_RUN", "findings": []}
    architecture_map = None
    if selected is None:
        corpus = Corpus(root, tree.files)
        quality = scan_quality(corpus)
        architecture_map = build_map(corpus)
        for item in quality["findings"]:
            finding = _finding(item["source"], item["rule"], item["severity"], item["category"],
                               item["path"], item["line"], item["message"])
            for key in ("related_paths", "metrics"):
                if key in item:
                    finding[key] = item[key]
            findings.append(finding)
    suppression_state = load_suppressions(root)
    detected = len(findings)
    findings, suppressed = apply_suppressions(findings, suppression_state)
    findings.sort(key=lambda x: (SEVERITY_ORDER.get(x["severity"], 9),
                                 x["context"] == "test_source",
                                 x["category"], x["path"], x["line"], x["rule"], x["id"]))

    recommendations = []
    for item in findings:
        why, action, acceptance = GUIDANCE.get(item["rule"], DEFAULT_GUIDANCE)
        recommendations.append({
            "finding_id": item["id"],
            "priority": "P1_REVIEW" if item["severity"] in ("critical", "high") else
                        "P2_REVIEW" if item["severity"] == "medium" else "P3_REVIEW",
            "why": why, "action": action, "acceptance": acceptance,
            "review_note": (
                "This is test source; verify whether the match is a synthetic fixture. "
                "A genuine secret committed in tests remains a high-priority risk."
                if item["context"] == "test_source" else
                "Review applicability in the deployed application and intended access scope."
            ),
            "validation": "Validate with targeted tests or authorized read-only checks; not executed.",
            "rollback": "Revert only an eventual separately approved code change.",
            "status": "PROPOSED_NOT_APPLIED",
        })

    incomplete = (bool(packages['incomplete']) or bool(structure['incomplete']) or truncated or skipped > 0 or arch_skipped > 0 or
                  general["truncated"] or general["files_skipped"] > 0 or
                  database["status"] == "INCOMPLETE" or rls_coverage["status"] == "INCOMPLETE"
                  or env_exposure["truncated"])
    status = "INCOMPLETE" if incomplete else "REVIEW_REQUIRED" if findings else "NO_FINDINGS"
    return {
        "schema_version": 1, "mode": "static_read_only", "status": status,
        "target": str(root), "stack": general["stack"], "processing": reader.metrics(),
        "coverage": {
            "scope": "selected_local_files" if selected is not None else "bounded_local_tree",
            "selected_files": len(selected) if selected is not None else None,
            "enumeration": tree.coverage(), "status": "INCOMPLETE" if incomplete else "BOUNDED_COMPLETE",
            "candidate_files": len(candidates), "general_files_scanned": general["files_scanned"],
            "general_files_skipped": general["files_skipped"],
            "architecture_files_skipped": arch_skipped,
            "structure_files_incomplete": len(structure["incomplete"]),
            "package_files_incomplete": len(packages["incomplete"]),
            "generated_types_excluded_from_size_rule": generated_size_excluded,
            "inventory_files_skipped": skipped, "sensitive_env_files_excluded": ignored_sensitive,
            "db_files_scanned": database["files_scanned"],
            "db_files_skipped": database["files_skipped"],
            "truncated": truncated or general["truncated"] or database["truncated"],
            "db_findings_truncated": database["findings_truncated"],
            "env_exposure": {k: v for k, v in env_exposure.items() if k != "findings"},
            "rls_coverage": {k: v for k, v in rls_coverage.items() if k != "findings"},
            "languages": language_coverage(tree.files),
            "quality": {k: v for k, v in quality.items() if k not in ("findings", "limitations")},
        },
        "database_signals": database["database_signals"], "structure": structure, "packages": packages,
        "summary": {
            "application_source_findings": sum(
                x["context"] == "application_source" for x in findings),
            "test_source_findings": sum(
                x["context"] == "test_source" for x in findings),
            "detected_before_suppression": detected,
            "suppressed_findings": len(suppressed),
        },
        "findings": findings, "recommendations": recommendations,
        "suppressed": suppressed,
        **({"architecture_map": architecture_map} if architecture_map is not None else {}),
        "suppressions": {
            "file": suppression_state["file"], "status": suppression_state["status"],
            "valid_entries": len(suppression_state["entries"]),
            "invalid_entries": suppression_state["invalid_entries"],
            "note": "Suppressed findings are project-declared exceptions; they are listed, not verified.",
        },
        "verification": {
            "tests": {"status": "NOT_RUN", "reason": "Assessment never executes project tests."},
            "live_database": database["verification"],
            "runtime": {"status": "NOT_VERIFIED", "reason": "No application or network execution."},
        },
        "limitations": [
            "Static bounded heuristics only; findings are suspected, not proven vulnerabilities.",
            "NO_FINDINGS is not a security certification or a claim of full coverage.",
            "Only recognized files within the bounded scan were inspected; skipped/truncated work is incomplete.",
            "Test-code findings stay visible and are never automatically dismissed as fake secrets.",
            "Only a justified entry in .hybrid-ignore.json moves a finding to the suppressed list; it stays reported.",
            "Private .env values are never read. A .env outside Git is not opened; of one that Git tracks, only variable names are read.",
            "Missing row-level security is inferred from Supabase SQL sources, not from the live database.",
            "Hygiene and performance indicators match text; an unreferenced file may still be used at run time.",
            "Performance indicators are opportunities to measure; nothing was timed or profiled.",
            "Generated Supabase types can be exempted from the size heuristic, not other security rules.",
            "Secrets and matched source code excerpts are never included in the report.",
            "No real .env file, production database, network API, application script or test is accessed.",
            "Recommendations require a capable authorized agent and separate review before implementation.",
        ],
    }


def assessment_markdown(report: dict) -> str:
    """Render a compact human-readable summary without source snippets."""
    lines = [
        "# Hybrid Engine — Project Assessment", "",
        f"- Status: **{report['status']}**",
        f"- Coverage: **{report['coverage']['status']}**",
        f"- Stack signals: {', '.join(report['stack']) or 'none'}",
        f"- Findings: {len(report['findings'])}",
        f"- Application-source findings: {report['summary']['application_source_findings']}",
        f"- Test-source findings: {report['summary']['test_source_findings']}",
        "- Project tests: **NOT_RUN**", "",
        "## Review findings", "",
    ]
    for item, advice in zip(report["findings"], report["recommendations"]):
        safe_path = markdown_text(item["path"])
        lines.extend([
            f"### {item['rule']} — {advice['priority']}",
            f"- Location: {safe_path}:{item['line']}",
            f"- Confidence: **{item['confidence']}** ({item['source']})",
            f"- Context: {item['context']}",
            f"- Review: {advice['review_note']}",
            f"- Action: {advice['action']}",
            f"- Acceptance: {advice['acceptance']}", "",
        ])
    if not report["findings"]:
        lines.append("No findings from the implemented rules; this is not proof of safety.")
    lines.extend(["", "## Limitations", ""])
    lines.extend(f"- {limitation}" for limitation in report["limitations"])
    return "\n".join(lines) + "\n"


def markdown_text(value: str) -> str:
    """Render untrusted metadata as text, never HTML or Markdown directives."""
    value = " ".join(value.split())
    value = html.escape(value, quote=True)
    for character in "\\`*_{}[]()#+-.!|":
        value = value.replace(character, "\\" + character)
    return value
