"""Read-only repository inventory and conservative static security indicators."""
from __future__ import annotations

import base64
import binascii
import re
from pathlib import Path

from .source_io import read_source
from .enumeration import Enumeration, enumerate_tree

SKIP_DIRS = {
    ".git", ".hg", ".svn", ".venv", "venv", "node_modules", "dist", "build",
    ".next", ".nuxt", ".hybrid", ".hybrid-guardian", "__pycache__", ".pytest_cache", ".turbo", "coverage", ".cache", "vendor", "target"
}
# Languages read only for credentials and the few cross-language patterns: no
# structure, hygiene, performance or language-specific security rule covers them.
LIMITED_LANGUAGES = {
    ".php": "PHP", ".rb": "Ruby", ".java": "Java", ".kt": "Kotlin", ".kts": "Kotlin", ".cs": "C#",
    ".dart": "Dart", ".swift": "Swift", ".go": "Go", ".rs": "Rust", ".c": "C/C++", ".h": "C/C++",
    ".cc": "C/C++", ".cpp": "C/C++", ".hpp": "C/C++", ".scala": "Scala", ".ex": "Elixir", ".exs": "Elixir",
}
CODE_JS = frozenset({".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".mts", ".cts", ".vue", ".svelte", ".astro"})
CODE_PY = frozenset({".py"})
CODE_ANY = CODE_JS | CODE_PY | frozenset(LIMITED_LANGUAGES) | {".sh", ".yml", ".yaml"}
SCANNABLE = CODE_ANY | {".json", ".env", ".sql"}
EXTRA_NAMES = {".env", ".env.local", ".env.production", "Dockerfile"}
MAX_BYTES = 256 * 1024
MAX_FILES = 3000
MAX_FINDINGS = 2000
# Machine-written dependency pins: large, never hand-edited, and not a place the rules look.
LOCKFILES = frozenset({"package-lock.json", "npm-shrinkwrap.json", "yarn.lock", "pnpm-lock.yaml", "bun.lock",
                       "bun.lockb", "poetry.lock", "uv.lock", "Pipfile.lock", "composer.lock", "Cargo.lock",
                       "Gemfile.lock", "go.sum"})
MAX_LINE_CHARS = 2000

PLACEHOLDER = re.compile(
    r"(?i)(?:example|exemplo|placeholder|changeme|change[-_]me|your[-_a-z]*|seu[-_a-z]*|sua[-_a-z]*|"
    r"dummy|sample|xxxx|\*\*\*|<[^>]*>|\$\{|\{\{|%s|process\.env|os\.environ|import\.meta)")
LOCAL_HOST = re.compile(r"@(?:localhost|127\.0\.0\.1|0\.0\.0\.0|\[?::1\]?|db|postgres|mysql|mongo|redis|host\.docker\.internal)(?=[:/?]|$)", re.IGNORECASE)
WEAK_LOCAL_PASSWORDS = frozenset({"postgres", "password", "pass", "root", "admin", "secret", "test", "dev", "user", "mysql", "example"})


def _service_role_jwt(match: re.Match) -> bool:
    """Decode only the unsigned JWT payload to classify its declared role.

    Public ``anon`` keys are expected in client code and are not reported.
    Nothing from the token is returned or stored.
    """
    payload = match.group(1)
    try:
        decoded = base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4))
    except (ValueError, binascii.Error):
        return False
    compact = decoded.replace(b" ", b"")
    return b'"role":"service_role"' in compact or b'"role":"supabase_admin"' in compact


def _real_database_url(match: re.Match) -> bool:
    password = match.group("password")
    if PLACEHOLDER.search(match.group(0)) or password.lower() in WEAK_LOCAL_PASSWORDS:
        return False
    return not LOCAL_HOST.search(match.group(0) + "/")


def _real_credential_literal(match: re.Match) -> bool:
    value = match.group("value")
    if PLACEHOLDER.search(value) or " " in value:
        return False
    return (any(c.isdigit() for c in value) and any(c.isalpha() for c in value)
            and len(set(value)) >= 6)


# Exact patterns only; anything flagged is a lead to validate, not a confirmed vulnerability.
# Each entry: rule, severity, pattern, allowed suffixes (None = any), optional validator.
PATTERNS = (
    ("PRIVATE_KEY", "critical", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA |PGP )?PRIVATE KEY(?: BLOCK)?-----"), None, None),
    ("SUPABASE_SECRET", "critical", re.compile(r"\bsb_secret_[A-Za-z0-9_-]{10,}\b"), None, None),
    ("SUPABASE_SERVICE_ROLE_JWT", "critical",
     re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.(eyJ[A-Za-z0-9_-]{16,})\.[A-Za-z0-9_-]{16,}"), None, _service_role_jwt),
    ("GITHUB_TOKEN", "critical", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9_]{30,}|github_pat_[A-Za-z0-9_]{40,})\b"), None, None),
    ("STRIPE_SECRET_KEY", "critical", re.compile(r"\b(?:sk|rk)_live_[A-Za-z0-9]{20,}\b"), None, None),
    ("STRIPE_WEBHOOK_SECRET", "high", re.compile(r"\bwhsec_[A-Za-z0-9]{24,}\b"), None, None),
    ("ANTHROPIC_API_KEY", "critical", re.compile(r"\bsk-ant-[A-Za-z0-9_-]{24,}"), None, None),
    ("OPENAI_API_KEY", "critical", re.compile(r"\bsk-(?!ant-)(?:proj-|svcacct-|admin-)?[A-Za-z0-9_-]{32,}"), None, None),
    ("SLACK_TOKEN", "critical", re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{20,}"), None, None),
    ("RESEND_API_KEY", "high", re.compile(r"\bre_[A-Za-z0-9]{6,12}_[A-Za-z0-9]{16,}\b"), None, None),
    ("SENDGRID_API_KEY", "high", re.compile(r"\bSG\.[A-Za-z0-9_-]{16,}\.[A-Za-z0-9_-]{16,}"), None, None),
    ("GOOGLE_API_KEY", "high", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b"), None, None),
    ("AWS_ACCESS_KEY", "high", re.compile(r"\bAKIA[0-9A-Z]{16}\b"), None, None),
    ("DATABASE_URL_WITH_PASSWORD", "high",
     re.compile(r"\b(?:postgres(?:ql)?|mysql|mariadb|mongodb(?:\+srv)?|redis|rediss|amqps?)://"
                r"[^\s:@/'\"`]+:(?P<password>[^\s@'\"`]{3,})@[^\s'\"`]+"), None, _real_database_url),
    ("HARDCODED_CREDENTIAL", "medium",
     re.compile(r"(?i)\b(?:password|passwd|senha|secret|api[_-]?key|access[_-]?token|auth[_-]?token|client[_-]?secret)\b"
                r"\s*[:=]\s*[\"'](?P<value>[^\"'\s]{10,120})[\"']"), CODE_ANY, _real_credential_literal),
    ("SQL_STRING_BUILDING", "high",
     re.compile(r"(?i)(?:\"(?:select|insert\s+into|update|delete\s+from)\s[^\"]*\"\s*(?:\+|%\s*[\w(]|\.format\()"
                r"|'(?:select|insert\s+into|update|delete\s+from)\s[^']*'\s*(?:\+|%\s*[\w(]|\.format\()"
                r"|`(?:select|insert\s+into|update|delete\s+from)\s[^`]*\$\{"
                r"|\bf[\"'](?:select|insert\s+into|update|delete\s+from)\s[^\"']*\{)"), CODE_PY | CODE_JS, None),
    ("JS_EVAL", "medium", re.compile(r"\beval\s*\("), CODE_JS, None),
    ("REACT_HTML_INJECTION", "medium", re.compile(r"\bdangerouslySetInnerHTML\b"), {".jsx", ".tsx"}, None),
    ("DOM_HTML_INJECTION", "medium", re.compile(r"\.(?:innerHTML|outerHTML)\s*\+?=(?!=)|\bdocument\.write\s*\("), CODE_JS, None),
    ("PY_SHELL_TRUE", "medium", re.compile(r"\bshell\s*=\s*True\b|\bos\.system\s*\("), CODE_PY, None),
    ("PY_UNSAFE_DESERIALIZE", "medium",
     re.compile(r"\bpickle\.loads?\s*\(|\byaml\.load\s*\((?![^)]*Loader)|\bmarshal\.loads?\s*\("), CODE_PY, None),
    ("PY_DYNAMIC_EXEC", "medium", re.compile(r"(?<![\w.])(?:eval|exec)\s*\("), CODE_PY, None),
    ("TLS_VERIFY_DISABLED", "medium",
     re.compile(r"\bverify\s*=\s*False\b|\brejectUnauthorized\s*:\s*false\b|NODE_TLS_REJECT_UNAUTHORIZED\s*[=:]\s*[\"']?0"),
     CODE_ANY, None),
    ("CORS_WILDCARD", "low",
     re.compile(r"(?i)access-control-allow-origin[\"']?\s*[:,]\s*[\"']\*[\"']|\borigin\s*:\s*[\"']\*[\"']"), CODE_ANY, None),
)
MESSAGES = {
    "REACT_HTML_INJECTION": ("HTML rendering sink observed; trace the HTML source and sanitizer. "
                             "Static or sanitized HTML may be intentional; exploitability is not verified."),
    "DOM_HTML_INJECTION": "Direct DOM HTML assignment observed; trace whether the value can contain untrusted input.",
    "SQL_STRING_BUILDING": "SQL text appears to be built with string interpolation; verify whether inputs are parameterized.",
    "HARDCODED_CREDENTIAL": "A credential-like literal is assigned in source; original value intentionally omitted.",
    "DATABASE_URL_WITH_PASSWORD": "A database URL appears to embed a password; original value intentionally omitted.",
    "PY_SHELL_TRUE": "A shell command execution was observed; verify that no untrusted input reaches the command.",
    "PY_UNSAFE_DESERIALIZE": "Unsafe deserialization API observed; verify that the input is trusted.",
    "PY_DYNAMIC_EXEC": "Dynamic code execution observed; verify the provenance of the evaluated input.",
    "TLS_VERIFY_DISABLED": "TLS certificate verification appears disabled; verify that this never applies in production.",
    "CORS_WILDCARD": "Wildcard CORS origin observed; verify that no credentialed or private endpoint uses it.",
}
DEFAULT_MESSAGE = "Potential issue: review this location; original value intentionally omitted."


def language_coverage(files: list[str]) -> dict:
    """Count code files covered by the full rule set and those read only for credentials."""
    analyzed = 0
    limited: dict[str, int] = {}
    for relative in files:
        suffix = Path(relative).suffix.lower()
        if suffix in LIMITED_LANGUAGES:
            name = LIMITED_LANGUAGES[suffix]
            limited[name] = limited.get(name, 0) + 1
        elif suffix in CODE_JS or suffix in CODE_PY or suffix == ".sql":
            analyzed += 1
    return {"analyzed_files": analyzed,
            "limited": dict(sorted(limited.items(), key=lambda item: (-item[1], item[0])))}


def detect_stack(root: Path) -> list[str]:
    signals = {
        "Node.js": ("package.json",),
        "TypeScript": ("tsconfig.json",),
        "Python": ("pyproject.toml", "requirements.txt", "setup.py"),
        "Supabase": ("supabase/config.toml",),
        "Next.js": ("next.config.js", "next.config.mjs", "next.config.ts"),
        "Vite": ("vite.config.ts", "vite.config.js"),
        "Docker": ("Dockerfile", "docker-compose.yml", "compose.yml"),
    }
    return [name for name, paths in signals.items() if any((root / path).exists() for path in paths)]


def scan(root: Path, *, include_paths: set[str] | None = None,
         enumeration: Enumeration | None = None, reader=None) -> dict:
    reader = reader or read_source
    root = root.resolve(strict=True)
    if not root.is_dir():
        raise ValueError("Target must be a directory")
    findings: list[dict] = []
    scanned = 0
    skipped = 0
    truncated = False

    tree = enumeration if enumeration is not None else enumerate_tree(root, SKIP_DIRS)
    for relative in tree.files:
        path = root / relative
        filename = path.name
        relative = path.relative_to(root).as_posix()
        if path.is_symlink():
            skipped += 1  # A regular inventory entry changed before reading.
            continue
        if include_paths is not None:
            if relative not in include_paths:
                continue
        elif path.suffix.lower() not in SCANNABLE and filename not in EXTRA_NAMES:
            continue
        if scanned >= MAX_FILES:
            truncated = True
            break
        try:
            if path.stat().st_size > MAX_BYTES:
                skipped += 1
                continue
            raw = reader(root, relative, MAX_BYTES)
            if b"\x00" in raw:
                skipped += 1
                continue
            source = raw.decode("utf-8")
        except (OSError, UnicodeDecodeError):
            skipped += 1
            continue
        scanned += 1
        relative = path.relative_to(root).as_posix()
        for lineno, line in enumerate(source.splitlines(), 1):
            for key, severity, pattern, allowed, validator in PATTERNS:
                if allowed is not None and path.suffix.lower() not in allowed:
                    continue
                if len(line) > MAX_LINE_CHARS and validator is None and allowed is not None:
                    continue  # Minified bundles: keep exact credential patterns only.
                match = pattern.search(line)
                if match and validator is not None:
                    # A line can hold several candidates; accept the first that validates.
                    match = next((m for m in pattern.finditer(line) if validator(m)), None)
                if match:
                    if len(findings) >= MAX_FINDINGS:
                        truncated = True
                        break
                    findings.append({
                        "rule": key, "severity": severity, "path": relative, "line": lineno,
                        "confidence": "suspected",
                        "message": MESSAGES.get(key, DEFAULT_MESSAGE),
                    })
            if truncated:
                break
        if truncated:
            break
    skipped += tree.errors + tree.special_files_excluded
    truncated = truncated or tree.truncated
    return {
        "target": str(root),
        "stack": detect_stack(root),
        "files_scanned": scanned,
        "files_skipped": skipped, "enumeration": tree.coverage(),
        "truncated": truncated,
        "findings": findings,
        "limitations": [
            "Heuristic static scan only; results may be false positives or false negatives.",
            "Does not validate RLS, authentication, application behavior, dependencies, or production security.",
            "Findings are not confirmed vulnerabilities; no secrets are included in output.",
        ],
    }
