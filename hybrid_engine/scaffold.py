"""Starting point for a new project: governance and hygiene, not application code.

``hybrid new`` prepares the folder a project should have before its first
feature: ignore rules that keep secrets out of Git, a value-free environment
example, requirement and plan documents to fill in, a CI workflow and the
Hybrid Guardian. It does not generate the application itself; the framework's
own generator does that better. Existing files are never overwritten.
"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

from . import __version__, guardian

STACKS = ("web", "python", "generic")
MODES = ("guided", "protected", "strict", "none")

GITIGNORE_COMMON = """# Segredos: nunca versionar. Mantenha só o .env.example, sem valores.
.env
.env.*
!.env.example
*.pem
*.key
credentials*.json

# Sistema e editores
.DS_Store
Thumbs.db
.idea/
.vscode/*
!.vscode/extensions.json
*.log

# Estado local do Hybrid
.hybrid/
"""
GITIGNORE_STACK = {
    "web": """
# Node / front-end
node_modules/
dist/
build/
.next/
.vercel/
coverage/
*.tsbuildinfo
""",
    "python": """
# Python
__pycache__/
*.py[cod]
.venv/
venv/
.pytest_cache/
.mypy_cache/
.ruff_cache/
*.egg-info/
htmlcov/
.coverage
""",
    "generic": "",
}
EDITORCONFIG = """root = true

[*]
charset = utf-8
end_of_line = lf
insert_final_newline = true
trim_trailing_whitespace = true
indent_style = space
indent_size = 2

[*.py]
indent_size = 4

[*.md]
trim_trailing_whitespace = false
"""
CI = {
    "web": """name: CI

on:
  pull_request:
  push:
    branches: [main]

permissions:
  contents: read

jobs:
  qualidade:
    runs-on: ubuntu-latest
    timeout-minutes: 15
    steps:
      - uses: actions/checkout@v5
        with:
          persist-credentials: false
      - name: Aplicacao ja existe?
        id: app
        run: if [ -f package.json ]; then echo "present=true" >> "$GITHUB_OUTPUT"; fi
      - uses: actions/setup-node@v4
        if: steps.app.outputs.present == 'true'
        with:
          node-version: 22
      - name: Instalar
        if: steps.app.outputs.present == 'true'
        run: if [ -f package-lock.json ]; then npm ci; else npm install; fi
      - name: Lint
        if: steps.app.outputs.present == 'true'
        run: npm run lint --if-present
      - name: Testes
        if: steps.app.outputs.present == 'true'
        run: npm test --if-present
      - name: Build
        if: steps.app.outputs.present == 'true'
        run: npm run build --if-present
""",
    "python": """name: CI

on:
  pull_request:
  push:
    branches: [main]

permissions:
  contents: read

jobs:
  qualidade:
    runs-on: ubuntu-latest
    timeout-minutes: 15
    steps:
      - uses: actions/checkout@v5
        with:
          persist-credentials: false
      - uses: actions/setup-python@v6
        with:
          python-version: "3.12"
      - name: Instalar
        run: if [ -f requirements.txt ]; then python -m pip install -r requirements.txt; fi
      - name: Testes
        run: if [ -d tests ]; then python -m unittest discover -s tests; fi
""",
}
ENV_EXAMPLE = {
    "pt": """# Modelo das variáveis de ambiente. Copie para .env e preencha SÓ no seu computador.
# Este arquivo vai para o Git: nunca coloque valores reais aqui.
#
# Variáveis com prefixo VITE_ ou NEXT_PUBLIC_ são enviadas ao navegador de qualquer
# visitante. Chaves privilegiadas (service_role, chaves secretas de pagamento, tokens)
# ficam sem esses prefixos e só no servidor.

# Exemplo:
# VITE_SUPABASE_URL=
# VITE_SUPABASE_ANON_KEY=
# SUPABASE_SERVICE_ROLE_KEY=
""",
    "en": """# Environment variable template. Copy to .env and fill it in ONLY on your machine.
# This file is committed: never put real values here.
#
# Variables prefixed VITE_ or NEXT_PUBLIC_ are sent to every visitor's browser.
# Privileged keys (service_role, payment secret keys, tokens) keep no such prefix
# and stay on the server.

# Example:
# VITE_SUPABASE_URL=
# VITE_SUPABASE_ANON_KEY=
# SUPABASE_SERVICE_ROLE_KEY=
""",
}
README = {
    "pt": """# {name}

> Projeto iniciado com o Hybrid Engine. Preencha as seções abaixo conforme o projeto ganhar forma.

## O que é

_Descreva em duas ou três frases o que o projeto faz e para quem._

## Como rodar

_Comandos para instalar, rodar no computador e testar. Preencha depois de criar a aplicação._

## Onde fica cada coisa

- Requisitos e critérios de aceite: [`docs/REQUISITOS.md`](docs/REQUISITOS.md)
- Plano por etapas: [`docs/PLANO.md`](docs/PLANO.md)
{guardian_line}- Variáveis de ambiente: [`.env.example`](.env.example) (sem valores; o `.env` real nunca vai para o Git)

## Regras de trabalho

- Toda mudança em branch própria, com PR. Nada direto na `main`.
- Segredos nunca entram em commit, log ou conversa.
- Resultado de teste é PASSOU, FALHOU ou NÃO EXECUTADO. Nunca presumir.
""",
    "en": """# {name}

> Project started with Hybrid Engine. Fill in the sections below as the project takes shape.

## What it is

_Describe in two or three sentences what the project does and for whom._

## How to run

_Commands to install, run locally and test. Fill in after creating the application._

## Where things are

- Requirements and acceptance criteria: [`docs/REQUISITOS.md`](docs/REQUISITOS.md)
- Staged plan: [`docs/PLANO.md`](docs/PLANO.md)
{guardian_line}- Environment variables: [`.env.example`](.env.example) (no values; the real `.env` never goes to Git)

## Working rules

- Every change on its own branch, with a PR. Nothing straight to `main`.
- Secrets never enter a commit, a log or a conversation.
- A test result is PASSED, FAILED or NOT_RUN. Never assumed.
""",
}
GUARDIAN_LINE = {
    "pt": "- Arquitetura, decisões, estado e handoff: [`.hybrid-guardian/context/`](.hybrid-guardian/context/)\n",
    "en": "- Architecture, decisions, state and handoff: [`.hybrid-guardian/context/`](.hybrid-guardian/context/)\n",
}
REQUIREMENTS = {
    "pt": """# Requisitos — {name}

Preencha antes de escrever código. O que estiver em branco fica como `A DEFINIR`, nunca presumido.

## 1. Objetivo

_Que problema o projeto resolve e como saberemos que resolveu?_

## 2. Quem usa

| Perfil | O que precisa fazer | O que não pode ver ou fazer |
| --- | --- | --- |
| A DEFINIR | | |

## 3. Funcionalidades

| # | Funcionalidade | Prioridade (essencial / importante / depois) | Critério de aceite |
| --- | --- | --- | --- |
| 1 | A DEFINIR | | |

## 4. Fora do escopo

_O que este projeto não fará nesta fase._

## 5. Dados

| Dado | É pessoal ou sensível? | Quem pode ler | Quem pode alterar | Por quanto tempo fica |
| --- | --- | --- | --- | --- |
| A DEFINIR | | | | |

## 6. Integrações e serviços

_Banco, login, pagamento, e-mail, hospedagem. Para cada um: conta responsável e onde ficam as chaves (nunca os valores)._

## 7. Riscos e restrições

_Prazo, custo, lei (LGPD), dependência de terceiros, desempenho esperado._

## 8. Perguntas em aberto

- A DEFINIR
""",
    "en": """# Requirements — {name}

Fill this in before writing code. Anything left blank stays `TO BE DEFINED`, never assumed.

## 1. Goal

_What problem does the project solve, and how will we know it did?_

## 2. Who uses it

| Role | What they need to do | What they must not see or do |
| --- | --- | --- |
| TO BE DEFINED | | |

## 3. Features

| # | Feature | Priority (essential / important / later) | Acceptance criterion |
| --- | --- | --- | --- |
| 1 | TO BE DEFINED | | |

## 4. Out of scope

_What this project will not do in this phase._

## 5. Data

| Data | Personal or sensitive? | Who can read | Who can change | How long it is kept |
| --- | --- | --- | --- | --- |
| TO BE DEFINED | | | | |

## 6. Integrations and services

_Database, sign-in, payments, e-mail, hosting. For each: the owning account and where keys are kept (never the values)._

## 7. Risks and constraints

_Deadline, cost, law (privacy), third-party dependencies, expected performance._

## 8. Open questions

- TO BE DEFINED
""",
}
PLAN = {
    "pt": """# Plano por etapas — {name}

Cada etapa termina com algo que funciona e pode ser conferido. Não comece a próxima sem fechar a anterior.

| Etapa | Entrega | Como conferir | Situação |
| --- | --- | --- | --- |
| 0 | Requisitos preenchidos e aprovados (`docs/REQUISITOS.md`) | Responsável aprova | A FAZER |
| 1 | Aplicação criada, rodando no computador, com CI verde | `CI` e Guardian verdes na primeira PR | A FAZER |
| 2 | Modelo de dados e permissões (RLS, se usar Supabase) | Teste com usuário sem acesso | A FAZER |
| 3 | Primeira funcionalidade essencial, com teste | Critério de aceite da funcionalidade | A FAZER |
| 4 | Publicação em ambiente de prévia | Conferência em celular, tablet e computador | A FAZER |
| 5 | Auditoria com `hybrid project-audit` e correção do que for crítico ou alto | Resumo sem itens em "Corrigir primeiro" | A FAZER |
| 6 | Publicação em produção | Autorização explícita do responsável | A FAZER |

## Depois de cada etapa

- Atualize o estado e o handoff do Guardian e grave o checkpoint (`guardian finish`).
- Rode `hybrid health --history` para acompanhar a nota ao longo do tempo.
""",
    "en": """# Staged plan — {name}

Each stage ends with something that works and can be checked. Do not start the next before closing the previous.

| Stage | Deliverable | How to check | Status |
| --- | --- | --- | --- |
| 0 | Requirements filled in and approved (`docs/REQUISITOS.md`) | Owner approves | TO DO |
| 1 | Application created, running locally, with green CI | `CI` and Guardian green on the first PR | TO DO |
| 2 | Data model and permissions (RLS, if using Supabase) | Test with a user without access | TO DO |
| 3 | First essential feature, with a test | The feature's acceptance criterion | TO DO |
| 4 | Deployed to a preview environment | Check on phone, tablet and desktop | TO DO |
| 5 | Audit with `hybrid project-audit`; fix what is critical or high | Summary with nothing under "Fix first" | TO DO |
| 6 | Production release | Explicit owner authorization | TO DO |

## After each stage

- Update the Guardian state and handoff and record the checkpoint (`guardian finish`).
- Run `hybrid health --history` to follow the score over time.
""",
}
NEXT_STEPS = {
    "pt": [
        "Preencha docs/REQUISITOS.md antes de escrever código.",
        "Crie a aplicação com o gerador da tecnologia escolhida (por exemplo: npm create vite@latest . ).",
        "Faça o primeiro commit e envie para um repositório privado no GitHub.",
        "Ative a proteção da branch main no GitHub (.hybrid-guardian/GITHUB_SETUP.md).",
        "Rode: hybrid project-audit --target . --format markdown",
    ],
    "en": [
        "Fill in docs/REQUISITOS.md before writing code.",
        "Create the application with your stack's generator (for example: npm create vite@latest . ).",
        "Make the first commit and push to a private GitHub repository.",
        "Turn on protection for the main branch on GitHub (.hybrid-guardian/GITHUB_SETUP.md).",
        "Run: hybrid project-audit --target . --format markdown --lang en",
    ],
}


PR_SUMMARY = {
    "pt": """# Resumo do Hybrid Engine em cada PR: a nota de saúde e o que mudou em relação à branch base.
# Só lê o projeto. Não reprova a PR, não executa o código do projeto e não usa segredos.
# O resumo completo fica na página da execução; a nota entra como um comentário na PR.
name: Hybrid check

on:
  pull_request:

permissions:
  contents: read

concurrency:
  group: hybrid-check-${{ github.event.pull_request.number }}
  cancel-in-progress: true

jobs:
  resumo:
    runs-on: ubuntu-latest
    timeout-minutes: 10
    continue-on-error: true
    permissions:
      contents: read
      pull-requests: write
    env:
      HYBRID: __RUN__
      HYBRID_LANG: __LANG__
    steps:
      - uses: actions/checkout@v5
        with:
          persist-credentials: false
          fetch-depth: 2
      - uses: actions/setup-python@v6
        with:
          python-version: "3.12"
      - name: Preparar o Hybrid Engine
        run: __INSTALL__
      - name: Nota da branch base
        run: |
          git checkout --quiet --detach HEAD^1
          $HYBRID health . --lang "$HYBRID_LANG" --history "$RUNNER_TEMP/hybrid-base.json" > /dev/null
          cp "$RUNNER_TEMP/hybrid-base.json" "$RUNNER_TEMP/hybrid-base-copy.json"
          git checkout --quiet --detach "$GITHUB_SHA"
      - name: Resumo desta PR
        run: |
          $HYBRID health . --lang "$HYBRID_LANG" --history "$RUNNER_TEMP/hybrid-base.json" > "$RUNNER_TEMP/hybrid-health.md"
          $HYBRID check . --lang "$HYBRID_LANG" --history "$RUNNER_TEMP/hybrid-base-copy.json" >> "$GITHUB_STEP_SUMMARY"
      - name: Comentar a nota na PR
        if: github.event.pull_request.head.repo.full_name == github.repository
        env:
          GH_TOKEN: ${{ github.token }}
          PR: ${{ github.event.pull_request.number }}
          REPO: ${{ github.repository }}
        run: |
          body="$RUNNER_TEMP/hybrid-comment.md"
          {
            echo "<!-- hybrid-check -->"
            echo "__COMMENT_TITLE__"
            echo
            cat "$RUNNER_TEMP/hybrid-health.md"
            echo "__COMMENT_LINK__: $GITHUB_SERVER_URL/$REPO/actions/runs/$GITHUB_RUN_ID"
          } > "$body"
          existing=$(gh api "repos/$REPO/issues/$PR/comments" --paginate \\
            --jq '.[] | select(.user.login == "github-actions[bot]" and (.body | startswith("<!-- hybrid-check -->"))) | .id' | head -n 1)
          if [ -n "$existing" ]; then
            gh api --method PATCH "repos/$REPO/issues/comments/$existing" -F body=@"$body" > /dev/null
          else
            gh api --method POST "repos/$REPO/issues/$PR/comments" -F body=@"$body" > /dev/null
          fi
""",
}
PR_SUMMARY["en"] = (PR_SUMMARY["pt"]
                    .replace("# Resumo do Hybrid Engine em cada PR: a nota de saúde e o que mudou em relação à branch base.",
                             "# Hybrid Engine summary on every PR: the health score and what changed against the base branch.")
                    .replace("# Só lê o projeto. Não reprova a PR, não executa o código do projeto e não usa segredos.",
                             "# Read-only. It never fails the PR, runs no project code and uses no secrets.")
                    .replace("# O resumo completo fica na página da execução; a nota entra como um comentário na PR.",
                             "# The full summary is on the run page; the score is posted as one PR comment.")
                    .replace("  resumo:", "  summary:")
                    .replace("Preparar o Hybrid Engine", "Set up Hybrid Engine")
                    .replace("Nota da branch base", "Score of the base branch")
                    .replace("Resumo desta PR", "Summary of this PR")
                    .replace("Comentar a nota na PR", "Post the score on the PR"))
PR_SUMMARY_WORDS = {
    "pt": ("### Hybrid check: nota desta PR comparada com a branch base", "Resumo completo"),
    "en": ("### Hybrid check: this PR's score compared with the base branch", "Full summary"),
}
PACKAGE_URL = "git+https://github.com/americashowspy-create/hybrid-engine.git"


def pr_summary_workflow(lang: str = "pt", *, from_checkout: bool = False) -> str:
    """Workflow that shows the health score, and its change against the base branch, on every PR.

    Target projects install the released tag of this version. ``from_checkout`` is for this
    repository itself, which audits a PR with the code that PR carries.
    """
    title, link = PR_SUMMARY_WORDS[lang]
    if from_checkout:
        run = "python -m hybrid_engine"
        install = ('|\n          cp -r hybrid_engine "$RUNNER_TEMP/hybrid_engine"\n'
                   '          echo "PYTHONPATH=$RUNNER_TEMP" >> "$GITHUB_ENV"')
    else:
        run = "hybrid"
        install = f'python -m pip install --quiet "{PACKAGE_URL}@v{__version__}"'
    return (PR_SUMMARY[lang].replace("__RUN__", run).replace("__LANG__", lang).replace("__INSTALL__", install)
            .replace("__COMMENT_TITLE__", title).replace("__COMMENT_LINK__", link))


def _files(name: str, stack: str, mode: str, lang: str) -> dict[str, str]:
    files = {
        ".gitignore": GITIGNORE_COMMON + GITIGNORE_STACK[stack],
        ".env.example": ENV_EXAMPLE[lang],
        ".editorconfig": EDITORCONFIG,
        "README.md": README[lang].format(name=name, guardian_line=GUARDIAN_LINE[lang] if mode != "none" else ""),
        "docs/REQUISITOS.md": REQUIREMENTS[lang].format(name=name),
        "docs/PLANO.md": PLAN[lang].format(name=name),
    }
    if stack in CI:
        files[".github/workflows/ci.yml"] = CI[stack]
    files[".github/workflows/hybrid-check.yml"] = pr_summary_workflow(lang)
    return files


def new_project(target: Path, name: str, *, stack: str = "web", mode: str = "protected",
                owner: str | None = None, lang: str = "pt", apply: bool = False) -> dict:
    """Preview or create the starting files; never overwrites what already exists."""
    if stack not in STACKS or mode not in MODES or lang not in ENV_EXAMPLE:
        raise ValueError("Unsupported stack, Guardian mode or language")
    name = " ".join(name.split())
    if not name or len(name) > 80 or not re.fullmatch(r"[\w .,&()'+-]+", name):
        raise ValueError("Project name must be 1 to 80 letters, digits, spaces or simple punctuation")
    root = Path(target).expanduser()
    if root.is_symlink() or (root.exists() and not root.is_dir()):
        raise ValueError("Target must be a directory path, not a file or a symlink")
    root = root.resolve()
    files = _files(name, stack, mode, lang)
    create, keep = [], []
    for relative in files:
        destination = root / relative
        (keep if destination.exists() or destination.is_symlink() else create).append(relative)
    is_repository = (root / ".git").exists()
    result = {
        "target": str(root), "name": name, "stack": stack, "guardian_mode": mode,
        "files_to_create": create, "existing_files_kept": keep,
        "git": "EXISTING_REPOSITORY" if is_repository else "WILL_INITIALIZE (branch main)",
        "guardian": "NOT_REQUESTED" if mode == "none" else f"WILL_INSTALL ({mode})",
        "note": "Creates governance and hygiene files only; the application itself is created with "
                "the framework's own generator. Nothing is committed, pushed or published.",
    }
    if not apply:
        return {"status": "PREVIEW", **result, "next": "Repeat with --apply to create the files"}
    root.mkdir(parents=True, exist_ok=True)
    for relative in create:
        destination = root / relative
        for parent in reversed(destination.relative_to(root).parents[:-1]):
            if (root / parent).is_symlink():
                raise ValueError(f"Refusing to write through a symlinked directory: {parent}")
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(files[relative], encoding="utf-8")
    if not is_repository:
        started = subprocess.run(["git", "init", "-q", "-b", "main", str(root)],
                                 capture_output=True, text=True, timeout=30, check=False)
        if started.returncode:
            raise ValueError("git init failed: " + started.stderr.strip()[:200])
    result["git"] = "EXISTING_REPOSITORY" if is_repository else "INITIALIZED (branch main, no commit yet)"
    if mode != "none":
        installed = guardian.install(str(root), mode=mode, default_branch="main", owner=owner, apply=True)
        result["guardian"] = installed["status"]
        result["guardian_files"] = installed.get("new_files", [])
        if installed.get("conflicts"):
            result["guardian_conflicts"] = installed["conflicts"]
    return {"status": "CREATED", **result, "next": NEXT_STEPS[lang]}
