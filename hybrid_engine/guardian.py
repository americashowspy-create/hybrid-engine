"""Hybrid Guardian: optional repository governance installer.

Usage:
    python -m hybrid_engine.guardian init --target PATH --mode protected --apply
    python -m hybrid_engine.guardian checkpoint --target PATH --base-ref main --note '...' --apply
    python -m hybrid_engine.guardian verify --target PATH --base-ref main
    python -m hybrid_engine.guardian finish --target PATH --base-ref main --note '...' --apply
    python -m hybrid_engine.guardian merge --target PATH --pr 12 --apply
    python -m hybrid_engine.guardian upgrade --target PATH --apply
    python -m hybrid_engine.guardian history --target PATH
    python -m hybrid_engine.guardian restore --target PATH --checkpoint ID --apply

Only ``merge`` and ``finish --push`` contact a remote, through the user's own
authenticated ``gh`` and ``git``. This file is self-contained and copied into a
guarded target, so its CI requires no private Hybrid installation. The CI gate
(``verify``) executes no target application code; project tests run only when
a person or agent explicitly asks ``finish`` for ``--run-tests``.
"""
from __future__ import annotations

import argparse
import base64
import fnmatch
import binascii
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shlex
import subprocess
import sys
import tempfile
import time

VERSION = "0.16.0"
GUARD_DIR = ".hybrid-guardian"
CHECKPOINT_DIR = f"{GUARD_DIR}/checkpoints"
ONBOARD_DIR = f"{GUARD_DIR}/onboarding"
GUARD_SCRIPT = f"{GUARD_DIR}/guardian.py"
POLICY_PATH = f"{GUARD_DIR}/policy.json"
MARKER_START = "<!-- HYBRID_GUARDIAN_START -->"
MARKER_END = "<!-- HYBRID_GUARDIAN_END -->"
MAX_CHANGED_FILES = 1024
MAX_FILE_BYTES = 20 * 1024 * 1024
MAX_TOTAL_BYTES = 128 * 1024 * 1024
WORKFLOW_PATH = ".github/workflows/hybrid-guardian.yml"
MANIFEST_PATH = f"{GUARD_DIR}/manifest.json"
AGENT_DOCS = ("AGENTS.md", "CLAUDE.md")
# Pristine 0.12.0 files, which predate the manifest (workflow hashed with "{BRANCH}").
LEGACY_SHA256 = {
    GUARD_SCRIPT: "dc2e5eb8e39728f669c8e04b17e9fee68b067ae0b813f0b80663a32f315ce533",
    f"{GUARD_DIR}/README.md": "c5a1864e5bbe6966dbf19885a802bf16bd77eed07f89bb07e49fb5709c16a75e",
    f"{GUARD_DIR}/GITHUB_SETUP.md": "f521f9adee56199726703ae0418f1a3b20af27daae51b8ae68c4b816cd19e6aa",
    WORKFLOW_PATH: "064ece126518959225b85d4d7ace30fdf492c1553b337f8fe5d6e3c35bbc6baf",
    "AGENTS.md": "3ef8e6658dd7e2c09bf003594af099f1ffaf9ffec943f2130e8082c6bc45d377",
    "CLAUDE.md": "3ef8e6658dd7e2c09bf003594af099f1ffaf9ffec943f2130e8082c6bc45d377",
}
GATE_CHECK = "guardian-gate"
CONTEXT_DIR = f"{GUARD_DIR}/context"
STATE_DOCS = (f"{CONTEXT_DIR}/HANDOFF.md", f"{CONTEXT_DIR}/CURRENT_STATE.md")
CHECKPOINT_ID = re.compile(r"\d{8}T\d{6}Z-[0-9a-f]{8}")
TEST_TIMEOUT_SECONDS = 900
MAX_TRACKED_FILES = 20000
SECRET_NAME = re.compile(
    r"(?:\.env(?:\..+)?|.+\.(?:pem|key|p12|pfx|jks|keystore)|id_(?:rsa|dsa|ecdsa|ed25519))",
    re.IGNORECASE)
SECRET_TEMPLATE = re.compile(r"\.env\.(?:example|sample|template)", re.IGNORECASE)


# High-confidence credential shapes only: the gate blocks a pull request, so a
# pattern that often matches harmless text does not belong here.
GATE_PATTERNS = (
    ("PRIVATE_KEY", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA |PGP )?PRIVATE KEY")),
    ("STRIPE_SECRET_KEY", re.compile(r"\b(?:sk|rk)_live_[A-Za-z0-9]{20,}")),
    ("GITHUB_TOKEN", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9_]{30,}|github_pat_[A-Za-z0-9_]{40,})")),
    ("AWS_ACCESS_KEY", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("SLACK_TOKEN", re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{20,}")),
    ("SUPABASE_SECRET", re.compile(r"\bsb_secret_[A-Za-z0-9_-]{10,}")),
    ("ANTHROPIC_API_KEY", re.compile(r"\bsk-ant-[A-Za-z0-9_-]{24,}")),
    ("OPENAI_API_KEY", re.compile(r"\bsk-(?:proj|svcacct|admin)-[A-Za-z0-9_-]{32,}")),
)
GATE_JWT = re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.(eyJ[A-Za-z0-9_-]{16,})\.[A-Za-z0-9_-]{16,}")
IGNORE_FILE = ".hybrid-ignore.json"
MAX_DIFF_BYTES = 8 * 1024 * 1024
MAX_GATE_ISSUES = 20


class GuardianError(ValueError):
    """Misconfiguration or a blocked safety gate."""


def _run_git(root: Path, *args: str, allow_failure: bool = False) -> str:
    result = subprocess.run(["git", "-C", str(root), *args], capture_output=True,
                            text=True, timeout=30, check=False)
    if result.returncode and not allow_failure:
        raise GuardianError(f"git {' '.join(args[:2])} failed: {result.stderr.strip()[:220]}")
    return result.stdout.strip()


def _root(target: str | Path) -> Path:
    path = Path(target).expanduser().resolve(strict=True)
    if not path.is_dir():
        raise GuardianError("Target must be an existing directory")
    top = _run_git(path, "rev-parse", "--show-toplevel")
    if Path(top).resolve() != path:
        raise GuardianError("Target must be the top-level directory of its own Git repository")
    return path


def _safe_path(root: Path, relative: str) -> Path:
    rel = Path(relative)
    if not relative or rel.is_absolute() or any(part in (".", "..") for part in rel.parts):
        raise GuardianError("Unsafe relative path")
    candidate = root / rel
    current = root
    for part in rel.parts:
        current = current / part
        if current.is_symlink():
            raise GuardianError(f"Refusing symlink inside target: {relative}")
    if not candidate.resolve(strict=False).is_relative_to(root):
        raise GuardianError("Path escapes the repository")
    return candidate


def _json(data: dict) -> str:
    return json.dumps(data, indent=2, ensure_ascii=False, sort_keys=True) + "\n"


def _policy(mode: str, default_branch: str) -> dict:
    return {
        "schema_version": 1,
        "kind": "hybrid.guardian.policy.v1",
        "guardian_version": VERSION,
        "mode": mode,
        "default_branch": default_branch,
        "checkpoint_required_per_pr": mode != "guided",
        "checkpoint_content_hashes": True,
        "main_requires_github_ruleset": mode != "guided",
        "warnings": [
            "Local instructions alone cannot enforce every programmer or LLM.",
            "Enforcement requires a repository ruleset with the guardian-gate check.",
            "Admins/bypass actors may still change repository settings.",
            "Git checkpoints do not replace database, storage or infrastructure backups.",
        ],
    }


def _agent_instructions() -> str:
    return f"""\n{MARKER_START}
## Hybrid Guardian — mandatory project onboarding

Before proposing or editing code in this repository:
1. Read `{GUARD_DIR}/context/ARCHITECTURE.md`, `DECISIONS.md`,
   `CURRENT_STATE.md`, `HANDOFF.md`, and `{POLICY_PATH}`.
2. Confirm repository/branch/HEAD, current work, constraints, and existing PRs.
3. On a new feature branch run `python3 {GUARD_SCRIPT} onboard --target . --agent "your name/model" --acknowledge --apply`.
   This is a traceable acknowledgement, not proof of comprehension.
4. Treat product behavior, UX rules, data/permissions and approved decisions
   as protected constraints. Explain any intentional exception.
5. Work on a branch, not directly on `main`. Before a PR, update both
   `CURRENT_STATE.md` and `HANDOFF.md` to reflect code or configuration changes;
   record a checkpoint using the command in `{GUARD_DIR}/README.md`, and commit
   that checkpoint alongside the reviewed change. Repeat after further edits.
   `python3 {GUARD_SCRIPT} finish --target . --base-ref origin/main --note "what changed" --update-docs`
   previews all of that in one step and lists everything still missing.
   Record what changed and why, not PR numbers or "merge pending". Do not open
   a follow-up PR only to record that a PR was merged: Git already records it.
6. Run safe tests when authorized; report PASSED/FAILED/NOT_RUN without guessing.
7. Never commit secrets, run unknown scripts, publish private code, bypass a gate,
   merge, or deploy without the corresponding authorization.

The GitHub `guardian-gate` check compares changed-file hashes and checkpoint
records; a repository administrator must also enable main rulesets for a hard gate.
{MARKER_END}
"""


def _context_templates() -> dict[str, str]:
    d = f"{GUARD_DIR}/context"
    return {
        f"{d}/ARCHITECTURE.md": "# Architecture (project-owned)\n\nRecord modules, dependencies, entry points, database, deployments, and threat boundaries.\n\n**Status:** NOT_VERIFIED — fill from project evidence.\n",
        f"{d}/DECISIONS.md": "# Protected decisions and invariants\n\nRecord each accepted decision with date, owner, rationale, affected features, and acceptance tests.\n\n| Date | Decision | Why protected | Test or evidence |\n| --- | --- | --- | --- |\n",
        f"{d}/CURRENT_STATE.md": "# Current validated state\n\nDocument working features, known defects, branches/PRs, tests, deployed versions and unresolved risks.\n\n**Status:** NOT_VERIFIED — do not assume this document proves production state.\n",
        f"{d}/HANDOFF.md": "# Handoff for the next developer or AI agent\n\n## Last work\nNot yet recorded.\n\n## What must not regress\nSee DECISIONS.md.\n\n## Open work / blockers\nNot yet verified.\n\n## Next safe steps\nInspect Git state and create a branch before changes.\n",
        f"{GUARD_DIR}/README.md": f"""# Hybrid Guardian installed in this repository\n\nRead `{POLICY_PATH}`, all documents in `context/`, and the root `AGENTS.md`.\n\nCommands (no third-party Python modules needed):\n\n- Status: `python3 {GUARD_SCRIPT} status --target .`\n- Onboard agent: `python3 {GUARD_SCRIPT} onboard --target . --agent "Codex" --acknowledge --apply`
- Save checkpoint: `python3 {GUARD_SCRIPT} checkpoint --target . --base-ref origin/main --note 'what changed' --apply`\n- Verify PR: `python3 {GUARD_SCRIPT} verify --target . --base-ref origin/main`\n- Checkpoint, verify and commit together: `python3 {GUARD_SCRIPT} finish --target . --base-ref origin/main --note 'what changed' --apply`\n- Same, also appending the note to HANDOFF/CURRENT_STATE, running the tests and pushing the branch: add `--update-docs --run-tests --push`\n- List checkpoints: `python3 {GUARD_SCRIPT} history --target . --format text`\n- The gate also blocks a change that adds a credential-shaped value or a secret-like file (`.env`, `*.pem`); a reviewed false positive is recorded, with its reason, in `.hybrid-ignore.json`.\n- Go back to a checkpoint on a new branch (nothing is discarded): `python3 {GUARD_SCRIPT} restore --target . --checkpoint ID --apply`\n- Merge only when checks are green (needs `gh` and authorization): `python3 {GUARD_SCRIPT} merge --target . --pr NUMBER --apply`\n\nA checkpoint writes a **JSON metadata file**, not a Git commit or a backup.\nCommit and push your work and checkpoint to preserve it remotely.\nAutomatic merge protection requires GitHub repository rulesets configured by an admin.\nSee `GITHUB_SETUP.md`.\n""",
        f"{GUARD_DIR}/GITHUB_SETUP.md": """# Activate main-branch enforcement (repository administrator)\n\n1. Install this change in a PR and merge it after review.\n2. GitHub → Settings → Rules → Rulesets (or Branch protection) → create a rule targeting `main`.\n3. Require a pull request to merge; require approvals (and CODEOWNERS review for stricter governance).\n4. Require status check **`guardian-gate`** from workflow **Hybrid Guardian**.\n5. Block force pushes and deletions; ensure restrictions cover admins if supported.\n6. Review allowed bypass actors, merge queues, required checks, and repository plan limitations.\n7. Test with a safe PR that lacks a checkpoint: required check must fail and block merge.\n8. Enable versioned backups independently for databases, storage, and production configuration.\n\n**Crucial:** a generated workflow is not enforceable until a GitHub ruleset\nrequires its status check. Those with administrative/bypass privileges may\nstill alter protections. Rules are not installed remotely by the CLI.\n\n**Trust note:** PR code can modify its in-repository checker or workflow.\nConfigure CODEOWNERS protection for these paths and require trusted approval.\nFor stronger guarantees, move the check to a pinned external trusted action\nwhose execution and required check cannot be changed by the PR author.\n""",
    }


def _workflow(default_branch: str) -> str:
    return f"""name: Hybrid Guardian
on:
  pull_request:
    branches: [{default_branch}]
  workflow_dispatch:
permissions:
  contents: read
jobs:
  guardian:
    name: guardian-gate
    runs-on: ubuntu-latest
    timeout-minutes: 5
    steps:
      - uses: actions/checkout@v5
        with:
          fetch-depth: 0
          persist-credentials: false
      - uses: actions/setup-python@v6
        with:
          python-version: '3.11'
      - name: Verify protected project state
        env:
          HYBRID_BASE_SHA: ${{{{ github.event.pull_request.base.sha }}}}
        run: |
          if [ -n "$HYBRID_BASE_SHA" ]; then
            python3 {GUARD_SCRIPT} verify --target . --base-ref "$HYBRID_BASE_SHA" --ci
          else
            python3 {GUARD_SCRIPT} status --target .
          fi
"""


def _tracked_files(root: Path) -> list[str]:
    result = subprocess.run(["git", "-C", str(root), "ls-files", "-z"], capture_output=True,
                            timeout=30, check=False)
    if result.returncode:
        return []
    names = [p.decode("utf-8", "replace") for p in result.stdout.split(b"\x00") if p]
    return names[:MAX_TRACKED_FILES]


def _detected_context(root: Path) -> tuple[str, str]:
    """Starting notes from tracked file names and package metadata only.

    Nothing is executed and no source is interpreted; every line is a hint for
    the project owner to confirm, which is why both sections say NOT_VERIFIED.
    """
    files = _tracked_files(root)
    names = set(files)
    top = sorted({f.split("/", 1)[0] for f in files if "/" in f} - {GUARD_DIR, ".github"})
    signals = [label for label, markers in (
        ("Node.js", ("package.json",)), ("TypeScript", ("tsconfig.json",)),
        ("Next.js", ("next.config.js", "next.config.mjs", "next.config.ts")),
        ("Vite", ("vite.config.ts", "vite.config.js")),
        ("Python", ("pyproject.toml", "requirements.txt", "setup.py")),
        ("Supabase", ("supabase/config.toml",)), ("Docker", ("Dockerfile", "docker-compose.yml", "compose.yml")),
        ("Vercel", ("vercel.json",)),
    ) if any(m in names for m in markers)]
    scripts: list[str] = []
    package = root / "package.json"
    if "package.json" in names and package.is_file() and not package.is_symlink():
        try:
            if package.stat().st_size <= 256 * 1024:
                data = json.loads(package.read_text(encoding="utf-8"))
                found = data.get("scripts") if isinstance(data, dict) else None
                if isinstance(found, dict):
                    scripts = sorted(k for k in found if isinstance(k, str)
                                     and re.fullmatch(r"[\w:.-]{1,40}", k))[:20]
        except (OSError, ValueError):
            scripts = []
    migrations = sum(1 for f in files if f.endswith(".sql") and "migration" in f.lower())
    tests = sum(1 for f in files if re.search(r"(^|/)(tests?|__tests__)/|\.(test|spec)\.[jt]sx?$|(^|/)test_[^/]+\.py$", f))
    workflows = sorted(f.rsplit("/", 1)[-1] for f in files
                       if f.startswith(".github/workflows/") and f.endswith((".yml", ".yaml")))[:20]

    def listed(values: list[str]) -> str:
        return ", ".join(f"`{v}`" for v in values) if values else "none detected"

    module_lines: list[str] = []
    try:  # Available when run from a Hybrid Engine checkout; the copied script works without it.
        from hybrid_engine.archmap import build_map
        from hybrid_engine.quality import Corpus
        mapped = build_map(Corpus(root, files))
        module_lines = ["", "Largest modules (files / lines / files that access data):", ""]
        module_lines += [f"- `{m['name']}`: {m['files']} / {m['lines']} / {m['data_access_files']}"
                         for m in mapped["modules"][:12]]
        if mapped["dependencies"]:
            module_lines += ["", "Main dependencies between modules (imports):", ""]
            module_lines += [f"- `{d['from']}` → `{d['to']}`: {d['imports']}" for d in mapped["dependencies"][:10]]
        module_lines += ["", "Refresh with `hybrid map --target .` from a Hybrid Engine checkout."]
    except Exception:  # noqa: BLE001 - the map is an optional convenience, never a reason to fail an install.
        module_lines = []
    architecture = "\n".join([
        "", "## Detected at install (NOT_VERIFIED)", "",
        "Read from tracked file names and `package.json` script names only. Confirm, correct and expand.", "",
        f"- Stack signals: {', '.join(signals) or 'none detected'}",
        f"- Top-level folders: {listed(top[:30])}",
        f"- Package scripts: {listed(scripts)}",
        f"- SQL migration files: {migrations}",
        f"- Test files: {tests}",
        f"- CI workflows: {listed(workflows)}", *module_lines, "",
    ])
    state = "\n".join([
        "", "## Detected at install (NOT_VERIFIED)", "",
        f"- Branch: `{_run_git(root, 'branch', '--show-current', allow_failure=True) or 'detached'}`",
        f"- Commit: `{_run_git(root, 'rev-parse', '--verify', '--quiet', 'HEAD', allow_failure=True) or 'no commit yet'}`",
        f"- Tracked files: {len(files)}", "",
    ])
    return architecture, state


def _validate_branch(name: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9._/-]{1,80}", name) or name.startswith("-") or ".." in name:
        raise GuardianError("Invalid default branch name")
    return name


def _text_sha256(text: str) -> str:
    return hashlib.sha256(text.replace("\r\n", "\n").encode("utf-8")).hexdigest()


def _agent_section(text: str, label: str) -> str | None:
    if MARKER_START not in text and MARKER_END not in text:
        return None
    start, end = text.find(MARKER_START), text.find(MARKER_END)
    if text.count(MARKER_START) != 1 or text.count(MARKER_END) != 1 or start > end:
        raise GuardianError(f"Unbalanced existing guardian markers in {label}")
    return text[start:end + len(MARKER_END)]


def _managed_content(default_branch: str) -> dict[str, str]:
    """Content owned by Guardian; context, decisions and records are project-owned."""
    templates = _context_templates()
    section = _agent_section(_agent_instructions(), "template")
    return {
        GUARD_SCRIPT: Path(__file__).read_text(encoding="utf-8"),
        WORKFLOW_PATH: _workflow(default_branch),
        **{p: templates[p] for p in (f"{GUARD_DIR}/README.md", f"{GUARD_DIR}/GITHUB_SETUP.md")},
        **{doc: section for doc in AGENT_DOCS},
    }


def _manifest(managed: dict[str, str]) -> str:
    return _json({"schema_version": 1, "kind": "hybrid.guardian.manifest.v1",
                  "guardian_version": VERSION,
                  "managed_sha256": {p: _text_sha256(c) for p, c in managed.items()}})


def _build_install(root: Path, mode: str, default_branch: str, owner: str | None) -> dict[str, str]:
    if mode not in ("guided", "protected", "strict"):
        raise GuardianError("Unknown guardian mode")
    if mode == "strict" and not owner:
        raise GuardianError("Strict mode requires --owner @username for CODEOWNERS protection")
    files = {
        POLICY_PATH: _json(_policy(mode, default_branch)),
        GUARD_SCRIPT: Path(__file__).read_text(encoding="utf-8"),
        WORKFLOW_PATH: _workflow(default_branch),
        MANIFEST_PATH: _manifest(_managed_content(default_branch)),
        **_context_templates(),
    }
    architecture, state = _detected_context(root)
    files[f"{CONTEXT_DIR}/ARCHITECTURE.md"] += architecture
    files[f"{CONTEXT_DIR}/CURRENT_STATE.md"] += state
    if owner:
        if not re.fullmatch(r"@[A-Za-z0-9_-]{1,39}(?:/[A-Za-z0-9_-]{1,39})?", owner):
            raise GuardianError("Owner must be @username or @organization/team")
        block = (f"\n# HYBRID_GUARDIAN_OWNER_START\n"
                 f"/{GUARD_DIR}/ {owner}\n"
                 f"/.github/workflows/hybrid-guardian.yml {owner}\n"
                 f"/AGENTS.md {owner}\n"
                 "# HYBRID_GUARDIAN_OWNER_END\n")
        files[".github/CODEOWNERS"] = block
    for agent_doc in ("AGENTS.md", "CLAUDE.md"):
        dest = _safe_path(root, agent_doc)
        old = dest.read_text(encoding="utf-8") if dest.exists() else ""
        if MARKER_START not in old and MARKER_END not in old:
            files[agent_doc] = old.rstrip("\n") + "\n" + _agent_instructions()
        elif old.count(MARKER_START) != 1 or old.count(MARKER_END) != 1:
            raise GuardianError(f"Unbalanced existing guardian markers in {agent_doc}")
    return files


def _atomic_write(path: Path, value: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", newline="\n", dir=path.parent,
                                     prefix=".guardian-", delete=False) as tmp:
        name = tmp.name
        tmp.write(value)
        tmp.flush()
        os.fsync(tmp.fileno())
    try:
        if path.exists():
            os.chmod(name, path.stat().st_mode & 0o777)
        else:
            os.chmod(name, 0o644)
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def install(target: str, mode: str = "protected", default_branch: str = "main",
            owner: str | None = None, apply: bool = False) -> dict:
    root = _root(target)
    default_branch = _validate_branch(default_branch)
    desired = _build_install(root, mode, default_branch, owner)
    created, updated, conflicts = [], [], []
    for rel, content in desired.items():
        dest = _safe_path(root, rel)
        if dest.exists() and rel == ".github/CODEOWNERS" and owner:
            old = dest.read_text(encoding="utf-8")
            if "# HYBRID_GUARDIAN_OWNER_START" in old:
                if content.strip() not in old:
                    conflicts.append(rel)
                continue
            content = old.rstrip("\n") + "\n" + content
            desired[rel] = content
        if dest.is_dir():
            conflicts.append(rel)
        elif dest.is_file() and rel.startswith(CONTEXT_DIR + "/"):
            continue  # Project-owned once created; never compared or rewritten.
        elif dest.exists():
            old = dest.read_text(encoding="utf-8")
            if old != content:
                # Only two known agent instruction files (and opt-in CODEOWNERS)
                # may receive a marked, explicit section. Everything else is immutable.
                approved_append = (rel in ("AGENTS.md", "CLAUDE.md")
                                   and content == old.rstrip("\n") + "\n" + _agent_instructions())
                approved_owner = rel == ".github/CODEOWNERS" and owner is not None
                if approved_append or approved_owner:
                    updated.append(rel)
                else:
                    conflicts.append(rel)
        else:
            created.append(rel)
    if conflicts:
        raise GuardianError("Refusing to overwrite existing files: " + ", ".join(sorted(conflicts)))
    if apply:
        for rel in created + updated:
            _atomic_write(_safe_path(root, rel), desired[rel])
    return {"status": "INSTALLED" if apply else "PREVIEW", "mode": mode,
            "target": str(root), "new_files": sorted(created),
            "updated_files": sorted(updated),
            "unchanged_files": sorted(set(desired) - set(created) - set(updated)),
            "github_branch_ruleset": "MANUAL_ADMIN_SETUP_REQUIRED" if mode != "guided" else "OPTIONAL"}


def _version_tuple(value: object) -> tuple[int, ...]:
    if not isinstance(value, str) or not re.fullmatch(r"\d{1,4}\.\d{1,4}\.\d{1,4}", value):
        raise GuardianError("Invalid installed guardian version")
    return tuple(int(part) for part in value.split("."))


def _recorded_hashes(root: Path, installed: str, default_branch: str) -> dict[str, str]:
    path = _safe_path(root, MANIFEST_PATH)
    if path.is_file():
        data = json.loads(path.read_text(encoding="utf-8"))
        hashes = data.get("managed_sha256") if isinstance(data, dict) else None
        if data.get("kind") != "hybrid.guardian.manifest.v1" or not isinstance(hashes, dict):
            raise GuardianError("Invalid guardian manifest")
        return hashes
    return LEGACY_SHA256 if installed == "0.12.0" else {}


def upgrade(target: str, replace_customized: bool = False, apply: bool = False) -> dict:
    """Update only Guardian-owned files. Never touches context, records, mode or owners.

    A file edited by the project is reported and blocks the upgrade, unless its
    replacement is explicitly authorized.
    """
    root = _root(target)
    policy = _load_policy(root)
    installed = policy.get("guardian_version")
    if _version_tuple(installed) > _version_tuple(VERSION):
        raise GuardianError(f"Installed Guardian {installed} is newer than {VERSION}")
    default_branch = _validate_branch(str(policy.get("default_branch", "")))
    managed = _managed_content(default_branch)
    recorded = _recorded_hashes(root, installed, default_branch)
    legacy = recorded is LEGACY_SHA256
    writes, customized, skipped = {}, [], []
    for rel, new in managed.items():
        path = _safe_path(root, rel)
        full = path.read_text(encoding="utf-8") if path.is_file() else None
        old = full
        if rel in AGENT_DOCS:
            old = _agent_section(full, rel) if full is not None else None
            if old is None:  # The project removed or never had this section.
                skipped.append(rel)
                continue
        if old == new:
            continue
        if old is not None:
            known = old
            if legacy and rel == WORKFLOW_PATH:
                known = old.replace(f"branches: [{default_branch}]", "branches: [{BRANCH}]")
            if _text_sha256(known) != recorded.get(rel):
                customized.append(rel)
        writes[rel] = full.replace(old, new) if rel in AGENT_DOCS else new
    for rel, new in ((MANIFEST_PATH, _manifest(managed)),
                     (POLICY_PATH, _json({**policy, "guardian_version": VERSION}))):
        path = _safe_path(root, rel)
        if not path.is_file() or path.read_text(encoding="utf-8") != new:
            writes[rel] = new
    result = {"from_version": installed, "to_version": VERSION, "mode": policy["mode"],
              "files": sorted(writes), "customized_files": sorted(customized),
              "skipped_files": sorted(skipped)}
    if not writes:
        return {"status": "UP_TO_DATE", **result}
    if customized and not replace_customized:
        return {"status": "BLOCKED", **result,
                "issues": ["project changed Guardian files; review them, then use --replace-customized"]}
    if not apply:
        return {"status": "PREVIEW", **result}
    branch = _run_git(root, "branch", "--show-current")
    if not branch or branch == default_branch:
        raise GuardianError("Upgrade requires a feature branch, not the default branch or a detached HEAD")
    if _run_git(root, "status", "--porcelain", "--", *sorted(writes)):
        raise GuardianError("Commit or discard changes to Guardian files before upgrading")
    for rel, content in writes.items():
        _atomic_write(_safe_path(root, rel), content)
    return {"status": "UPGRADED", **result,
            "next": "Onboard, review git diff, then finish on this branch"}


def _git_status_paths(root: Path, base_ref: str, include_untracked: bool) -> list[str]:
    # Use the merge-base for comparisons across PRs and local feature branches.
    base = _run_git(root, "merge-base", base_ref, "HEAD")
    result = subprocess.run(["git", "-C", str(root), "diff", "--name-only", "--no-renames",
                             "-z", "--diff-filter=ACDMRT", base],
                            capture_output=True, timeout=30, check=False)
    if result.returncode:
        raise GuardianError("Unable to determine changed paths")
    paths = {p.decode("utf-8", "surrogateescape") for p in result.stdout.split(b"\x00") if p}
    if include_untracked:
        result = subprocess.run(["git", "-C", str(root), "ls-files", "--others",
                                 "--exclude-standard", "-z"],
                                capture_output=True, timeout=30, check=False)
        if result.returncode:
            raise GuardianError("Unable to enumerate untracked paths")
        paths.update(p.decode("utf-8", "surrogateescape") for p in result.stdout.split(b"\x00") if p)
    return sorted(p for p in paths if not p.startswith(CHECKPOINT_DIR + "/"))


def _path_hash(paths: list[str]) -> str:
    return hashlib.sha256("\n".join(paths).encode("utf-8", "surrogateescape")).hexdigest()


def _hash_files(root: Path, paths: list[str]) -> dict[str, str]:
    if len(paths) > MAX_CHANGED_FILES:
        raise GuardianError(f"Checkpoint exceeds {MAX_CHANGED_FILES} changed files")
    out = {}
    total = 0
    for rel in paths:
        path = _safe_path(root, rel)
        if not path.exists():
            out[rel] = "DELETED"
            continue
        if not path.is_file():
            raise GuardianError(f"Non-file in change set: {rel}")
        size = path.stat().st_size
        total += size
        if size > MAX_FILE_BYTES or total > MAX_TOTAL_BYTES:
            raise GuardianError("Checkpoint content hashing budget exhausted")
        digest = hashlib.sha256()
        with path.open("rb") as inp:
            while chunk := inp.read(1024 * 1024):
                digest.update(chunk)
        out[rel] = digest.hexdigest()
    return out


def _load_policy(root: Path) -> dict:
    path = _safe_path(root, POLICY_PATH)
    if not path.is_file():
        raise GuardianError("Guardian not installed (missing policy.json)")
    p = json.loads(path.read_text(encoding="utf-8"))
    if p.get("kind") != "hybrid.guardian.policy.v1" or p.get("mode") not in ("guided", "protected", "strict"):
        raise GuardianError("Invalid guardian policy")
    return p


def _onboarding_paths(root: Path, base_ref: str | None = None,
                      include_untracked: bool = True) -> list[str]:
    if base_ref is not None:
        changed = _all_changed_paths(root, base_ref, ci=not include_untracked)
        return sorted(p for p in changed if p.startswith(ONBOARD_DIR + "/")
                      and p.endswith(".json"))
    directory = _safe_path(root, ONBOARD_DIR)
    return sorted(str(p.relative_to(root)).replace(os.sep, "/") for p in directory.glob("*.json")) \
        if directory.exists() else []


def onboard(target: str, agent: str, acknowledge: bool = False,
            apply: bool = False) -> dict:
    """A traceable acknowledgment that the actor was shown the context contract.

    It does not certify understanding or authenticate the actor's identity.
    """
    root = _root(target)
    _load_policy(root)
    if not agent.strip() or len(agent) > 120:
        raise GuardianError("Agent name is required (max 120 characters)")
    if not acknowledge:
        raise GuardianError("Read project context and pass --acknowledge explicitly")
    names = [POLICY_PATH, *[p for p in _context_templates()
                            if p.endswith(".md") and "/context/" in p]]
    fingerprints = {}
    for rel in sorted(names):
        path = _safe_path(root, rel)
        if not path.is_file():
            raise GuardianError(f"Missing context file: {rel}")
        fingerprints[rel] = hashlib.sha256(path.read_bytes()).hexdigest()
    now = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    identifier = now.replace(":", "").replace("-", "") + "-" + secrets.token_hex(4)
    record = {
        "schema_version": 1,
        "kind": "hybrid.guardian.onboarding.v1",
        "id": identifier,
        "created_at": now,
        "agent_declared": agent.strip(),
        "source_head_at_entry": _run_git(root, "rev-parse", "HEAD"),
        "context_sha256": fingerprints,
        "attestation": "I was shown the policy, architecture, decisions, state and handoff",
        "identity_verified": False,
        "understanding_verified": False,
    }
    rel = f"{ONBOARD_DIR}/{identifier}.json"
    if apply:
        _atomic_write(_safe_path(root, rel), _json(record))
    return {"status": "RECORDED_LOCALLY" if apply else "PREVIEW", "path": rel,
            "agent": record["agent_declared"],
            "caveat": "Acknowledgement only; not authenticated proof of understanding"}


def save_checkpoint(target: str, base_ref: str, note: str, agent: str = "unspecified",
                    tests: str = "NOT_RUN", apply: bool = False,
                    tests_evidence: dict | None = None) -> dict:
    root = _root(target)
    _load_policy(root)
    if not note.strip():
        raise GuardianError("Checkpoint note cannot be empty")
    if tests not in ("PASSED", "FAILED", "NOT_RUN"):
        raise GuardianError("Tests must be PASSED, FAILED, or NOT_RUN")
    paths = _git_status_paths(root, base_ref, include_untracked=True)
    if not paths:
        raise GuardianError("No changes to record")
    onboarding_paths = _onboarding_paths(root, base_ref=base_ref, include_untracked=True)
    policy = _load_policy(root)
    onboard_id = None
    if onboarding_paths:
        onboarding_path = _safe_path(root, onboarding_paths[-1])
        if onboarding_path.is_file():
            record = json.loads(onboarding_path.read_text(encoding="utf-8"))
            if record.get("kind") == "hybrid.guardian.onboarding.v1":
                onboard_id = record.get("id")
                if agent == "unspecified":
                    agent = record.get("agent_declared", agent)
    if policy["mode"] in ("protected", "strict") and not onboard_id:
        raise GuardianError("No new onboarding record; run guardian onboard --acknowledge --apply")
    hashes = _hash_files(root, paths)
    now = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    checkpoint = {
        "schema_version": 1,
        "kind": "hybrid.guardian.checkpoint.v1",
        "id": now.replace(":", "").replace("-", "") + "-" + secrets.token_hex(4),
        "created_at": now,
        "base_ref": base_ref,
        "base_sha": _run_git(root, "merge-base", base_ref, "HEAD"),
        "head_at_creation": _run_git(root, "rev-parse", "HEAD"),
        "note": note.strip(),
        "agent": agent.strip() or "unspecified",
        "onboarding_id": onboard_id,
        "tests": tests,
        # "declared" is a statement by the author; "executed_by_guardian" records a real run.
        "tests_source": "executed_by_guardian" if tests_evidence else "declared",
        **({"tests_evidence": tests_evidence} if tests_evidence else {}),
        "changed_paths": paths,
        "changed_paths_sha256": _path_hash(paths),
        "content_sha256": hashes,
        "limitations": "Checkpoint stores only metadata and hashes. Commit and push your branch to preserve changes.",
    }
    rel = f"{CHECKPOINT_DIR}/{checkpoint['id']}.json"
    if apply:
        dest = _safe_path(root, rel)
        if dest.exists():
            raise GuardianError("Checkpoint already exists")
        _atomic_write(dest, _json(checkpoint))
    return {"status": "SAVED_LOCALLY" if apply else "PREVIEW", "path": rel,
            "changed_files": len(paths), "tests": tests,
            "next": "git add your changes and the checkpoint; git commit and push the branch"}


def verify(target: str, base_ref: str, ci: bool = False) -> dict:
    root = _root(target)
    policy = _load_policy(root)
    required = [GUARD_SCRIPT, ".github/workflows/hybrid-guardian.yml", "AGENTS.md",
                *list(_context_templates())]
    missing = [p for p in required if not _safe_path(root, p).is_file()]
    paths = _git_status_paths(root, base_ref, include_untracked=not ci)
    changed_checkpoints = sorted(p for p in _all_changed_paths(root, base_ref, ci)
                                 if p.startswith(CHECKPOINT_DIR + "/") and p.endswith(".json"))
    changed_onboarding = _onboarding_paths(root, base_ref=base_ref,
                                           include_untracked=not ci)
    onboarding_ids = set()
    for rel in changed_onboarding:
        try:
            record = json.loads(_safe_path(root, rel).read_text(encoding="utf-8"))
            if record.get("kind") == "hybrid.guardian.onboarding.v1" and record.get("id") == Path(rel).stem:
                onboarding_ids.add(record["id"])
        except (OSError, ValueError, TypeError, json.JSONDecodeError):
            continue
    valid = []
    for rel in changed_checkpoints:
        path = _safe_path(root, rel)
        if not path.is_file():
            continue
        try:
            check = json.loads(path.read_text(encoding="utf-8"))
            if check.get("kind") != "hybrid.guardian.checkpoint.v1":
                continue
            if policy["mode"] in ("protected", "strict") and check.get("onboarding_id") not in onboarding_ids:
                continue
            if check.get("changed_paths") != paths or check.get("changed_paths_sha256") != _path_hash(paths):
                continue
            if check.get("content_sha256") != _hash_files(root, paths):
                continue
            if not check.get("note") or check.get("tests") not in ("PASSED", "FAILED", "NOT_RUN"):
                continue
            valid.append(rel)
        except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError):
            continue
    issues = []
    if missing:
        issues.append("missing guardian files: " + ", ".join(missing))
    if policy["mode"] in ("protected", "strict") and paths and not onboarding_ids:
        issues.append("no new agent onboarding record in this change")
    if policy["mode"] in ("protected", "strict") and paths and not valid:
        issues.append("no matching new checkpoint for current changed paths/content")
    # An incoming developer must leave state and handoff updated with the change.
    # This can enforce the presence of updated docs, not their semantic quality.
    substantive = [p for p in paths if not p.startswith(GUARD_DIR + "/")
                   and p not in ("AGENTS.md", "CLAUDE.md")]
    if policy["mode"] in ("protected", "strict") and substantive:
        for rel in (f"{GUARD_DIR}/context/HANDOFF.md",
                    f"{GUARD_DIR}/context/CURRENT_STATE.md"):
            if rel not in paths:
                issues.append(f"handoff/state document not updated in this change: {rel}")
    if paths and policy.get("secret_gate", True) is not False:
        issues.extend(_introduced_secrets(root, base_ref, ci))
    if policy["mode"] == "strict" and valid:
        for rel in valid:
            c = json.loads(_safe_path(root, rel).read_text(encoding="utf-8"))
            if c["tests"] == "FAILED":
                issues.append("strict mode rejects checkpoint with FAILED tests")
                break
    return {
        "status": "BLOCKED" if issues else "PASSED",
        "mode": policy["mode"], "target": str(root),
        "changed_files": len(paths), "onboarding_candidates": changed_onboarding,
        "checkpoint_candidates": changed_checkpoints,
        "valid_checkpoints": valid, "missing_files": missing, "issues": issues,
        "protection": "LOCAL_CHECK_ONLY; enforce main via GitHub ruleset requiring guardian-gate",
        "runtime_tests": "NOT_RUN",
    }


def _gate_exceptions(root: Path) -> list[tuple[str, str]]:
    """Justified exceptions the project declared; the same file the audit reads."""
    try:
        path = _safe_path(root, IGNORE_FILE)
        if not path.is_file() or path.is_symlink() or path.stat().st_size > 64 * 1024:
            return []
        entries = json.loads(path.read_text(encoding="utf-8")).get("ignore", [])
    except (OSError, ValueError, AttributeError, GuardianError):
        return []
    found = []
    for entry in entries if isinstance(entries, list) else []:
        if (isinstance(entry, dict) and isinstance(entry.get("rule"), str) and isinstance(entry.get("path"), str)
                and isinstance(entry.get("reason"), str) and len(entry["reason"].strip()) >= 10
                and entry["path"].strip("*/")):
            found.append((entry["rule"], entry["path"]))
    return found


def _excepted(exceptions: list[tuple[str, str]], rule: str, path: str) -> bool:
    for wanted, pattern in exceptions:
        if wanted in ("*", rule) and (path.startswith(pattern[:-2]) if pattern.endswith("/**")
                                      else fnmatch.fnmatchcase(path, pattern)):
            return True
    return False


def _credential_rule(line: str) -> str | None:
    for rule, pattern in GATE_PATTERNS:
        if pattern.search(line):
            return rule
    for match in GATE_JWT.finditer(line):
        payload = match.group(1)
        try:
            decoded = base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)).replace(b" ", b"")
        except (ValueError, binascii.Error):
            continue
        if b'"role":"service_role"' in decoded:
            return "SUPABASE_SERVICE_ROLE_JWT"
    return None


def _introduced_secrets(root: Path, base_ref: str, ci: bool) -> list[str]:
    """Credentials or secret files that this change adds. Values are never reported.

    Only added lines are examined, so text that was already in the repository
    does not block later work. Nothing is executed and no file outside the diff
    is read, except untracked files in a local (non-CI) check.
    """
    base = _run_git(root, "merge-base", base_ref, "HEAD")
    exceptions = _gate_exceptions(root)
    issues: list[str] = []
    added = subprocess.run(["git", "-C", str(root), "diff", "--name-only", "--no-renames", "-z",
                            "--diff-filter=A", base], capture_output=True, timeout=30, check=False)
    new_files = {p.decode("utf-8", "surrogateescape") for p in added.stdout.split(b"\x00") if p}
    untracked: list[str] = []
    if not ci:
        listing = subprocess.run(["git", "-C", str(root), "ls-files", "--others", "--exclude-standard", "-z"],
                                 capture_output=True, timeout=30, check=False)
        untracked = [p.decode("utf-8", "surrogateescape") for p in listing.stdout.split(b"\x00") if p]
        new_files.update(untracked)
    for rel in sorted(new_files):
        if _looks_secret(rel) and not _excepted(exceptions, "SECRET_FILE", rel):
            issues.append(f"secret-like file added by this change: {rel} (SECRET_FILE); "
                          "keep it out of Git and add an ignore rule")
    diff = subprocess.run(["git", "-C", str(root), "diff", "-U0", "--no-color", "--no-ext-diff", "--no-renames",
                           "--diff-filter=AM", base, "--", ".", f":(exclude){GUARD_DIR}"],
                          capture_output=True, timeout=60, check=False)
    if diff.returncode:
        raise GuardianError("Unable to read the change for the credential gate")
    if len(diff.stdout) > MAX_DIFF_BYTES:
        return issues + ["change too large for the credential gate (over 8 MB of diff); split it"]
    current, number = "", 0
    seen: set[tuple[str, str]] = set()

    def check(rel: str, line_number: int, text: str) -> None:
        if len(issues) >= MAX_GATE_ISSUES or len(text) > 4000:
            return
        rule = _credential_rule(text)
        if rule and (rel, rule) not in seen and not _excepted(exceptions, rule, rel):
            seen.add((rel, rule))
            issues.append(f"possible credential introduced: {rel}:{line_number} ({rule}); remove it and rotate the "
                          f"value if it is real, or record a justified exception in {IGNORE_FILE}")

    for raw in diff.stdout.decode("utf-8", "replace").split("\n"):
        if raw.startswith("+++ "):
            current = raw[6:] if raw.startswith("+++ b/") else ""
        elif raw.startswith("@@"):
            match = re.match(r"@@ -\d+(?:,\d+)? \+(\d+)", raw)
            number = int(match.group(1)) if match else 0
        elif raw.startswith("+") and current:
            check(current, number, raw[1:])
            number += 1
    for rel in untracked:
        if rel.startswith(GUARD_DIR + "/"):
            continue
        try:
            path = _safe_path(root, rel)
            if path.is_symlink() or not path.is_file() or path.stat().st_size > 512 * 1024:
                continue
            content = path.read_bytes()
        except (OSError, GuardianError):
            continue
        if b"\x00" in content:
            continue
        for line_number, text in enumerate(content.decode("utf-8", "replace").split("\n"), 1):
            check(rel, line_number, text)
    return issues


def _all_changed_paths(root: Path, base_ref: str, ci: bool) -> list[str]:
    base = _run_git(root, "merge-base", base_ref, "HEAD")
    command = ["git", "-C", str(root), "diff", "--name-only", "--no-renames", "-z",
               "--diff-filter=ACDMRT", base]
    diff = subprocess.run(command, capture_output=True, timeout=30, check=False)
    if diff.returncode:
        raise GuardianError("Unable to determine changed paths")
    paths = {v.decode("utf-8", "surrogateescape") for v in diff.stdout.split(b"\x00") if v}
    if not ci:
        result = subprocess.run(["git", "-C", str(root), "ls-files", "--others",
                                 "--exclude-standard", "-z"], capture_output=True,
                                check=False, timeout=30)
        if result.returncode:
            raise GuardianError("Unable to enumerate untracked paths")
        paths.update(p.decode("utf-8", "surrogateescape") for p in result.stdout.split(b"\x00") if p)
    return sorted(paths)


def _looks_secret(path: str) -> bool:
    name = path.rsplit("/", 1)[-1]
    return bool(SECRET_NAME.fullmatch(name)) and not SECRET_TEMPLATE.fullmatch(name)


def _detect_test_command(root: Path) -> list[str] | None:
    """Recognize a conventional test entry point; never guess an arbitrary script."""
    package = root / "package.json"
    if package.is_file() and not package.is_symlink():
        try:
            scripts = json.loads(package.read_text(encoding="utf-8")).get("scripts", {})
        except (OSError, ValueError, AttributeError):
            scripts = {}
        script = scripts.get("test") if isinstance(scripts, dict) else None
        if isinstance(script, str) and script.strip() and "no test specified" not in script:
            return ["npm", "test"]
    pyproject = root / "pyproject.toml"
    has_pytest = (root / "pytest.ini").is_file()
    if pyproject.is_file() and not has_pytest:
        try:
            has_pytest = "[tool.pytest" in pyproject.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            has_pytest = False
    if has_pytest:
        return [sys.executable, "-m", "pytest", "-q"]
    if (root / "tests").is_dir() and any((root / name).exists()
                                         for name in ("pyproject.toml", "requirements.txt", "setup.py")):
        return [sys.executable, "-m", "unittest", "discover", "-s", "tests"]
    return None


def _run_project_tests(root: Path, command: list[str]) -> tuple[dict, str]:
    """Run the project's own tests on explicit request; output is never stored."""
    started = time.monotonic()
    try:
        result = subprocess.run(command, cwd=root, capture_output=True, text=True,
                                errors="replace", timeout=TEST_TIMEOUT_SECONDS, check=False)
        code, tail = result.returncode, (result.stdout + result.stderr)[-1500:]
    except FileNotFoundError:
        raise GuardianError(f"Test command not found: {command[0]}") from None
    except subprocess.TimeoutExpired:
        code, tail = -1, f"timed out after {TEST_TIMEOUT_SECONDS} seconds"
    evidence = {"command": command, "exit_code": code,
                "duration_seconds": round(time.monotonic() - started, 1),
                "executed_by": "guardian"}
    return evidence, tail


def _preflight(root: Path, policy: dict, base_ref: str, update_docs: bool) -> tuple[list[str], list[str]]:
    """Everything the gate would reject, reported together with how to fix it."""
    issues, fixes = [], []
    if policy["mode"] == "guided":
        return issues, fixes
    paths = _git_status_paths(root, base_ref, include_untracked=True)
    if not paths:
        return issues, fixes
    if not _onboarding_paths(root, base_ref=base_ref, include_untracked=True):
        issues.append("no new agent onboarding record in this change")
        fixes.append(f'python3 {GUARD_SCRIPT} onboard --target . --agent "YOUR NAME OR MODEL" '
                     "--acknowledge --apply   (after reading the context documents)")
    substantive = [p for p in paths if not p.startswith(GUARD_DIR + "/") and p not in AGENT_DOCS]
    missing = [rel for rel in STATE_DOCS if rel not in paths]
    if substantive and missing and not update_docs:
        issues.extend(f"handoff/state document not updated in this change: {rel}" for rel in missing)
        fixes.append("Edit those documents, or repeat finish with --update-docs to append the note to them")
    if policy.get("secret_gate", True) is not False:
        introduced = _introduced_secrets(root, base_ref, ci=False)
        if introduced:
            issues.extend(introduced)
            fixes.append("Remove the credential or secret file from the change before finishing")
    return issues, fixes


def _append_note(root: Path, note: str, agent: str) -> dict[Path, bytes]:
    """Append a dated entry to the handoff and state documents; return the originals."""
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    entry = f"\n### {stamp} — {agent.strip() or 'unspecified'}\n\n{note.strip()}\n"
    originals = {}
    for rel in STATE_DOCS:
        path = _safe_path(root, rel)
        if not path.is_file():
            raise GuardianError(f"Missing context file: {rel}")
        originals[path] = path.read_bytes()
        text = originals[path].decode("utf-8")
        if "## Work log" not in text:
            text = text.rstrip("\n") + "\n\n## Work log\n"
        _atomic_write(path, text.rstrip("\n") + "\n" + entry)
    return originals


def _push(root: Path, branch: str) -> dict:
    try:
        result = subprocess.run(["git", "-C", str(root), "push", "-u", "origin", branch],
                                capture_output=True, text=True, timeout=180, check=False)
    except subprocess.TimeoutExpired:
        return {"pushed": False, "push_error": "git push timed out; the commit is still local"}
    if result.returncode:
        return {"pushed": False, "push_error": (result.stderr or result.stdout).strip()[-220:]}
    return {"pushed": True}


def finish(target: str, base_ref: str, note: str, agent: str = "unspecified",
           tests: str = "NOT_RUN", message: str | None = None,
           include_untracked: bool = False, apply: bool = False, *,
           update_docs: bool = False, run_tests: bool = False,
           test_command: str | None = None, push: bool = False) -> dict:
    """Checkpoint, verify and commit in one step; push only on request.

    A failed gate leaves no checkpoint, document entry, staged change or commit
    behind. The default branch is never committed to or pushed.
    """
    root = _root(target)
    policy = _load_policy(root)
    branch = _run_git(root, "branch", "--show-current")
    if not branch or branch == policy["default_branch"]:
        raise GuardianError("Finish requires a feature branch, not the default branch or a detached HEAD")
    if _run_git(root, "ls-files", "--unmerged"):
        raise GuardianError("Resolve merge conflicts before finishing")
    if not note.strip():
        raise GuardianError("Checkpoint note cannot be empty")
    committed = set(_all_changed_paths(root, base_ref, ci=True))
    everything = _all_changed_paths(root, base_ref, ci=False)
    secret_paths = [p for p in everything if _looks_secret(p) and (root / p).exists()]
    if secret_paths:
        raise GuardianError("Possible secret files in this change: " + ", ".join(secret_paths[:10]))
    untracked = [p for p in everything if p not in committed
                 and not p.startswith((CHECKPOINT_DIR + "/", ONBOARD_DIR + "/"))]
    if untracked and not include_untracked:
        raise GuardianError("Untracked files need review; remove them or pass --include-untracked: "
                            + ", ".join(untracked[:10]))
    dirty = _run_git(root, "status", "--porcelain")
    if not dirty and verify(target, base_ref, ci=True)["status"] == "PASSED":
        done = {"status": "UP_TO_DATE", "branch": branch, "head": _run_git(root, "rev-parse", "HEAD")}
        if push and apply:
            done.update(_push(root, branch))
        return done
    issues, fixes = _preflight(root, policy, base_ref, update_docs)
    if issues:
        return {"status": "BLOCKED", "branch": branch, "issues": issues, "next": fixes,
                "committed": False}
    command = None
    if run_tests or test_command:
        try:
            command = shlex.split(test_command) if test_command else _detect_test_command(root)
        except ValueError:
            raise GuardianError("Unbalanced quotes in --test-command") from None
        if not command:
            raise GuardianError("No recognized test command; pass --test-command \"...\"")
    if not apply:
        saved = save_checkpoint(target, base_ref, note, agent, tests, apply=False)
        return {"status": "PREVIEW", "branch": branch, "changed_files": saved["changed_files"],
                "untracked_files": untracked, "tests": "WILL_RUN" if command else tests,
                "test_command": command, "update_docs": update_docs, "push": push,
                "next": "Repeat with --apply to record the checkpoint and commit"}
    evidence = None
    if command:
        evidence, tail = _run_project_tests(root, command)
        tests = "PASSED" if evidence["exit_code"] == 0 else "FAILED"
        if tests == "FAILED":
            return {"status": "BLOCKED", "branch": branch, "committed": False, "tests": tests,
                    "tests_evidence": evidence, "output_tail": tail,
                    "issues": ["project tests failed; nothing was recorded or committed"],
                    "next": ["Fix the failing tests and run finish again"]}
        # "git add -A" follows; files the test run produced must be reviewed first.
        produced = [p for p in _all_changed_paths(root, base_ref, ci=False)
                    if p not in committed and p not in untracked
                    and not p.startswith((CHECKPOINT_DIR + "/", ONBOARD_DIR + "/"))]
        if produced:
            return {"status": "BLOCKED", "branch": branch, "committed": False, "tests": tests,
                    "issues": ["the test run created untracked files: " + ", ".join(produced[:10])],
                    "next": ["Add them to .gitignore or remove them, then run finish again"]}
    if agent == "unspecified":  # Same resolution the checkpoint uses.
        for rel in reversed(_onboarding_paths(root, base_ref=base_ref, include_untracked=True)):
            try:
                record = json.loads(_safe_path(root, rel).read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if isinstance(record, dict) and record.get("kind") == "hybrid.guardian.onboarding.v1":
                agent = str(record.get("agent_declared", agent))
                break
    originals = _append_note(root, note, agent) if update_docs else {}

    def undo(checkpoint: Path | None) -> None:
        if checkpoint is not None:
            checkpoint.unlink(missing_ok=True)
        for path, content in originals.items():
            path.write_bytes(content)

    try:
        saved = save_checkpoint(target, base_ref, note, agent, tests, apply=True,
                                tests_evidence=evidence)
    except (GuardianError, OSError, subprocess.SubprocessError):
        undo(None)
        raise
    checkpoint_path = _safe_path(root, saved["path"])
    try:
        check = verify(target, base_ref)
    except (GuardianError, OSError, subprocess.SubprocessError):
        undo(checkpoint_path)
        raise
    if check["status"] != "PASSED":
        undo(checkpoint_path)
        return {"status": "BLOCKED", "branch": branch, "issues": check["issues"],
                "committed": False}
    _run_git(root, "add", "-A", "--", ".")
    commit = subprocess.run(["git", "-C", str(root), "commit", "-m", (message or note).strip()],
                            capture_output=True, text=True, timeout=300, check=False)
    if commit.returncode:
        raise GuardianError("git commit failed; changes and checkpoint remain staged: "
                            + (commit.stderr or commit.stdout).strip()[:220])
    # Commit hooks may rewrite files, so check what was really committed.
    final = verify(target, base_ref, ci=True)
    if _run_git(root, "status", "--porcelain"):
        final["issues"].append("working tree changed during commit; review and finish again")
    result = {"status": "BLOCKED" if final["issues"] else "COMMITTED", "branch": branch,
              "head": _run_git(root, "rev-parse", "HEAD"), "checkpoint": saved["path"],
              "tests": tests, "tests_source": "executed_by_guardian" if evidence else "declared",
              "issues": final["issues"], "committed": True,
              "next": "Review and push the branch"}
    if evidence:
        result["tests_evidence"] = evidence
    if push and not final["issues"]:
        result.update(_push(root, branch))
        result["next"] = ("Open or update the pull request" if result["pushed"]
                          else "Fix the push error, then run: git push -u origin " + branch)
    return result


def _checkpoint_commit(root: Path, rel: str, everywhere: bool = False) -> str:
    args = ["log", "--diff-filter=A", "--format=%H", "-1"]
    return _run_git(root, *args, *(["--all"] if everywhere else []), "--", rel, allow_failure=True)


def history(target: str, limit: int = 50) -> dict:
    """List recorded checkpoints, newest first, with the commit that saved each."""
    root = _root(target)
    _load_policy(root)
    directory = _safe_path(root, CHECKPOINT_DIR)
    names = sorted((p.name for p in directory.glob("*.json")), reverse=True) if directory.is_dir() else []
    # One walk of the history gives each checkpoint's commit and a reliable order:
    # IDs created within the same second differ only by a random suffix.
    log = _run_git(root, "log", "--diff-filter=A", "--name-only", "--format=commit %H",
                   "--", CHECKPOINT_DIR, allow_failure=True)
    commits: dict[str, str] = {}
    current = ""
    for line in log.splitlines():
        if line.startswith("commit "):
            current = line[7:].strip()
        elif line.strip() and current:
            commits.setdefault(line.strip().rsplit("/", 1)[-1], current)
    rank = {name: position for position, name in enumerate(commits)}
    names.sort(key=lambda name: (name in rank, rank.get(name, 0)))  # Uncommitted first, then newest commit.
    entries = []
    for name in names[:max(1, min(limit, 500))]:
        rel = f"{CHECKPOINT_DIR}/{name}"
        try:
            data = json.loads(_safe_path(root, rel).read_text(encoding="utf-8"))
        except (OSError, ValueError, GuardianError):
            continue
        if not isinstance(data, dict) or data.get("kind") != "hybrid.guardian.checkpoint.v1":
            continue
        commit = commits.get(name, "")
        entries.append({
            "id": name[:-5], "created_at": data.get("created_at"),
            "note": str(data.get("note", ""))[:300], "agent": str(data.get("agent", ""))[:120],
            "tests": data.get("tests"), "tests_source": data.get("tests_source", "declared"),
            "changed_files": len(data.get("changed_paths", [])),
            "commit": commit or None, "restorable": bool(commit),
        })
    return {"status": "OK", "total": len(names), "shown": len(entries), "checkpoints": entries,
            "note": "Checkpoints are metadata; the commit holds the files. Uncommitted checkpoints cannot be restored."}


def history_text(result: dict) -> str:
    lines = [f"{result['shown']} of {result['total']} checkpoints (newest first)"]
    for item in result["checkpoints"]:
        commit = item["commit"][:10] if item["commit"] else "uncommitted"
        tests = f"{item['tests']}{'*' if item['tests_source'] == 'executed_by_guardian' else ''}"
        lines.append(f"{item['id']}  {commit:<11} {tests:<8} {item['agent']}: {' '.join(item['note'].split())}")
    lines.append("* tests executed by Guardian; otherwise declared by the author")
    return "\n".join(lines) + "\n"


def restore(target: str, checkpoint: str, apply: bool = False) -> dict:
    """Open a new branch at the commit that saved a checkpoint.

    Nothing is reset, deleted or rewritten: the current branch stays as it is,
    and going back is one ``git switch``.
    """
    root = _root(target)
    _load_policy(root)
    if not CHECKPOINT_ID.fullmatch(checkpoint):
        raise GuardianError("Invalid checkpoint ID; list them with: history")
    rel = f"{CHECKPOINT_DIR}/{checkpoint}.json"
    commit = _checkpoint_commit(root, rel, everywhere=True)
    if not re.fullmatch(r"[0-9a-f]{40,64}", commit):
        raise GuardianError("No commit contains this checkpoint; it was never committed or does not exist")
    new_branch = f"restore/{checkpoint}"
    if _run_git(root, "rev-parse", "--verify", "--quiet", f"refs/heads/{new_branch}", allow_failure=True):
        raise GuardianError(f"Branch {new_branch} already exists; switch to it with: git switch {new_branch}")
    previous = _run_git(root, "branch", "--show-current") or _run_git(root, "rev-parse", "HEAD")
    result = {"checkpoint": checkpoint, "commit": commit, "new_branch": new_branch,
              "current_branch": previous,
              "effect": "Creates a new branch at that commit; no branch or commit is changed or removed"}
    if not apply:
        return {"status": "PREVIEW", **result, "next": "Repeat with --apply to create and switch to the branch"}
    if _run_git(root, "status", "--porcelain"):
        raise GuardianError("Commit or stash your current changes before restoring a checkpoint")
    _run_git(root, "switch", "-c", new_branch, commit)
    return {"status": "RESTORED", **result, "next": f"To return: git switch {previous}"}


def _gh_api(path: str, *args: str) -> dict:
    try:
        result = subprocess.run(["gh", "api", path, *args], capture_output=True, text=True,
                                timeout=60, check=False)
    except FileNotFoundError:
        raise GuardianError("GitHub CLI (gh) is required for merge") from None
    if result.returncode:
        raise GuardianError("GitHub request failed: " + result.stderr.strip()[:220])
    data = json.loads(result.stdout)
    if not isinstance(data, dict):
        raise GuardianError("Unexpected GitHub response")
    return data


def _merge_issues(pr: dict, checks: dict, statuses: dict, default_branch: str) -> list[str]:
    issues = []
    if pr.get("state") != "open":
        issues.append("PR is not open")
    if pr.get("draft") is not False:
        issues.append("PR is still a draft")
    if pr.get("base", {}).get("ref") != default_branch:
        issues.append("PR does not target the protected default branch")
    if pr.get("mergeable") is not True:
        issues.append("PR has conflicts or GitHub has not computed mergeability yet")
    runs = checks.get("check_runs", [])
    if checks.get("total_count", 0) > len(runs):
        issues.append("too many checks to evaluate safely")
    gates = [r for r in runs if r.get("name") == GATE_CHECK
             and (r.get("app") or {}).get("slug") == "github-actions"]
    if not gates:
        issues.append(f"{GATE_CHECK} has not reported on this commit")
    for run in runs:
        accepted = ("success",) if run.get("name") == GATE_CHECK else ("success", "neutral", "skipped")
        if run.get("status") != "completed":
            issues.append(f"check still running: {run.get('name')}")
        elif run.get("conclusion") not in accepted:
            issues.append(f"check not green: {run.get('name')} ({run.get('conclusion')})")
    if statuses.get("total_count", 0) and statuses.get("state") != "success":
        issues.append(f"commit statuses are not green ({statuses.get('state')})")
    return issues


def merge(target: str, number: int, repo: str | None = None, method: str = "squash",
          apply: bool = False) -> dict:
    """Merge one PR only while every check on its exact head commit is green."""
    root = _root(target)
    policy = _load_policy(root)
    if number < 1 or method not in ("squash", "merge", "rebase"):
        raise GuardianError("Invalid PR number or merge method")
    if repo is None:
        found = re.search(r"github\.com[:/]([\w.-]+/[\w.-]+?)(?:\.git)?/?$",
                          _run_git(root, "remote", "get-url", "origin"))
        repo = found.group(1) if found else ""
    if not re.fullmatch(r"[A-Za-z0-9][\w.-]*/[\w.-]+", repo):
        raise GuardianError("Could not identify the GitHub repository; pass --repo OWNER/REPO")
    prefix = f"repos/{repo}"
    pr = _gh_api(f"{prefix}/pulls/{number}")
    sha = str(pr.get("head", {}).get("sha", ""))
    if not re.fullmatch(r"[0-9a-f]{40}", sha):
        raise GuardianError("GitHub returned an invalid head commit")
    checks = _gh_api(f"{prefix}/commits/{sha}/check-runs?per_page=100")
    statuses = _gh_api(f"{prefix}/commits/{sha}/status")
    issues = _merge_issues(pr, checks, statuses, policy["default_branch"])
    result = {"repo": repo, "pr": number, "head": sha, "issues": issues}
    if issues:
        return {"status": "BLOCKED", **result}
    if not apply:
        return {"status": "READY", **result, "next": "Merge requires explicit --apply"}
    # The pinned SHA makes GitHub refuse if someone pushed after these checks.
    done = _gh_api(f"{prefix}/pulls/{number}/merge", "-X", "PUT",
                   "-f", f"merge_method={method}", "-f", f"sha={sha}")
    if done.get("merged") is not True:
        raise GuardianError("GitHub did not confirm the merge")
    return {"status": "MERGED", **result, "merge_commit": done.get("sha")}


def status(target: str) -> dict:
    root = _root(target)
    policy = _load_policy(root)
    directory = _safe_path(root, CHECKPOINT_DIR)
    checkpoints = sorted(p.name for p in directory.glob("*.json")) if directory.exists() else []
    onboarding = _onboarding_paths(root)
    secret_like = [p for p in _tracked_files(root) if _looks_secret(p)]
    warnings = []
    if secret_like:
        warnings.append("Files with secret-like names are tracked by Git; their values may be in the history. "
                        "Untrack them, add an ignore rule and rotate the credentials.")
    return {
        "status": "INSTALLED", "version": policy["guardian_version"], "mode": policy["mode"],
        "tracked_secret_like_files": secret_like[:10], "warnings": warnings,
        "branch": _run_git(root, "branch", "--show-current"),
        "head": _run_git(root, "rev-parse", "--verify", "--quiet", "HEAD", allow_failure=True) or None,  # None before the first commit.
        "checkpoints": len(checkpoints), "latest_checkpoint": checkpoints[-1] if checkpoints else None,
        "onboarding_records": len(onboarding),
        "github_ruleset": "NOT_VERIFIED_BY_LOCAL_TOOL",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Hybrid Guardian — opt-in repo governance")
    sub = parser.add_subparsers(dest="action", required=True)
    init_cmd = sub.add_parser("init", help="Preview or install guarded project files")
    init_cmd.add_argument("--target", required=True)
    init_cmd.add_argument("--mode", choices=("guided", "protected", "strict"), default="protected")
    init_cmd.add_argument("--default-branch", default="main")
    init_cmd.add_argument("--owner", help="Optional CODEOWNERS GitHub @username")
    init_cmd.add_argument("--apply", action="store_true")
    onboarding_cmd = sub.add_parser("onboard", help="Record an agent's explicit context acknowledgement")
    onboarding_cmd.add_argument("--target", required=True)
    onboarding_cmd.add_argument("--agent", required=True)
    onboarding_cmd.add_argument("--acknowledge", action="store_true")
    onboarding_cmd.add_argument("--apply", action="store_true")
    checkpoint = sub.add_parser("checkpoint", help="Record hash-bound changed files")
    checkpoint.add_argument("--target", required=True)
    checkpoint.add_argument("--base-ref", required=True)
    checkpoint.add_argument("--note", required=True)
    checkpoint.add_argument("--agent", default="unspecified")
    checkpoint.add_argument("--tests", choices=("PASSED", "FAILED", "NOT_RUN"), default="NOT_RUN")
    checkpoint.add_argument("--apply", action="store_true")
    check = sub.add_parser("verify", help="Verify changed files have a matching checkpoint")
    check.add_argument("--target", required=True)
    check.add_argument("--base-ref", required=True)
    check.add_argument("--ci", action="store_true", help="Ignore untracked local files")
    upgrade_cmd = sub.add_parser("upgrade", help="Update Guardian-owned files, keeping project content")
    upgrade_cmd.add_argument("--target", required=True)
    upgrade_cmd.add_argument("--replace-customized", action="store_true",
                             help="Authorize replacing Guardian files edited by the project")
    upgrade_cmd.add_argument("--apply", action="store_true")
    finish_cmd = sub.add_parser("finish", help="Checkpoint, verify and commit (never pushes)")
    finish_cmd.add_argument("--target", required=True)
    finish_cmd.add_argument("--base-ref", required=True)
    finish_cmd.add_argument("--note", required=True)
    finish_cmd.add_argument("--message", help="Commit message (default: the note)")
    finish_cmd.add_argument("--agent", default="unspecified")
    finish_cmd.add_argument("--tests", choices=("PASSED", "FAILED", "NOT_RUN"), default="NOT_RUN")
    finish_cmd.add_argument("--include-untracked", action="store_true")
    finish_cmd.add_argument("--update-docs", action="store_true",
                            help="Append the note to HANDOFF.md and CURRENT_STATE.md")
    finish_cmd.add_argument("--run-tests", action="store_true",
                            help="Run the project's recognized test command and record the real result")
    finish_cmd.add_argument("--test-command", help="Explicit test command (no shell), e.g. \"npm run test:unit\"")
    finish_cmd.add_argument("--push", action="store_true",
                            help="Push the feature branch to origin after the commit")
    finish_cmd.add_argument("--apply", action="store_true")
    history_cmd = sub.add_parser("history", help="List checkpoints and the commit that saved each")
    history_cmd.add_argument("--target", required=True)
    history_cmd.add_argument("--limit", type=int, default=50)
    history_cmd.add_argument("--format", choices=("json", "text"), default="json")
    restore_cmd = sub.add_parser("restore", help="Open a new branch at a checkpoint (discards nothing)")
    restore_cmd.add_argument("--target", required=True)
    restore_cmd.add_argument("--checkpoint", required=True, help="Checkpoint ID from history")
    restore_cmd.add_argument("--apply", action="store_true")
    merge_cmd = sub.add_parser("merge", help="Merge a PR only if all its checks are green (uses gh)")
    merge_cmd.add_argument("--target", required=True)
    merge_cmd.add_argument("--pr", required=True, type=int)
    merge_cmd.add_argument("--repo", help="OWNER/REPO (default: origin remote)")
    merge_cmd.add_argument("--method", choices=("squash", "merge", "rebase"), default="squash")
    merge_cmd.add_argument("--apply", action="store_true")
    inspect = sub.add_parser("status", help="Read current guardian state")
    inspect.add_argument("--target", required=True)
    args = parser.parse_args(argv)
    try:
        if args.action == "init":
            result = install(args.target, args.mode, args.default_branch, args.owner, args.apply)
        elif args.action == "onboard":
            result = onboard(args.target, args.agent, args.acknowledge, args.apply)
        elif args.action == "checkpoint":
            result = save_checkpoint(args.target, args.base_ref, args.note, args.agent, args.tests, args.apply)
        elif args.action == "verify":
            result = verify(args.target, args.base_ref, args.ci)
        elif args.action == "upgrade":
            result = upgrade(args.target, args.replace_customized, args.apply)
        elif args.action == "finish":
            result = finish(args.target, args.base_ref, args.note, args.agent, args.tests,
                            args.message, args.include_untracked, args.apply,
                            update_docs=args.update_docs, run_tests=args.run_tests,
                            test_command=args.test_command, push=args.push)
        elif args.action == "history":
            result = history(args.target, args.limit)
            if args.format == "text":
                print(history_text(result), end="")
                return 0
        elif args.action == "restore":
            result = restore(args.target, args.checkpoint, args.apply)
        elif args.action == "merge":
            result = merge(args.target, args.pr, args.repo, args.method, args.apply)
        else:
            result = status(args.target)
        print(_json(result), end="")
        return 1 if result.get("status") == "BLOCKED" or result.get("pushed") is False else 0
    except (GuardianError, OSError, json.JSONDecodeError, subprocess.TimeoutExpired) as exc:
        print(_json({"status": "ERROR", "reason": str(exc)}), end="", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
