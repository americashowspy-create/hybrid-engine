"""A static picture of how a project is organized, for a person or a new agent.

Built from the same bounded read as the quality checks: file names, line
counts and textual imports. It describes what is written in the repository,
not how the system behaves when it runs.
"""
from __future__ import annotations

import posixpath
import re
from pathlib import PurePosixPath

from .quality import Corpus, _file_routed, is_test_path

GROUPING_ROOTS = frozenset({"src", "app", "lib", "packages", "apps", "services", "modules"})
UI_DIRS = frozenset({"components", "pages", "views", "screens", "routes", "layouts", "features", "widgets"})
UI_SUFFIXES = frozenset({".tsx", ".jsx", ".vue", ".svelte", ".astro"})
DATA_ACCESS = re.compile(
    r"\bsupabase\w*\s*\.\s*(?:from|rpc|storage)\b|\.from\(\s*[\"'`]\w+[\"'`]\s*\)\s*\.\s*(?:select|insert|update|delete|upsert)\b|"
    r"\bprisma\.\w+\.\w+\(|\bcursor\.execute\(|\.objects\.\w+\(|\bsession\.(?:query|execute|scalars?)\(|"
    r"\bdb\.(?:select|insert|update|delete|query|execute)\(|\bsql`|\bknex\(|\bcollection\(\s*[\"'`]")
STACK_PACKAGES = (
    ("React", ("react",)), ("Next.js", ("next",)), ("Vite", ("vite",)), ("Vue", ("vue",)), ("Svelte", ("svelte",)),
    ("Astro", ("astro",)), ("Angular", ("@angular/core",)), ("Tailwind CSS", ("tailwindcss",)),
    ("React Router", ("react-router-dom", "react-router")), ("TanStack Query", ("@tanstack/react-query",)),
    ("Supabase", ("@supabase/supabase-js",)), ("Prisma", ("prisma", "@prisma/client")), ("Drizzle", ("drizzle-orm",)),
    ("Firebase", ("firebase", "firebase-admin")), ("Express", ("express",)), ("Fastify", ("fastify",)),
    ("NestJS", ("@nestjs/core",)), ("Stripe", ("stripe", "@stripe/stripe-js")), ("Resend", ("resend",)),
    ("Vitest", ("vitest",)), ("Jest", ("jest",)), ("Playwright", ("@playwright/test",)), ("TypeScript", ("typescript",)),
)
STACK_FILES = (
    ("Python", ("pyproject.toml", "requirements.txt", "setup.py")), ("Docker", ("Dockerfile", "docker-compose.yml", "compose.yml")),
    ("Vercel", ("vercel.json",)), ("Supabase", ("supabase/config.toml",)), ("GitHub Actions", ()),
)
PYTHON_FRAMEWORKS = (("Django", "django"), ("Flask", "flask"), ("FastAPI", "fastapi"), ("pytest", "pytest"))
MAX_MODULES = 40
MAX_DEPENDENCIES = 40


def module_of(path: str) -> str:
    parts = path.split("/")
    if len(parts) == 1:
        return "(root)"
    if parts[0] in GROUPING_ROOTS:
        return parts[0] if len(parts) == 2 else f"{parts[0]}/{parts[1]}"
    return parts[0]


def build_map(corpus: Corpus) -> dict:
    known = set(corpus.files)
    stack = [label for label, names in STACK_PACKAGES if corpus.dependency_names & set(names)]
    stack += [label for label, names in STACK_FILES if any(n in known for n in names) and label not in stack]
    if any(f.startswith(".github/workflows/") for f in corpus.files):
        stack.append("GitHub Actions")
    python_meta = "\n".join(corpus.texts.get(n, "") for n in ("pyproject.toml", "requirements.txt")).lower()
    stack += [label for label, needle in PYTHON_FRAMEWORKS if re.search(rf"(?<![\w-]){needle}(?![\w-])", python_meta)]
    file_routed = _file_routed(corpus)
    modules: dict[str, dict] = {}
    sizes = []
    entries = []
    data_files = []
    for rel in corpus.code:
        text = corpus.texts[rel]
        lines = text.count("\n") + 1
        module = modules.setdefault(module_of(rel), {"files": 0, "lines": 0, "test_files": 0, "data_access_files": 0})
        module["files"] += 1
        module["lines"] += lines
        test = is_test_path(rel)
        module["test_files"] += int(test)
        sizes.append((lines, rel))
        if not test and DATA_ACCESS.search(text):
            module["data_access_files"] += 1
            data_files.append(rel)
        stem = posixpath.basename(rel).split(".", 1)[0].lower()
        if not test and stem in ("main", "index", "app", "server", "cli", "manage", "__main__") and rel.count("/") <= 2:
            entries.append(rel)
    ui_direct = [rel for rel in data_files
                 if PurePosixPath(rel).suffix.lower() in UI_SUFFIXES
                 and any(part in UI_DIRS for part in rel.split("/")[:-1])]
    between: dict[tuple[str, str], int] = {}
    for source, target in corpus.edges:
        pair = (module_of(source), module_of(target))
        if pair[0] != pair[1]:
            between[pair] = between.get(pair, 0) + 1
    ordered = sorted(modules.items(), key=lambda kv: (-kv[1]["lines"], kv[0]))
    return {
        "schema_version": 1, "kind": "hybrid.architecture-map.v1",
        "stack": stack,
        "routing": "file-based" if file_routed else "declared in code or not detected",
        "totals": {"code_files": len(corpus.code), "lines": sum(m["lines"] for m in modules.values()),
                   "modules": len(modules), "local_import_edges": len(corpus.edges),
                   "sql_files": sum(1 for f in corpus.files if f.lower().endswith(".sql")),
                   "serverless_files": sum(1 for f in corpus.code if f.startswith("api/") or "supabase/functions/" in f),
                   "workflow_files": sum(1 for f in corpus.files if f.startswith(".github/workflows/"))},
        "modules": [{"name": name, **data} for name, data in ordered[:MAX_MODULES]],
        "modules_omitted": max(0, len(ordered) - MAX_MODULES),
        "dependencies": [{"from": a, "to": b, "imports": n}
                         for (a, b), n in sorted(between.items(), key=lambda kv: (-kv[1], kv[0]))[:MAX_DEPENDENCIES]],
        "largest_files": [{"path": rel, "lines": lines} for lines, rel in sorted(sizes, reverse=True)[:10]],
        "entry_points": sorted(entries)[:20],
        "data_access": {"files": len(data_files), "ui_files_with_direct_access": len(ui_direct),
                        "ui_examples": sorted(ui_direct)[:15]},
        "complete": corpus.complete,
        "limitations": [
            "Static reading of names and imports; run-time wiring, bundler aliases and dynamic imports are approximated.",
            "Direct data access from interface files is normal in some stacks (for example Supabase with row-level "
            "security); it is listed so the boundary can be reviewed, not as a defect.",
        ],
    }


TEXT = {
    "pt": {
        "title": "# Mapa da arquitetura", "note": "Retrato estático lido dos nomes de arquivos e das importações. `NOT_VERIFIED`: confirme antes de tratar como verdade.",
        "stack": "## Tecnologias detectadas", "none": "nenhuma detectada", "routing": "Rotas",
        "routing_values": {"file-based": "por arquivos (pasta de páginas)", "declared in code or not detected": "declaradas no código ou não detectadas"},
        "numbers": "## Números", "code_files": "Arquivos de código", "lines": "Linhas", "modules_n": "Módulos",
        "edges": "Importações locais", "sql": "Arquivos SQL", "serverless": "Funções de servidor", "workflows": "Workflows de CI",
        "modules": "## Módulos", "columns": "| Módulo | Arquivos | Linhas | Testes | Acessam dados |",
        "omitted": "e mais {n} módulos menores",
        "deps": "## Quem depende de quem", "deps_none": "Nenhuma dependência entre módulos foi resolvida.",
        "largest": "## Maiores arquivos", "entries": "## Pontos de entrada", "data": "## Acesso a dados",
        "data_text": "{files} arquivos acessam dados; {ui} deles são arquivos de interface.",
        "data_examples": "Arquivos de interface com acesso direto",
        "limits": "## Limites deste mapa",
        "limit_items": ["Leitura estática: ligações feitas em tempo de execução, apelidos do empacotador e importações dinâmicas são aproximados.",
                        "Acesso a dados direto da interface é normal em algumas tecnologias (por exemplo Supabase com RLS). Está listado para revisão da fronteira, não como defeito."],
        "partial": "Leitura parcial: alguns arquivos não puderam ser lidos, e o mapa pode estar incompleto.",
    },
    "en": {
        "title": "# Architecture map", "note": "Static picture read from file names and imports. `NOT_VERIFIED`: confirm before relying on it.",
        "stack": "## Detected stack", "none": "none detected", "routing": "Routing",
        "routing_values": {"file-based": "file-based", "declared in code or not detected": "declared in code or not detected"},
        "numbers": "## Numbers", "code_files": "Code files", "lines": "Lines", "modules_n": "Modules",
        "edges": "Local imports", "sql": "SQL files", "serverless": "Server functions", "workflows": "CI workflows",
        "modules": "## Modules", "columns": "| Module | Files | Lines | Tests | Access data |",
        "omitted": "and {n} smaller modules",
        "deps": "## Who depends on whom", "deps_none": "No dependency between modules was resolved.",
        "largest": "## Largest files", "entries": "## Entry points", "data": "## Data access",
        "data_text": "{files} files access data; {ui} of them are interface files.",
        "data_examples": "Interface files with direct access",
        "limits": "## Limits of this map",
        "limit_items": ["Static reading: run-time wiring, bundler aliases and dynamic imports are approximated.",
                        "Direct data access from the interface is normal in some stacks (for example Supabase with RLS). It is listed for boundary review, not as a defect."],
        "partial": "Partial read: some files could not be read, so the map may be incomplete.",
    },
}


def _code(value: str) -> str:
    return "`" + "".join(c if c.isprintable() and c != "`" else "'" for c in " ".join(value.split())) + "`"


def map_brief(data: dict, lang: str = "pt") -> str:
    """The few map facts worth showing next to an audit summary."""
    pt = lang != "en"
    totals = data["totals"]
    lines = ["## Mapa do projeto (resumo)" if pt else "## Project map (brief)", "",
             ("- Tecnologias: " if pt else "- Stack: ") + (", ".join(data["stack"]) or ("nenhuma detectada" if pt else "none detected")),
             (f"- {totals['code_files']} arquivos de código, {totals['lines']} linhas, {totals['modules']} módulos" if pt
              else f"- {totals['code_files']} code files, {totals['lines']} lines, {totals['modules']} modules")]
    if data["modules"]:
        biggest = ", ".join(f"{_code(m['name'])} ({m['lines']})" for m in data["modules"][:5])
        lines.append(("- Maiores módulos (linhas): " if pt else "- Largest modules (lines): ") + biggest)
    if data["largest_files"]:
        top = data["largest_files"][0]
        lines.append(("- Maior arquivo: " if pt else "- Largest file: ") + f"{_code(top['path'])} ({top['lines']})")
    access = data["data_access"]
    lines.append((f"- {access['files']} arquivos acessam dados; {access['ui_files_with_direct_access']} são de interface" if pt
                  else f"- {access['files']} files access data; {access['ui_files_with_direct_access']} are interface files"))
    lines.extend(["", "Mapa completo: `hybrid map --target CAMINHO`." if pt else "Full map: `hybrid map --target PATH`."])
    return "\n".join(lines) + "\n"


def map_markdown(data: dict, lang: str = "pt") -> str:
    t = TEXT[lang if lang in TEXT else "pt"]
    totals = data["totals"]
    lines = [t["title"], "", t["note"], ""]
    if not data.get("complete", True):
        lines.extend([f"> {t['partial']}", ""])
    lines.extend([t["stack"], "", "- " + (", ".join(data["stack"]) or t["none"]),
                  f"- {t['routing']}: {t['routing_values'][data['routing']]}", "", t["numbers"], "",
                  f"- {t['code_files']}: {totals['code_files']} · {t['lines']}: {totals['lines']} · {t['modules_n']}: {totals['modules']}",
                  f"- {t['edges']}: {totals['local_import_edges']} · {t['sql']}: {totals['sql_files']} · "
                  f"{t['serverless']}: {totals['serverless_files']} · {t['workflows']}: {totals['workflow_files']}",
                  "", t["modules"], "", t["columns"], "| --- | ---: | ---: | ---: | ---: |"])
    for module in data["modules"]:
        lines.append(f"| {_code(module['name'])} | {module['files']} | {module['lines']} | "
                     f"{module['test_files']} | {module['data_access_files']} |")
    if data["modules_omitted"]:
        lines.extend(["", t["omitted"].format(n=data["modules_omitted"])])
    lines.extend(["", t["deps"], ""])
    if data["dependencies"]:
        identifiers: dict[str, str] = {}
        diagram = ["```mermaid", "graph LR"]
        for edge in data["dependencies"][:15]:
            for name in (edge["from"], edge["to"]):
                if name not in identifiers:
                    identifiers[name] = f"m{len(identifiers)}"
                    label = "".join(c if c.isalnum() or c in "/_-.()" else "_" for c in name)
                    diagram.append(f'  {identifiers[name]}["{label}"]')
            diagram.append(f"  {identifiers[edge['from']]} -->|{edge['imports']}| {identifiers[edge['to']]}")
        lines.extend(diagram + ["```", ""])
        lines.extend(f"- {_code(e['from'])} → {_code(e['to'])}: {e['imports']}" for e in data["dependencies"][:15])
    else:
        lines.append(t["deps_none"])
    lines.extend(["", t["largest"], ""])
    lines.extend(f"- {_code(item['path'])}: {item['lines']}" for item in data["largest_files"])
    if data["entry_points"]:
        lines.extend(["", t["entries"], ""])
        lines.extend("- " + _code(path) for path in data["entry_points"])
    access = data["data_access"]
    lines.extend(["", t["data"], "", t["data_text"].format(files=access["files"], ui=access["ui_files_with_direct_access"])])
    if access["ui_examples"]:
        lines.extend(["", f"{t['data_examples']}:", ""])
        lines.extend("- " + _code(path) for path in access["ui_examples"])
    lines.extend(["", t["limits"], ""])
    lines.extend("- " + item for item in t["limit_items"])
    return "\n".join(lines) + "\n"

