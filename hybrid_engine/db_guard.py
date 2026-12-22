"""Conservative offline database checks: no DB connections and no source execution."""
from __future__ import annotations

import re
from pathlib import Path

from .audit import LOCKFILES
from .source_io import read_source
from .enumeration import Enumeration, enumerate_tree

SKIP_DIRS = frozenset({
    ".git", ".hg", ".svn", ".venv", "venv", "node_modules", "dist", "build",
    ".next", ".nuxt", ".hybrid", ".hybrid-guardian", "__pycache__", ".pytest_cache", ".turbo",
    "coverage", ".cache", "vendor", "target",
})
SCAN_EXT = frozenset({".py", ".js", ".jsx", ".ts", ".tsx", ".sql", ".prisma", ".rules", ".json", ".toml", ".yml", ".yaml"})
CONFIG_NAMES = frozenset({"requirements.txt", "alembic.ini", "database.yml", "firestore.rules", "pyproject.toml", "package.json"})
MAX_FILES = 250
MAX_BYTES = 256 * 1024
MAX_FINDINGS = 500

PUBLIC_PRIVILEGED = re.compile(
    r"\b(?:VITE_|NEXT_PUBLIC_|EXPO_PUBLIC_)[A-Z0-9_]*(?:SERVICE_ROLE|DATABASE_URL|DB_PASSWORD|PRIVATE_KEY|SECRET_KEY)[A-Z0-9_]*\b",
    re.IGNORECASE,
)
OPEN_FIREBASE = re.compile(r"\ballow\s+(?:read|write|create|update|delete)(?:\s*,\s*(?:read|write|create|update|delete))*\s*:\s*if\s+true\s*;", re.IGNORECASE)
RLS_DISABLED = re.compile(r"\bALTER\s+TABLE\b[^;\n]*\bDISABLE\s+ROW\s+LEVEL\s+SECURITY\b", re.IGNORECASE)
OPEN_POLICY = re.compile(r"\bCREATE\s+POLICY\b(?:(?!;).){0,1500}?\b(?:USING|WITH\s+CHECK)\s*\(\s*true\s*\)", re.IGNORECASE | re.DOTALL)
MONEY_FLOAT_SQL = re.compile(r"\b(?:amount|balance|total|price|cost|valor|saldo|preco|pre[cç]o)\w*\b\s+(?:REAL|FLOAT\d*|DOUBLE\s+PRECISION)\b", re.IGNORECASE)
MONEY_FLOAT_PRISMA = re.compile(r"^\s*(?:amount|balance|total|price|cost|valor|saldo|preco)\w*\s+Float\b", re.IGNORECASE)
TIMESTAMP_NO_TZ = re.compile(r"\b(?:created_at|updated_at|paid_at|expires_at|data_criacao|data_pagamento)\b\s+TIMESTAMP\b(?!\s+WITH\s+TIME\s+ZONE)", re.IGNORECASE)
DESTRUCTIVE = re.compile(r"\b(?:DROP\s+TABLE|TRUNCATE\s+(?:TABLE\s+)?|ALTER\s+TABLE\b[^;\n]*\bDROP\s+COLUMN)\b", re.IGNORECASE)
HIGH_OFFSET = re.compile(r"\bOFFSET\s+(\d+)\b", re.IGNORECASE)
DEPENDENCIES = re.compile(r'@supabase/supabase-js|drizzle-orm|prisma|sqlalchemy|psycopg|pymongo|mongoose|firebase|"(?:pg|mysql2)"', re.IGNORECASE)

CREATE_TABLE = re.compile(
    r"\bCREATE\s+(?:UNLOGGED\s+)?TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?((?:\"[^\"]+\"|[\w$]+)(?:\s*\.\s*(?:\"[^\"]+\"|[\w$]+))?)",
    re.IGNORECASE)
ENABLE_RLS = re.compile(
    r"\bALTER\s+TABLE\s+(?:IF\s+EXISTS\s+)?(?:ONLY\s+)?((?:\"[^\"]+\"|[\w$]+)(?:\s*\.\s*(?:\"[^\"]+\"|[\w$]+))?)"
    r"\s+(?:ENABLE|FORCE)\s+ROW\s+LEVEL\s+SECURITY\b", re.IGNORECASE)
DROP_TABLE = re.compile(
    r"\bDROP\s+TABLE\s+(?:IF\s+EXISTS\s+)?((?:\"[^\"]+\"|[\w$]+)(?:\s*\.\s*(?:\"[^\"]+\"|[\w$]+))?)", re.IGNORECASE)
# RLS enabled from PL/pgSQL (EXECUTE format('ALTER TABLE public.%I ENABLE ...', name)).
DYNAMIC_RLS = re.compile(r"ALTER\s+TABLE\s+[^;]{0,120}?%[Is][^;]{0,120}?(?:ENABLE|FORCE)\s+ROW\s+LEVEL\s+SECURITY",
                         re.IGNORECASE)
CATALOG_LOOP = re.compile(r"\bpg_tables\b|\binformation_schema\s*\.\s*tables\b|\bpg_class\b", re.IGNORECASE)
SQL_STRING_NAME = re.compile(r"'([A-Za-z_][\w$]{0,62})'")
SQL_BLOCK_COMMENT = re.compile(r"/\*.*?\*/", re.DOTALL)
MAX_SQL_FILES = 2000
MAX_SQL_TOTAL_BYTES = 32 * 1024 * 1024

CATEGORIES = ("security", "backup", "cost", "transactions", "modeling", "migrations", "performance")
VERIFY_LIVE = {
    "security": "RLS, GRANT, network exposure and effective client permissions require authorized live checks.",
    "backup": "Backup existence, retention, and successful restoration cannot be proven from source files.",
    "cost": "Usage-based billing, real query frequency, and budget enforcement require provider metrics.",
    "transactions": "Multi-write atomicity needs application-specific review and failure-injection tests.",
    "modeling": "Actual schema constraints and existing data consistency require database inspection.",
    "migrations": "Schema drift between migrations and live database cannot be checked offline.",
    "performance": "Indexes and performance need real query workload and safe query plans.",
}


def _candidate(path: Path) -> bool:
    name = path.name
    # Local env files can hold live secrets. Scan example/template names only.
    if name.startswith(".env"):
        return name.endswith((".example", ".sample", ".template"))
    return path.suffix.lower() in SCAN_EXT or name in CONFIG_NAMES


def _signal(path: str, content: str) -> set[str]:
    low = path.lower()
    found = set()
    if low.startswith("supabase/") or "/supabase/" in low:
        found.add("supabase")
    if "/prisma/" in "/" + low or low.endswith(".prisma"):
        found.add("prisma")
    if "drizzle" in low:
        found.add("drizzle")
    if low.endswith(("firestore.rules", "firebase.json")):
        found.add("firebase")
    if low.endswith(".sql") or "migration" in low or low in ("alembic.ini", "database.yml"):
        found.add("sql-or-migrations")
    if low.endswith(("package.json", "pyproject.toml", "requirements.txt")) and DEPENDENCIES.search(content):
        found.add("database-dependency")
    return found


def scan_database(root: Path, *, enumeration: Enumeration | None = None, reader=None,
                  include_paths: set[str] | None = None) -> dict:
    """Inspect bounded text files only. Never run SQL or contact a database."""
    reader = reader or read_source
    root = Path(root).expanduser().resolve(strict=True)
    if not root.is_dir():
        raise ValueError("Target must be a directory")
    findings = []
    signals = set()
    scanned = skipped = 0
    truncated = False
    findings_truncated = False
    tree = enumeration if enumeration is not None else enumerate_tree(root, SKIP_DIRS)
    for relative in tree.files:
        if include_paths is not None and relative not in include_paths:
            continue
        path = root / relative
        name = path.name
        if path.is_symlink():
            skipped += 1  # A regular inventory entry changed before reading.
            continue
        if not _candidate(path) or name in LOCKFILES:
            continue
        if scanned >= MAX_FILES:
            truncated = True
            break
        try:
            if path.stat().st_size > MAX_BYTES:
                skipped += 1
                continue
            data = reader(root, path.relative_to(root).as_posix(), MAX_BYTES)
            if b"\x00" in data:
                skipped += 1
                continue
            content = data.decode("utf-8")
        except (OSError, UnicodeDecodeError):
            skipped += 1
            continue
        scanned += 1
        rel = path.relative_to(root).as_posix()
        signals.update(_signal(rel, content))
        if name.startswith(".env"):
            # Inspect example variable names only, never values.
            content = "\n".join(line.split("=", 1)[0] for line in content.splitlines())
        sql = path.suffix.lower() == ".sql"
        firebase = name == "firestore.rules" or path.suffix.lower() == ".rules"
        for line_number, line in enumerate(content.splitlines(), 1):
            stripped = line.strip()
            if not stripped or stripped.startswith(("#", "//", "--", "*")):
                continue
            code = line.split("--", 1)[0] if sql else line

            def add(rule: str, category: str, severity: str, message: str):
                nonlocal findings_truncated
                if len(findings) >= MAX_FINDINGS:
                    findings_truncated = True
                    return
                findings.append({
                    "rule": rule, "category": category, "severity": severity,
                    "confidence": "suspected", "path": rel, "line": line_number,
                    "message": message,
                })

            if PUBLIC_PRIVILEGED.search(code):
                add("PUBLIC_PRIVILEGED_CONFIG", "security", "high", "Privileged database credential name appears under a public client-side variable prefix; verify actual exposure and rotate if disclosed.")
            if firebase and OPEN_FIREBASE.search(code):
                add("FIREBASE_OPEN_RULE", "security", "high", "Firestore rule appears to allow unrestricted access; review effective rules and authentication.")
            if sql and RLS_DISABLED.search(code):
                add("RLS_DISABLED", "security", "high", "SQL appears to disable row-level security; review applicability, roles, GRANTs and effective policies.")
            if (sql and MONEY_FLOAT_SQL.search(code)) or (path.suffix.lower() == ".prisma" and MONEY_FLOAT_PRISMA.search(code)):
                add("MONEY_FLOAT", "modeling", "medium", "Monetary field appears to use floating point; check whether NUMERIC or integer minor units are appropriate.")
            if sql and TIMESTAMP_NO_TZ.search(code):
                add("TIMESTAMP_NO_TZ", "modeling", "low", "Event timestamp appears to omit timezone; check intended semantics.")
            if sql and "migration" in rel.lower() and DESTRUCTIVE.search(code):
                add("DESTRUCTIVE_MIGRATION", "migrations", "high", "Migration contains potentially destructive SQL; require backup, rollback review and explicit approval.")
            if sql:
                match = HIGH_OFFSET.search(code)
                offset = (match.group(1).lstrip("0") or "0") if match else "0"
                if len(offset) > 3 or (len(offset) == 3 and offset >= "500"):
                    add("HIGH_OFFSET", "performance", "low", "Large fixed OFFSET may degrade pagination; confirm query usage and consider cursor pagination.")
        if sql:
            # Policy clauses are often split across lines; strip SQL line comments.
            uncommented = "\n".join(line.split("--", 1)[0] for line in content.splitlines())
            for match in OPEN_POLICY.finditer(uncommented):
                if len(findings) >= MAX_FINDINGS:
                    findings_truncated = True
                    break
                findings.append({
                    "rule": "PERMISSIVE_SQL_POLICY", "category": "security", "severity": "high",
                    "confidence": "suspected", "path": rel,
                    "line": uncommented.count("\n", 0, match.start()) + 1,
                    "message": "SQL policy appears to allow all rows for a policy operation; review roles, GRANTs and intended access.",
                })
        if findings_truncated:
            break
    skipped += tree.errors + tree.special_files_excluded
    truncated = truncated or tree.truncated
    priority = {area: pos for pos, area in enumerate(CATEGORIES)}
    findings.sort(key=lambda item: (priority[item["category"]], item["path"], item["line"], item["rule"]))
    return {
        "schema_version": 1, "mode": "static_read_only",
        "status": "INCOMPLETE" if truncated or skipped or findings_truncated else "DETECTED" if signals or findings else "NO_DATABASE_EVIDENCE",
        "database_signals": sorted(signals), "files_scanned": scanned,
        "files_skipped": skipped, "enumeration": tree.coverage(), "truncated": truncated, "findings_truncated": findings_truncated, "findings": findings,
        "verification": {category: {"status": "NOT_VERIFIED", "reason": VERIFY_LIVE[category]} for category in CATEGORIES},
        "limitations": [
            "Static heuristic signals are not confirmed vulnerabilities or a complete database audit.",
            "No connection, SQL, network probes, application code, or existing test scripts were executed.",
            "No live .env files, secrets, query results, or matched source excerpts appear in this report.",
            "Missing findings do not prove RLS, backups, costs, atomicity, schema or performance are safe.",
            f"At most {MAX_FILES} candidate files, {MAX_BYTES} bytes per file and {MAX_FINDINGS} findings are collected.",
        ],
    }


def _public_table(identifier: str) -> str | None:
    """Normalize a table name; only the exposed ``public`` schema is in scope."""
    parts = [part.strip().strip('"').lower() for part in identifier.split(".")]
    if len(parts) == 2:
        return parts[1] if parts[0] == "public" else None
    return parts[0]


def scan_rls_coverage(root: Path, files: list[str], *, reader=None) -> dict:
    """Find Supabase tables created without row-level security in any migration.

    Reads only ``.sql`` files under a ``supabase`` directory, across the whole
    inventory, so the result does not depend on per-batch file limits. It is a
    source-level indicator: the live database may differ from the migrations.
    """
    reader = reader or read_source
    sql_files = sorted(rel for rel in files if rel.lower().endswith(".sql")
                       and ("supabase/" in "/" + rel.lower()))
    result = {"sql_files_considered": len(sql_files), "sql_files_read": 0,
              "status": "NOT_APPLICABLE", "findings": []}
    if not sql_files:
        return result
    if len(sql_files) > MAX_SQL_FILES:
        result["status"] = "INCOMPLETE"
        return result
    created: dict[str, tuple[str, int]] = {}
    all_dynamic = False
    protected: set[str] = set()
    dropped: set[str] = set()
    total = 0
    for rel in sql_files:
        try:
            data = reader(root, rel, MAX_BYTES)
            total += len(data)
            if b"\x00" in data or total > MAX_SQL_TOTAL_BYTES:
                raise ValueError("unsupported SQL source")
            text = data.decode("utf-8")
        except (OSError, ValueError, UnicodeDecodeError):
            result["status"] = "INCOMPLETE"  # A missing ENABLE could be in the unread file.
            return result
        result["sql_files_read"] += 1
        # Blank out comments but keep line numbers stable.
        text = SQL_BLOCK_COMMENT.sub(lambda m: "\n" * m.group(0).count("\n"), text)
        text = "\n".join(line.split("--", 1)[0] for line in text.splitlines())
        for match in CREATE_TABLE.finditer(text):
            name = _public_table(match.group(1))
            if name:
                created.setdefault(name, (rel, text.count("\n", 0, match.start()) + 1))
                dropped.discard(name)
        for match in ENABLE_RLS.finditer(text):
            name = _public_table(match.group(1))
            if name:
                protected.add(name)
        if DYNAMIC_RLS.search(text):
            # The statement is built at run time. Tables named as string literals in the
            # same file are taken as its targets; a loop over the catalog covers them all.
            result["dynamic_enable_statements"] = result.get("dynamic_enable_statements", 0) + 1
            protected.update(name.lower() for name in SQL_STRING_NAME.findall(text))
            if CATALOG_LOOP.search(text):
                all_dynamic = True
        for match in DROP_TABLE.finditer(text):
            name = _public_table(match.group(1))
            if name:
                dropped.add(name)
    result["status"] = "CHECKED"
    result["tables_seen"] = len(created)
    if all_dynamic:
        result["note"] = "Row-level security is enabled by a loop over the catalog; individual tables were not matched."
        return result
    for name in sorted(created):
        if name in protected or name in dropped:
            continue
        rel, line = created[name]
        if len(result["findings"]) >= MAX_FINDINGS:
            result["status"] = "INCOMPLETE"
            break
        result["findings"].append({
            "rule": "TABLE_WITHOUT_RLS", "category": "security", "severity": "high",
            "confidence": "suspected", "path": rel, "line": line,
            "message": ("A table in the public schema is created without an ENABLE ROW LEVEL SECURITY "
                        "statement in any Supabase SQL file; verify the effective live policy."),
        })
    return result
