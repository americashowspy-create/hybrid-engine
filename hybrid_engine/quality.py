"""Static hygiene and performance indicators over one bounded read of the tree.

Nothing is executed, installed or resolved through a bundler. Every result is a
lead for review: "no other file refers to this" is a statement about the text
that was read, not proof that something is unused at run time. Findings that
depend on having seen every source file are withheld when the read is partial.
"""
from __future__ import annotations

import json
import posixpath
import re
from pathlib import Path, PurePosixPath
from urllib.parse import unquote

from .source_io import read_source, stat_size
from .structure import is_generated

JS_SUFFIXES = frozenset({".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".vue", ".svelte", ".astro"})
CODE_SUFFIXES = JS_SUFFIXES | {".py"}
TEXT_SUFFIXES = CODE_SUFFIXES | {
    ".css", ".scss", ".sass", ".less", ".html", ".htm", ".json", ".md", ".mdx", ".yml", ".yaml",
    ".toml", ".sql", ".webmanifest", ".xml", ".txt", ".cfg", ".ini", ".sh"}
IMAGE_SUFFIXES = frozenset({".png", ".jpg", ".jpeg", ".gif", ".webp", ".avif", ".svg", ".bmp", ".ico"})
MEDIA_SUFFIXES = frozenset({".mp3", ".mp4", ".webm", ".mov", ".wav", ".ogg", ".m4a"})
FONT_SUFFIXES = frozenset({".woff", ".woff2", ".ttf", ".otf", ".eot"})
ASSET_SUFFIXES = IMAGE_SUFFIXES | MEDIA_SUFFIXES | FONT_SUFFIXES | {".pdf"}
LOCKFILES = frozenset({"package-lock.json", "npm-shrinkwrap.json", "yarn.lock", "pnpm-lock.yaml",
                       "bun.lock", "poetry.lock", "uv.lock", "Pipfile.lock", "composer.lock"})
MAX_TEXT_FILES = 6000
MAX_TEXT_BYTES = 512 * 1024
MAX_TOTAL_BYTES = 64 * 1024 * 1024
MAX_FINDINGS_PER_RULE = 200
MIN_FILES_FOR_ORPHANS = 5

NON_SHIPPED_DIRS = frozenset({"docs", "doc", "test", "tests", "__tests__", "fixtures", "e2e", "cypress",
                              "playwright", ".github", ".storybook", "screenshots", "examples", "design"})
ENTRY_DIRS = frozenset({"tests", "test", "__tests__", "scripts", "bin", "tools", "migrations", "e2e",
                        "cypress", "playwright", ".storybook", ".github", "docs", "examples", "functions",
                        "netlify", "public", "static", "fixtures", "mocks", "__mocks__", "stories", "seeds"})
ENTRY_STEMS = frozenset({"index", "main", "app", "server", "cli", "manage", "setup", "conftest", "__init__",
                         "__main__", "wsgi", "asgi", "middleware", "instrumentation", "worker", "sw",
                         "service-worker", "gulpfile", "gruntfile", "bootstrap", "entry", "root", "handler"})
FILE_ROUTED = frozenset({"next", "astro", "nuxt", "@remix-run/react", "@remix-run/node", "@sveltejs/kit",
                         "gatsby", "vite-plugin-pages", "expo-router", "@react-router/dev", "@tanstack/react-start",
                         "@tanstack/router-plugin", "@solidjs/start"})
ROUTE_DIRS = frozenset({"pages", "app", "routes"})
IMPLICIT_DEPENDENCIES = frozenset({
    "sharp", "pg", "pg-hstore", "mysql2", "sqlite3", "better-sqlite3", "tslib", "core-js", "regenerator-runtime",
    "react-is", "encoding", "bufferutil", "utf-8-validate", "@swc/helpers", "typescript", "@babel/runtime",
    "react-dom", "server-only", "client-only", "dotenv", "tsx", "ts-node", "nodemon", "pino-pretty",
    # Frameworks reached through a compiler, a command or the JSX runtime rather than an import.
    "react", "vue", "svelte", "next", "nuxt", "astro", "@sveltejs/kit", "react-native", "expo", "gatsby",
    "@remix-run/react", "@remix-run/node", "solid-js", "preact"})
CONVENTIONAL_ASSETS = re.compile(
    r"(?i)^(?:favicon[\w.-]*|apple-touch-icon[\w.-]*|android-chrome[\w.-]*|mstile[\w.-]*|safari-pinned-tab\.svg|"
    r"robots\.txt|sitemap[\w.-]*|manifest[\w.-]*|browserconfig\.xml|og[-_]?image[\w.-]*|logo192\.png|logo512\.png|"
    r"placeholder\.svg|icon[-_]?\d*[\w.-]*\.(?:png|svg|ico))$")
HEAVY_LIBRARIES = ("lodash", "moment", "lucide-react", "@mui/icons-material", "@mui/material", "date-fns",
                   "rxjs", "antd", "@fortawesome/free-solid-svg-icons", "@fortawesome/free-brands-svg-icons",
                   "@tabler/icons-react", "react-icons", "firebase", "aws-sdk")

JS_SPECIFIER = re.compile(
    r"(?:\bfrom\s*|\bimport\s*\(?\s*|\brequire\s*\(\s*|\bnew\s+URL\s*\(\s*)([\"'`])([^\"'`\n]{1,300})\1")
CODE_PATH_STRING = re.compile(
    r"[\"'`]([^\"'`\n*?{}$ ]{1,300}\.(?:[cm]?[jt]sx?|py|vue|svelte|astro))[\"'`]")
CSS_REFERENCE = re.compile(r"@import\s+(?:url\()?\s*[\"']([^\"']{1,300})[\"']|@plugin\s+[\"']([^\"']{1,300})[\"']")
HTML_REFERENCE = re.compile(r"(?i)\b(?:src|href)\s*=\s*[\"']([^\"']{1,300})[\"']")
PY_FROM = re.compile(r"^[ \t]*from[ \t]+([.\w]+)[ \t]+import[ \t]+(\([^)]*\)|[^#\n]+)", re.MULTILINE)
PY_IMPORT = re.compile(r"^[ \t]*import[ \t]+([^#\n]+)", re.MULTILINE)
# Both patterns anchor on the short, rare part and the name is read backwards from
# there, so a long line without separators cannot cause quadratic matching.
ASSET_EXTENSION = re.compile(r"\.(?:" + "|".join(sorted(s[1:] for s in ASSET_SUFFIXES)) + r")\b", re.IGNORECASE)
NAME_BREAK = re.compile(r"[\s\"'`()<>=,;:/\\?#\[\]{}|]")
DYNAMIC_TAIL = re.compile(r"/(?:\$\{|[\"'`]\s*\+|\{\w|%s|<%)")
DIRECTORY_NAME = re.compile(r"[\w.@-]{1,120}$")
TEST_PATH = re.compile(r"(?:^|/)(?:tests?|__tests__|e2e|cypress)/|(?:^|/)test_[^/]+$|[._-](?:test|spec)\.[cm]?[jt]sx?$|_test\.py$")

LOOP_JS = re.compile(r"\bfor\s*(?:await\s*)?\(|\bwhile\s*\(|\.(?:map|forEach|flatMap|filter)\(\s*async\b")
BATCHED = re.compile(r"(?i)\+=\s*\d{2,}|chunk|batch|lote|\.slice\(|page|offset|\bof\s*\[|\bin\s*[\[(]")
LOOP_PY = re.compile(r"^\s*(?:async\s+)?(?:for\s+.+\s+in\s+.+|while\s+.+):\s*(?:#.*)?$")
QUERY_JS = re.compile(
    r"\bawait\b[^;\n]*?(?:\.from\(\s*[\"'`]\w+[\"'`]\s*\)|\.rpc\(|\bprisma\.\w+\.\w+\(|\.query\(|\.execute\(|"
    r"\.find(?:One|Many|Unique|First|ById)\w*\(|\.findAll\(|\.(?:getDoc|getDocs)\(|\bsql`)")
QUERY_PY = re.compile(
    r"\.execute(?:many)?\(|\.objects\.(?:get|filter|create|update_or_create|get_or_create)\(|"
    r"\bsession\.(?:query|execute|get|scalar|scalars)\(|\.fetch(?:one|all|row|val)\(|\.(?:table|from_)\(\s*[\"']\w+[\"']\s*\)")
SELECT_ALL = re.compile(r"\.select\(\s*[\"'`]\*[\"'`]\s*[,)]|[\"'`]\s*select\s+\*\s+from\b", re.IGNORECASE)
ROUTE_ELEMENT = re.compile(r"<Route\b|\bpath\s*:\s*[\"'`]/")
STATIC_IMPORT_LINE = re.compile(r"^\s*import\s+[^;\n]*?\bfrom\s*[\"'`]([^\"'`\n]+)[\"'`]", re.MULTILINE)
LAZY_MARK = re.compile(r"\blazy\s*\(|\bimport\s*\(|\bloadable\s*\(|\bdynamic\s*\(|defineAsyncComponent")

SQL_BLOCK_COMMENT = re.compile(r"/\*.*?\*/", re.DOTALL)
IDENT = r"(?:\"[^\"]+\"|[\w$]+)"
QUALIFIED = rf"({IDENT}(?:\s*\.\s*{IDENT})?)"
SQL_CREATE_TABLE = re.compile(rf"\bCREATE\s+(?:UNLOGGED\s+|TEMP(?:ORARY)?\s+)?TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?{QUALIFIED}\s*\(",
                              re.IGNORECASE)
SQL_CREATE_INDEX = re.compile(
    rf"\bCREATE\s+(?:UNIQUE\s+)?INDEX\s+(?:CONCURRENTLY\s+)?(?:IF\s+NOT\s+EXISTS\s+)?(?:{IDENT}\s+)?ON\s+(?:ONLY\s+)?"
    rf"{QUALIFIED}\s*(?:USING\s+\w+\s*)?\(\s*\(?\s*({IDENT})", re.IGNORECASE)
SQL_ALTER_FK = re.compile(
    rf"\bALTER\s+TABLE\s+(?:IF\s+EXISTS\s+)?(?:ONLY\s+)?{QUALIFIED}\s+ADD\s+(?:CONSTRAINT\s+{IDENT}\s+)?"
    rf"FOREIGN\s+KEY\s*\(\s*({IDENT})", re.IGNORECASE)
SQL_ALTER_COLUMN_FK = re.compile(
    rf"\bALTER\s+TABLE\s+(?:IF\s+EXISTS\s+)?(?:ONLY\s+)?{QUALIFIED}\s+ADD\s+(?:COLUMN\s+)?(?:IF\s+NOT\s+EXISTS\s+)?"
    rf"({IDENT})\s+[^;,]*?\bREFERENCES\b", re.IGNORECASE)
SQL_ALTER_KEY = re.compile(
    rf"\bALTER\s+TABLE\s+(?:IF\s+EXISTS\s+)?(?:ONLY\s+)?{QUALIFIED}\s+ADD\s+(?:CONSTRAINT\s+{IDENT}\s+)?"
    rf"(?:PRIMARY\s+KEY|UNIQUE)\s*\(\s*({IDENT})", re.IGNORECASE)
SQL_DROP_TABLE = re.compile(rf"\bDROP\s+TABLE\s+(?:IF\s+EXISTS\s+)?{QUALIFIED}", re.IGNORECASE)


def is_test_path(path: str) -> bool:
    return bool(TEST_PATH.search(path))


def _strip_extension(path: str) -> str:
    stem = path.rsplit(".", 1)[0] if "." in posixpath.basename(path) else path
    return stem[:-6] if stem.endswith("/index") else stem


class Corpus:
    """Texts and the reference graph of one bounded read; shared by all checks."""

    def __init__(self, root: Path, files: list[str], *, reader=None):
        reader = reader or read_source
        self.root = root
        self.files = list(files)
        self.known = set(files)
        self.texts: dict[str, str] = {}
        self.unread_code: list[str] = []
        self.complete = True
        total = 0
        wanted = sorted(f for f in files
                        if PurePosixPath(f).suffix.lower() in TEXT_SUFFIXES
                        and not posixpath.basename(f).startswith(".env")
                        and posixpath.basename(f) not in LOCKFILES
                        and not f.endswith((".min.js", ".min.css", ".map")))
        if len(wanted) > MAX_TEXT_FILES:
            self.complete = False
            wanted = wanted[:MAX_TEXT_FILES]
        for rel in wanted:
            is_code = PurePosixPath(rel).suffix.lower() in CODE_SUFFIXES
            try:
                data = reader(root, rel, MAX_TEXT_BYTES)
                total += len(data)
                if total > MAX_TOTAL_BYTES or b"\x00" in data:
                    raise ValueError("budget or binary")
                self.texts[rel] = data.decode("utf-8")
            except (OSError, ValueError, UnicodeDecodeError):
                if is_code:
                    self.unread_code.append(rel)
                    self.complete = False
                if total > MAX_TOTAL_BYTES:
                    self.complete = False
                    break
        self.code = sorted(f for f in self.texts if PurePosixPath(f).suffix.lower() in CODE_SUFFIXES)
        self.packages = self._packages()
        self.dependency_names = {name for package in self.packages.values()
                                 for group in ("dependencies", "devDependencies", "peerDependencies")
                                 for name in package.get(group, {})}
        self._index()

    def _packages(self) -> dict[str, dict]:
        found = {}
        for rel, text in self.texts.items():
            if posixpath.basename(rel) != "package.json":
                continue
            try:
                data = json.loads(text)
            except ValueError:
                continue
            if isinstance(data, dict):
                found[rel] = {key: value for key, value in data.items()
                              if not key.endswith("ependencies") or isinstance(value, dict)}
        return found

    def _index(self) -> None:
        """Resolve every textual reference to the local files it could mean."""
        tails: dict[str, set[str]] = {}
        for rel in self.code:
            parts = _strip_extension(rel).split("/")
            for start in range(len(parts)):
                tails.setdefault("/".join(parts[start:]), set()).add(rel)
        self.specifiers: set[str] = set()
        self.edges: set[tuple[str, str]] = set()
        self.referenced: set[str] = set()
        python_modules: set[str] = set()
        for rel, text in self.texts.items():
            suffix = PurePosixPath(rel).suffix.lower()
            directory = posixpath.dirname(rel)
            found: list[str] = []
            if suffix in JS_SUFFIXES or suffix in (".json", ".yml", ".yaml", ".toml", ".sh", ".html", ".htm", ".md", ".mdx"):
                found.extend(m.group(1) for m in CODE_PATH_STRING.finditer(text))
            if suffix in JS_SUFFIXES:
                found.extend(m.group(2) for m in JS_SPECIFIER.finditer(text))
            elif suffix in (".css", ".scss", ".sass", ".less"):
                found.extend(m.group(1) or m.group(2) for m in CSS_REFERENCE.finditer(text))
            elif suffix in (".html", ".htm"):
                found.extend(m.group(1) for m in HTML_REFERENCE.finditer(text))
            elif suffix == ".py":
                python_modules |= self._python_imports(rel, text)
            for spec in found:
                spec = spec.split("?", 1)[0].split("#", 1)[0]
                if not spec or "://" in spec:
                    continue
                self.specifiers.add(spec)
                for target in self._resolve(spec, directory, tails):
                    if target != rel:
                        self.referenced.add(target)
                        if suffix in CODE_SUFFIXES:
                            self.edges.add((rel, target))
        for rel in self.code:
            if not rel.endswith(".py"):
                continue
            parts = rel[:-3].split("/")
            if parts[-1] == "__init__":
                parts = parts[:-1]
            if any(".".join(parts[start:]) in python_modules for start in range(len(parts))):
                self.referenced.add(rel)
        self.python_modules = python_modules
        # Python edges for the map: an import names the importing file's target module.
        module_files = {}
        for rel in self.code:
            if rel.endswith(".py"):
                parts = rel[:-3].split("/")
                if parts[-1] == "__init__":
                    parts = parts[:-1]
                for start in range(len(parts)):
                    module_files.setdefault(".".join(parts[start:]), set()).add(rel)
        for rel in self.code:
            if rel.endswith(".py"):
                for module in self._python_imports(rel, self.texts[rel]):
                    targets = module_files.get(module, ())
                    if len(targets) == 1:
                        target = next(iter(targets))
                        if target != rel:
                            self.edges.add((rel, target))

    @staticmethod
    def _python_imports(rel: str, text: str) -> set[str]:
        package = rel.split("/")[:-1]
        modules: set[str] = set()
        for match in PY_FROM.finditer(text):
            module, names = match.group(1), match.group(2).strip("()")
            level = len(module) - len(module.lstrip("."))
            base = module.lstrip(".")
            if level:
                prefix = package[:len(package) - level + 1]
                base = ".".join(prefix + ([base] if base else []))
            if base:
                modules.add(base)
            for name in names.replace("\n", " ").split(","):
                name = name.strip().split(" as ")[0].strip()
                if re.fullmatch(r"\w+", name):
                    modules.add(f"{base}.{name}" if base else name)
        for match in PY_IMPORT.finditer(text):
            for name in match.group(1).split(","):
                name = name.strip().split(" as ")[0].strip()
                if re.fullmatch(r"[\w.]+", name):
                    modules.add(name)
        return modules

    def _resolve(self, spec: str, directory: str, tails: dict[str, set[str]]) -> set[str]:
        results: set[str] = set()
        bases = []
        if spec.startswith("."):
            bases.append(posixpath.normpath(posixpath.join(directory, spec)))
        else:
            clean = spec.lstrip("/")
            bases.append(posixpath.normpath(clean))
            bases.append(posixpath.normpath(posixpath.join(directory, clean)))
        for base in bases:
            if base.startswith(".."):
                continue
            if base in self.known:
                results.add(base)
            stem = base
            for known_suffix in (".js", ".jsx", ".mjs", ".cjs"):
                if base.endswith(known_suffix):
                    stem = base[:-len(known_suffix)]
            for suffix in (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".vue", ".svelte", ".astro", ".py"):
                for candidate in (stem + suffix, f"{stem}/index{suffix}"):
                    if candidate in self.known:
                        results.add(candidate)
        if not spec.startswith(".") and not results:
            # Aliases ("@/x", "~/x", "#x", "@app/x") are not resolved through a bundler
            # configuration: any file whose path ends with the specifier counts as referenced.
            clean = _strip_extension(spec.lstrip("/"))
            first, _, rest = clean.partition("/")
            for key in (clean, rest if rest else None):
                if key and key in tails and self._top_package(spec) not in self.dependency_names:
                    results |= tails[key]
        return results

    @staticmethod
    def _top_package(spec: str) -> str:
        parts = spec.split("/")
        return "/".join(parts[:2]) if spec.startswith("@") and len(parts) > 1 else parts[0]


def _line_of(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1


def _item(rule: str, severity: str, category: str, path: str, line: int, message: str, *,
          source: str = "architecture", related: list[str] | None = None, metrics: dict | None = None) -> dict:
    item = {"rule": rule, "severity": severity, "category": category, "source": source,
            "path": path, "line": max(1, line), "message": message}
    if related:
        item["related_paths"] = sorted(related)[:20]
    if metrics:
        item["metrics"] = metrics
    return item


def _file_routed(corpus: Corpus) -> bool:
    return bool(corpus.dependency_names & FILE_ROUTED) or any(
        posixpath.basename(f).startswith(("next.config.", "astro.config.", "nuxt.config.", "svelte.config."))
        for f in corpus.files)


def _is_entry(rel: str, text: str, file_routed: bool) -> bool:
    parts = rel.split("/")
    name = parts[-1]
    stem = name.split(".", 1)[0].lower()
    if any(part in ENTRY_DIRS for part in parts[:-1]) or is_test_path(rel):
        return True
    if parts[0] == "api" or "supabase/functions/" in rel:
        return True  # Serverless function directories: every file may be a route.
    if file_routed and any(part in ROUTE_DIRS for part in parts[:-1]):
        return True
    if (stem in ENTRY_STEMS or ".config." in name or ".stories." in name or name.endswith(".d.ts")
            or name.startswith(".") or stem.endswith(("rc", "-env", "_env"))):
        return True
    if len(parts) == 1:
        return True  # Root-level files are usually run or loaded by name.
    return text.startswith("#!") or (rel.endswith(".py") and "__main__" in text)


def _orphans(corpus: Corpus) -> list[dict]:
    if len(corpus.code) < MIN_FILES_FOR_ORPHANS or not corpus.edges:
        return []
    file_routed = _file_routed(corpus)
    by_directory: dict[str, list[str]] = {}
    for rel in corpus.code:
        text = corpus.texts[rel]
        if rel in corpus.referenced or _is_entry(rel, text, file_routed) or is_generated(rel, text):
            continue
        if rel.endswith(".py"):
            dotted = rel[:-3].replace("/", ".")
            if any(dotted in other for path, other in corpus.texts.items() if path != rel):
                continue  # Named in configuration, CI or documentation (for example "python -m pkg.mod").
        by_directory.setdefault(posixpath.dirname(rel), []).append(rel)
    return [_item(
        "ORPHAN_SOURCE_FILES", "low", "quality", directory, 1,
        "No other file that was read imports or names these source files; they may be dead code.",
        related=paths[:20], metrics={"files": len(paths)})
        for directory, paths in sorted(by_directory.items())][:MAX_FINDINGS_PER_RULE]


def _unused_dependencies(corpus: Corpus) -> list[dict]:
    config_text = []
    for rel, text in corpus.texts.items():
        name = posixpath.basename(rel)
        suffix = PurePosixPath(rel).suffix.lower()
        if name == "package.json":
            try:
                data = json.loads(text)
            except ValueError:
                continue
            config_text.append(json.dumps({k: v for k, v in data.items() if not k.endswith("ependencies")})
                               if isinstance(data, dict) else "")
        elif (".config." in name or name.startswith(".") or name.startswith("tsconfig")
              or suffix in (".css", ".scss", ".sass", ".less", ".html", ".htm", ".yml", ".yaml", ".toml", ".sh")
              or name in ("vercel.json", "Dockerfile", "netlify.toml", "components.json")):
            config_text.append(text)
    configuration = "\n".join(config_text)
    found = []
    for manifest, package in sorted(corpus.packages.items()):
        source = corpus.texts[manifest]
        for name in sorted(package.get("dependencies", {})):
            if (name.startswith("@types/") or name in IMPLICIT_DEPENDENCIES
                    or name in corpus.specifiers or any(s.startswith(name + "/") for s in corpus.specifiers)):
                continue
            if re.search(r"(?<![\w@/.-])" + re.escape(name) + r"(?![\w-])", configuration):
                continue
            position = source.find(f'"{name}"')
            found.append(_item(
                "UNUSED_DEPENDENCY", "low", "quality", manifest, _line_of(source, max(position, 0)),
                "A declared runtime dependency is not imported or named by any file that was read."))
    return found[:MAX_FINDINGS_PER_RULE]


def _shipped_asset(rel: str) -> bool:
    return (PurePosixPath(rel).suffix.lower() in ASSET_SUFFIXES
            and not any(part in NON_SHIPPED_DIRS for part in rel.split("/")[:-1]))


def _sizes(corpus: Corpus, paths: list[str]) -> dict[str, int]:
    sizes = {}
    for rel in paths:
        try:
            sizes[rel] = stat_size(corpus.root, rel)
        except (OSError, ValueError):
            continue
    return sizes


def _unreferenced_assets(corpus: Corpus, sizes: dict[str, int]) -> list[dict]:
    tokens: set[str] = set()
    dynamic: set[str] = set()
    for text in corpus.texts.values():
        for match in ASSET_EXTENSION.finditer(text):
            window = text[max(0, match.start() - 200):match.start()]
            pieces = NAME_BREAK.split(window)
            token = pieces[-1] + match.group(0)
            if pieces[-1]:
                tokens.add(token)
                tokens.add(unquote(token))
        for match in DYNAMIC_TAIL.finditer(text):
            name = DIRECTORY_NAME.search(text[max(0, match.start() - 120):match.start()])
            if name:
                dynamic.add(name.group(0))
    by_directory: dict[str, list[str]] = {}
    for rel in sorted(sizes):
        name = posixpath.basename(rel)
        directory = posixpath.dirname(rel) or "."
        if (CONVENTIONAL_ASSETS.match(name) or name in tokens or name.split(" ")[-1] in tokens
                or posixpath.basename(directory) in dynamic or ".well-known" in rel):
            continue
        by_directory.setdefault(directory, []).append(rel)
    found = []
    for directory, paths in sorted(by_directory.items()):
        kilobytes = sum(sizes[p] for p in paths) // 1024
        found.append(_item(
            "UNREFERENCED_ASSETS", "low", "quality", directory, 1,
            "Static files in this directory are not named by any file that was read; names built at run time "
            "or stored in a database are not visible to this check.",
            related=sorted(paths, key=lambda p: -sizes[p])[:20],
            metrics={"files": len(paths), "kilobytes": kilobytes}))
    return found[:MAX_FINDINGS_PER_RULE]


def _near_duplicates(corpus: Corpus) -> list[dict]:
    signatures: dict[str, set[int]] = {}
    for rel in corpus.code:
        text = corpus.texts[rel]
        if is_test_path(rel) or is_generated(rel, text):
            continue
        lines = {hash(line) for line in (raw.strip() for raw in text.splitlines())
                 if len(line) >= 12 and not line.startswith(("//", "#", "*", "/*", "import ", "from ", "export {"))}
        if len(lines) >= 40:
            signatures[rel] = lines
    index: dict[int, list[str]] = {}
    for rel, lines in signatures.items():
        for value in lines:
            index.setdefault(value, []).append(rel)
    shared: dict[tuple[str, str], int] = {}
    for holders in index.values():
        if not 2 <= len(holders) <= 12:  # Lines found everywhere are boilerplate, not duplication.
            continue
        holders = sorted(holders)
        for i, first in enumerate(holders):
            for second in holders[i + 1:]:
                shared[(first, second)] = shared.get((first, second), 0) + 1
        if len(shared) > 300000:
            return []
    parent = {rel: rel for rel in signatures}
    best: dict[str, int] = {}

    def find(node: str) -> str:
        while parent[node] != node:
            parent[node] = parent[parent[node]]
            node = parent[node]
        return node

    for (first, second), count in shared.items():
        smaller = min(len(signatures[first]), len(signatures[second]))
        larger = max(len(signatures[first]), len(signatures[second]))
        percent = count * 100 // smaller
        if percent >= 85 and smaller * 100 // larger >= 60 and corpus.texts[first] != corpus.texts[second]:
            parent[find(second)] = find(first)
            for rel in (first, second):
                best[rel] = max(best.get(rel, 0), percent)
    groups: dict[str, list[str]] = {}
    for rel in best:
        groups.setdefault(find(rel), []).append(rel)
    found = []
    for members in sorted(sorted(group) for group in groups.values()):
        found.append(_item(
            "NEAR_DUPLICATE_SOURCE", "low", "quality", members[0], 1,
            "Source files share most of their significant lines; a later fix may reach only one copy.",
            related=members[1:21], metrics={"similarity_percent": min(best[m] for m in members)}))
    return found[:MAX_FINDINGS_PER_RULE]


def _heavy_assets(sizes: dict[str, int]) -> list[dict]:
    by_directory: dict[str, list[str]] = {}
    for rel, size in sizes.items():
        suffix = PurePosixPath(rel).suffix.lower()
        limit = (400 * 1024 if suffix in IMAGE_SUFFIXES else 5 * 1024 * 1024 if suffix in MEDIA_SUFFIXES
                 else 300 * 1024 if suffix in FONT_SUFFIXES else 10 * 1024 * 1024)
        if size > limit:
            by_directory.setdefault(posixpath.dirname(rel) or ".", []).append(rel)
    found = []
    for directory, paths in sorted(by_directory.items()):
        total = sum(sizes[p] for p in paths)
        heavy_image = any(sizes[p] > 1536 * 1024 and PurePosixPath(p).suffix.lower() in IMAGE_SUFFIXES for p in paths)
        found.append(_item(
            "HEAVY_STATIC_ASSETS", "medium" if heavy_image or total > 8 * 1024 * 1024 else "low", "performance",
            directory, 1,
            "Large static files are shipped from this directory; whether visitors download them depends on use.",
            source="audit", related=sorted(paths, key=lambda p: -sizes[p])[:20],
            metrics={"files": len(paths), "kilobytes": total // 1024}))
    return found[:MAX_FINDINGS_PER_RULE]


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip(" \t"))


def _code_indicators(corpus: Corpus) -> list[dict]:
    found = []
    heavy = re.compile(
        r"import\s+(?:\*\s+as\s+\w+|[A-Za-z_$][\w$]*)\s+from\s*[\"'](" +
        "|".join(re.escape(name) for name in HEAVY_LIBRARIES) + r")[\"']|require\(\s*[\"'](lodash|moment)[\"']\s*\)")
    for rel in corpus.code:
        if is_test_path(rel) or any(part in NON_SHIPPED_DIRS or part in ("scripts", "tools", "bin")
                                    for part in rel.split("/")[:-1]):
            continue
        text = corpus.texts[rel]
        is_python = rel.endswith(".py")
        lines = text.split("\n")
        loop, query = (LOOP_PY, QUERY_PY) if is_python else (LOOP_JS, QUERY_JS)
        skip_until = -1
        for number, line in enumerate(lines):
            if number <= skip_until or len(line) > 400 or not loop.search(line):
                continue
            depth = _indent(line)
            inline = query.search(line) if not is_python else None
            hit = number if inline else None
            if hit is None:
                for ahead in range(number + 1, min(number + 15, len(lines))):
                    body = lines[ahead]
                    if not body.strip():
                        continue
                    if _indent(body) <= depth:
                        break
                    if query.search(body):
                        hit = ahead
                        break
            if hit is not None:
                skip_until = hit
                if BATCHED.search(line) or BATCHED.search(lines[hit]):
                    continue  # Deliberate batching or paging: one call per block, not per item.
                found.append(_item(
                    "QUERY_IN_LOOP", "medium", "performance", rel, hit + 1,
                    "A data-access call appears inside a loop; each iteration may issue its own query.",
                    source="audit"))
        select = list(SELECT_ALL.finditer(text))
        if select:
            found.append(_item(
                "SELECT_ALL_COLUMNS", "low", "performance", rel, _line_of(text, select[0].start()),
                "Queries request every column; unused columns add transfer and can expose fields unintentionally.",
                source="audit", metrics={"occurrences": len(select)}))
        if is_python:
            continue
        match = heavy.search(text)
        if match:
            found.append(_item(
                "HEAVY_LIBRARY_IMPORT", "low", "performance", rel, _line_of(text, match.start()),
                "A large library is imported as a whole; the bundle may include code that is never used.",
                source="audit"))
        routes = len(ROUTE_ELEMENT.findall(text))
        if routes >= 6 and not LAZY_MARK.search(text):
            local = [m for m in STATIC_IMPORT_LINE.finditer(text)
                     if m.group(1).startswith((".", "@/", "~/", "src/"))]
            if len(local) >= 6:
                first = ROUTE_ELEMENT.search(text)
                found.append(_item(
                    "ROUTES_NOT_LAZY", "low", "performance", rel, _line_of(text, first.start() if first else 0),
                    "Every routed screen is imported up front; the first page load carries all of them.",
                    source="audit", metrics={"occurrences": routes}))
    return found


def _sql_name(identifier: str, keep_schema: bool = False) -> str:
    parts = [part.strip().strip('"').lower() for part in identifier.split(".")]
    return ".".join(parts) if keep_schema else parts[-1]


def _matching_paren(text: str, start: int) -> int:
    depth = 0
    for position in range(start, min(len(text), start + 200000)):
        char = text[position]
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth == 0:
                return position
    return -1


def _split_top_level(body: str) -> list[tuple[int, str]]:
    parts, depth, begin = [], 0, 0
    for position, char in enumerate(body):
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
        elif char == "," and depth == 0:
            parts.append((begin, body[begin:position]))
            begin = position + 1
    parts.append((begin, body[begin:]))
    return parts


def _foreign_keys_without_index(corpus: Corpus) -> list[dict]:
    sql_files = sorted(f for f in corpus.files if f.lower().endswith(".sql") and not is_test_path(f)
                       and not any(part in NON_SHIPPED_DIRS for part in f.split("/")[:-1]))
    if not sql_files or any(f not in corpus.texts for f in sql_files):
        return []  # An index could live in a file that was not read.
    foreign: dict[tuple[str, str], tuple[str, int]] = {}
    indexed: set[tuple[str, str]] = set()
    dropped: set[str] = set()
    for rel in sql_files:
        text = SQL_BLOCK_COMMENT.sub(lambda m: "\n" * m.group(0).count("\n"), corpus.texts[rel])
        text = "\n".join(line.split("--", 1)[0] for line in text.splitlines())
        for match in SQL_CREATE_TABLE.finditer(text):
            table = _sql_name(match.group(1))
            dropped.discard(table)
            open_at = match.end() - 1
            close_at = _matching_paren(text, open_at)
            if close_at < 0:
                continue
            body = text[open_at + 1:close_at]
            for offset, part in _split_top_level(body):
                clause = part.strip()
                lowered = clause.lower()
                absolute = open_at + 1 + offset + (len(part) - len(part.lstrip()))
                constraint = re.match(rf"(?:constraint\s+{IDENT}\s+)?(primary\s+key|unique|foreign\s+key)\s*\(\s*({IDENT})",
                                      clause, re.IGNORECASE)
                if constraint:
                    column = _sql_name(constraint.group(2))
                    if constraint.group(1).lower().startswith("foreign"):
                        foreign.setdefault((table, column), (rel, _line_of(text, absolute)))
                    else:
                        indexed.add((table, column))
                    continue
                name = re.match(IDENT, clause)
                if not name or lowered.startswith(("check", "exclude", "like ")):
                    continue
                column = _sql_name(name.group(0))
                if re.search(r"\bprimary\s+key\b|\bunique\b", lowered):
                    indexed.add((table, column))
                elif re.search(r"\breferences\b", lowered):
                    foreign.setdefault((table, column), (rel, _line_of(text, absolute)))
        for pattern, target in ((SQL_ALTER_FK, foreign), (SQL_ALTER_COLUMN_FK, foreign)):
            for match in pattern.finditer(text):
                key = (_sql_name(match.group(1)), _sql_name(match.group(2)))
                target.setdefault(key, (rel, _line_of(text, match.start())))
        for pattern in (SQL_CREATE_INDEX, SQL_ALTER_KEY):
            for match in pattern.finditer(text):
                indexed.add((_sql_name(match.group(1)), _sql_name(match.group(2))))
        for match in SQL_DROP_TABLE.finditer(text):
            dropped.add(_sql_name(match.group(1)))
    found = []
    for (table, column), (rel, line) in sorted(foreign.items(), key=lambda kv: kv[1]):
        if (table, column) in indexed or table in dropped:
            continue
        found.append(_item(
            "FK_WITHOUT_INDEX", "low", "performance", rel, line,
            "A foreign-key column has no index starting with it in the SQL sources; joins and cascades may scan the table.",
            source="db_guard"))
    return found[:MAX_FINDINGS_PER_RULE]


def scan_quality(corpus: Corpus) -> dict:
    """Hygiene and performance indicators; absence-based rules need a complete read."""
    assets = [f for f in corpus.files if _shipped_asset(f)]
    sizes = _sizes(corpus, assets[:5000])
    findings = _heavy_assets(sizes) + _code_indicators(corpus) + _near_duplicates(corpus)
    withheld = []
    if corpus.complete:
        findings += _orphans(corpus) + _unused_dependencies(corpus) + _unreferenced_assets(corpus, sizes)
        findings += _foreign_keys_without_index(corpus)
    else:
        withheld = ["ORPHAN_SOURCE_FILES", "UNUSED_DEPENDENCY", "UNREFERENCED_ASSETS", "FK_WITHOUT_INDEX"]
    code = len(corpus.code)
    tests = sum(1 for f in corpus.code if is_test_path(f))
    return {
        "status": "CHECKED" if corpus.complete else "PARTIAL",
        "text_files_read": len(corpus.texts), "code_files": code, "test_files": tests,
        "unread_code_files": len(corpus.unread_code), "static_assets": len(sizes),
        "local_import_edges": len(corpus.edges), "rules_withheld": withheld,
        "limits": {"text_files": MAX_TEXT_FILES, "bytes_per_file": MAX_TEXT_BYTES, "total_bytes": MAX_TOTAL_BYTES},
        "findings": findings,
        "limitations": [
            "References are matched in text; bundler aliases, run-time names and database-stored paths are approximated.",
            "An unreferenced file or dependency may still be used dynamically; confirm before removing anything.",
            "Performance indicators are opportunities to measure, not measured slowness.",
        ],
    }
