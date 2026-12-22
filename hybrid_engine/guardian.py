"""Hybrid Guardian: optional repository governance installer.

Usage:
    python -m hybrid_engine.guardian init --target PATH --mode protected --apply
    python -m hybrid_engine.guardian checkpoint --target PATH --base-ref main --note '...' --apply
    python -m hybrid_engine.guardian verify --target PATH --base-ref main
    python -m hybrid_engine.guardian finish --target PATH --base-ref main --note '...' --apply
    python -m hybrid_engine.guardian merge --target PATH --pr 12 --apply
    python -m hybrid_engine.guardian upgrade --target PATH --apply

Only ``merge`` contacts GitHub, through the user's own authenticated ``gh``.
This file is self-contained and copied into a guarded target, so its CI requires
no private Hybrid installation and executes no target application code.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import tempfile

VERSION = "0.13.0"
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
SECRET_NAME = re.compile(
    r"(?:\.env(?:\..+)?|.+\.(?:pem|key|p12|pfx|jks|keystore)|id_(?:rsa|dsa|ecdsa|ed25519))",
    re.IGNORECASE)
SECRET_TEMPLATE = re.compile(r"\.env\.(?:example|sample|template)", re.IGNORECASE)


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
- Save checkpoint: `python3 {GUARD_SCRIPT} checkpoint --target . --base-ref origin/main --note 'what changed' --apply`\n- Verify PR: `python3 {GUARD_SCRIPT} verify --target . --base-ref origin/main`\n- Checkpoint, verify and commit together: `python3 {GUARD_SCRIPT} finish --target . --base-ref origin/main --note 'what changed' --apply`\n- Merge only when checks are green (needs `gh` and authorization): `python3 {GUARD_SCRIPT} merge --target . --pr NUMBER --apply`\n\nA checkpoint writes a **JSON metadata file**, not a Git commit or a backup.\nCommit and push your work and checkpoint to preserve it remotely.\nAutomatic merge protection requires GitHub repository rulesets configured by an admin.\nSee `GITHUB_SETUP.md`.\n""",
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
      - uses: actions/checkout@v4
        with:
          fetch-depth: 0
          persist-credentials: false
      - uses: actions/setup-python@v5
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
                    tests: str = "NOT_RUN", apply: bool = False) -> dict:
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


def finish(target: str, base_ref: str, note: str, agent: str = "unspecified",
           tests: str = "NOT_RUN", message: str | None = None,
           include_untracked: bool = False, apply: bool = False) -> dict:
    """Checkpoint, verify and commit in one step. Never pushes.

    A failed gate leaves no checkpoint, staged change or commit behind.
    """
    root = _root(target)
    policy = _load_policy(root)
    branch = _run_git(root, "branch", "--show-current")
    if not branch or branch == policy["default_branch"]:
        raise GuardianError("Finish requires a feature branch, not the default branch or a detached HEAD")
    if _run_git(root, "ls-files", "--unmerged"):
        raise GuardianError("Resolve merge conflicts before finishing")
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
        return {"status": "UP_TO_DATE", "branch": branch,
                "head": _run_git(root, "rev-parse", "HEAD")}
    saved = save_checkpoint(target, base_ref, note, agent, tests, apply=apply)
    if not apply:
        return {"status": "PREVIEW", "branch": branch, "changed_files": saved["changed_files"],
                "untracked_files": untracked, "tests": tests}
    checkpoint_path = _safe_path(root, saved["path"])
    try:
        check = verify(target, base_ref)
    except (GuardianError, OSError, subprocess.SubprocessError):
        checkpoint_path.unlink(missing_ok=True)
        raise
    if check["status"] != "PASSED":
        checkpoint_path.unlink(missing_ok=True)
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
    return {"status": "BLOCKED" if final["issues"] else "COMMITTED", "branch": branch,
            "head": _run_git(root, "rev-parse", "HEAD"), "checkpoint": saved["path"],
            "tests": tests, "issues": final["issues"], "committed": True,
            "next": "Review and push the branch"}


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
    return {
        "status": "INSTALLED", "version": policy["guardian_version"], "mode": policy["mode"],
        "branch": _run_git(root, "branch", "--show-current"),
        "head": _run_git(root, "rev-parse", "HEAD"),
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
    finish_cmd.add_argument("--apply", action="store_true")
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
                            args.message, args.include_untracked, args.apply)
        elif args.action == "merge":
            result = merge(args.target, args.pr, args.repo, args.method, args.apply)
        else:
            result = status(args.target)
        print(_json(result), end="")
        return 1 if result.get("status") == "BLOCKED" else 0
    except (GuardianError, OSError, json.JSONDecodeError, subprocess.TimeoutExpired) as exc:
        print(_json({"status": "ERROR", "reason": str(exc)}), end="", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
