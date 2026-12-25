# Hybrid Engine — English overview

**From a plain-language request to a reviewable pull request, with explicit risk and verification gates.**

Hybrid Engine is an **agent-, interface-, and provider-neutral workflow (v0.17.0, open source under MIT)** that combines its own implementation of planning, systematic debugging, review, safety gates and evidence-based delivery. It helps an authorized coding agent inspect repositories, establish scope, prepare a small patch, report evidence and open a **draft PR** when permitted.

**[Português](../README.md)** · [Portable agent protocol](../AGENTS.md) · [ChatGPT AUTO guide](CHATGPT_AUTO.md) · [Security](SECURITY.md) · [Contribution guide](../CONTRIBUTING.md)

> It is **not** a native plugin for any AI platform, an independent LLM, a security certification or an official integration of third-party frameworks. Code editing requires an actual agent with appropriate tools and permissions. The optional Python CLI does not generate arbitrary patches.

## Quick start — any capable AI agent

Use a **chat assistant with repository tools**, a **coding agent / IDE** or an optional **Python CLI**. The workflow is portable; actual GitHub write and terminal capabilities depend on the selected environment.

Open a fresh session or a repository checkout, explicitly ask the agent to read `AGENTS.md` and the [universal execution protocol](AGENT_AUTO.md), and replace the placeholder URL:

```text
HYBRID AUTO

Framework:
https://github.com/americashowspy-create/hybrid-engine

Target:
https://github.com/OWNER/REPOSITORY

Read AGENTS.md and docs/AGENT_AUTO.md.
Inspect the target branch, current SHA and open PRs.
Investigate one evidenced low-risk issue. If authorized, implement the
smallest safe fix on an isolated branch, run available safe tests and
open a DRAFT PR with diagnosis, evidence, limitations and rollback.

Do not merge, deploy, change credentials or touch production.
Do not claim a test passed unless it actually ran.
Report blocked permissions and missing tools explicitly.
```

A URL grants neither execution tools nor repository access. Read-only integrations cannot create PRs by themselves. This protocol does **not** mean every agent platform has completed independent integration testing.

## v0.17.0 — clearer results, more places it runs

- **Clearer summary:** an incomplete audit names the files left out and why; the summary ends with a request the user can paste into the project's chat for the first item.
- **`.env` alert graded by variable names:** of a `.env` that Git tracks, only the variable names are read (never values). All names under a public browser prefix give `ENV_FILE_TRACKED_PUBLIC` (medium) instead of the critical alert. A `.env` outside Git is still never opened.
- **Imported reports:** real Semgrep 1.190.0 SARIF imports unmodified, and `evidence-import --format markdown` prints a readable summary (Portuguese by default, `--lang en`). Only Semgrep was tested.
- **Native Windows:** the audit commands work without WSL, through a portable reader that checks links and junctions before and after each read. The Guardian is not adapted to native Windows yet.
- **Score on every PR:** `examples/github/hybrid-check.yml` posts the health score and its change against the base branch as one PR comment. It never fails the PR.
- An odd file name (line break, backslash or colon) no longer stops the whole audit.

## v0.16.0 — simpler to use

- **`hybrid check --target PATH`** is the single entry point: health score, priorities and a brief project map in one read-only answer. Low-priority items are shown as counts; `--full` lists them. Files written with `--summary` stay complete.
- **`AGENTS.md`** is now one page organised by task instead of by release.
- **Guardian 0.16.0:** state and handoff are updated in the task's own PR; no follow-up PR just to record a merge.
- A dependency lockfile over the size limit no longer marks an audit `INCOMPLETE`.

## v0.15.0 — hygiene, performance, architecture map, health score, new projects

- **Hygiene:** unreferenced source files, runtime dependencies and static assets (grouped by folder), and near-duplicate files. "Unreferenced" means not named in the text that was read; confirm dynamic use before removing anything.
- **Performance indicators:** heavy shipped assets, data access inside loops, eagerly imported routes, whole-library imports, `select *`, foreign keys without an index. Nothing is timed.
- **`hybrid map`:** modules, inter-module dependencies (with a Mermaid diagram), largest files and where interface files access data.
- **Health score:** 0–100 per area in the summary and via `hybrid health`; `--history PATH` records it outside the target and shows the change since the previous audit. It compares one project over time and is not a certification.
- **`hybrid new`:** previews or creates a new project's base (secret-safe `.gitignore`, `.env.example`, requirement and plan documents, CI, Guardian). It never overwrites and does not generate application code.
- **Guardian 0.15.0:** the PR gate blocks a change that adds a credential-shaped value or a secret-like file; only added lines are examined and values are never printed.

Guides (Portuguese): [QUALIDADE.md](QUALIDADE.md) and [PROJETO_NOVO.md](PROJETO_NOVO.md).

## v0.14.0 — wider detection, readable summary, one-step Guardian

- **Readable summary:** `project-audit --format markdown --lang en` groups findings into *Fix first*, *Fix next* and *Maintenance*, and restates what was not verified. `--summary PATH` writes it next to the JSON report.
- **Detection:** provider credentials (Stripe, OpenAI, Anthropic, Slack, Resend, SendGrid, Google, Supabase `service_role` JWT), private `.env` files tracked by Git or missing from `.gitignore` (the file is never opened), Supabase tables created without row-level security, SQL built from strings, and several risky-code indicators.
- **Justified exceptions:** a project may keep `.hybrid-ignore.json`; matching findings move to a visible, counted `suppressed` list. Entries need a written reason.
- **Guardian:** `finish` reports every missing step at once and accepts `--update-docs`, `--run-tests` (records a real result in the checkpoint) and `--push`; `history` lists checkpoints with their commits; `restore` opens a new branch at a checkpoint without discarding anything.

Dependency vulnerabilities, Git history and live database state remain out of scope. The full rule list is in [DETECCAO.md](DETECCAO.md) (Portuguese).

## v0.11.1 — large project audits

The `project-audit` command now automatically batches up to 250 eligible
files per scan (maximum 16 batches) if the initial assessment hits the file
limit. The JSON adds a separate `workspace` report with a coverage ledger,
findings and advice per bounded file scope. The **original** `assessment`
may still be `INCOMPLETE`; cross-batch imports, real database state, dynamic
security tests and application tests are **NOT_VERIFIED**.
Use `--no-auto-scope` to disable this behavior.
See [AI agent compatibility and restrictions](AGENT_COMPATIBILITY.md).

## v0.12.0 — optional Guardian and Checkpoint

The Hybrid Guardian can be installed **explicitly** in an authorized local Git repository to provide shared agent instructions, architecture/decision/state handoffs, self-declared agent onboarding, hash-bound change checkpoints and a GitHub PR check. Use `python3 -m hybrid_engine guardian init --target /path/to/project --mode protected` for a read-only preview; add `--apply` to write the reviewed files. Modes: `guided`, `protected`, `strict`; `strict` requires `--owner @user` for CODEOWNERS. **Real enforcement of main requires GitHub rulesets** configured by an administrator, with `guardian-gate` as a required check, protected reviews and bypass restrictions. Checkpoints are metadata: they do not create Git commits, pushes or database backups. [Full guide](HYBRID_GUARDIAN.md).

## v0.11.2 — coverage and privacy-aware manifests

`project-audit` adds a `coverage_summary` with enumerated, eligible,
assigned and unassigned file counts. Add `--strict-coverage` in CI to return
exit code 1 for incomplete effective static coverage, while still writing the
report; exit 0 never certifies security. Opt in to a **private** list of relative
paths per batch and unassigned files with `--include-file-manifest` and
`--output` outside the target project. Default reports do not include these
additional path lists. The manifest is bounded to 4096 paths and reports any
omissions. Do not publish private repository paths.


## Available capabilities

| Capability | Description |
| --- | --- |
| Intent routing | AUTO / AUDIT / AUDIT-FIX / DEBUG / BUILD / REVIEW / STATUS workflows |
| Static source assessment | Heuristic security/quality indicators, with coverage limitations |
| Durable local output | `.hybrid/` plans, findings and status |
| SHA-bound handoff | Exact-file scope, source bundle and reviewed change-set validation |
| Guarded GitHub adapter | Read-only preview by default; explicit `--apply` opens **draft PR only** |
| CI evidence | `gh-verify` inspects actual PR-head checks, does not run CI |
| Optional GitHub Issues journal | Read/update task notes with explicit authorization |
| Optional local agent | JSON-over-stdio protocol to a trusted executable |

The remote broad audit has a 250-file cap. Scoped bundles are restricted to 1–20 regular text files (up to 64 KiB each). Running an external agent binary does **not** automatically sandbox it.

## Optional Python CLI

Requires Python 3.11+. From a local checkout:

```bash
python3 -m pip install .
hybrid --version
hybrid init --target /path/to/project
hybrid inspect --target /path/to/project
hybrid run --target /path/to/project --intent "audit the repository"
hybrid status --target /path/to/project
```

`hybrid run` prepares an audit and a plan; optional `--tests` executes recognized existing project test commands **after you review them for side effects**. It does not write code.

For an authorized GitHub token in your local environment (`GH_TOKEN` for private repos):

```bash
hybrid gh-audit --repo OWNER/REPOSITORY --ref main
hybrid gh-chat-package --repo OWNER/REPOSITORY \
  --goal "HYBRID DEBUG: fix a specific bug" \
  --path src/app.py --output /tmp/agent-bundle.json
hybrid gh-execute --bundle /tmp/agent-bundle.json \
  --manifest /tmp/reviewed-change.json
# Explicit --apply is required to request a draft PR.
```

A separate agent/developer must supply and review the change-set JSON. The bundle contains source code: keep it private.

## Security, cost and maturity

**v0.16.0 validation:** 382 tests passed locally on Python 3.11, 3.12 and 3.13 on the release branch; `check` was exercised read-only on three private real projects. Check the release PR for the hosted CI result.

**v0.15.0 validation:** 376 tests passed locally on Python 3.11, 3.12 and 3.13 on the release branch; the new rules were exercised read-only on three private real projects and a sample of results was checked against the code. No load time was measured. Check the release PR for the hosted CI result.

**v0.14.0 validation:** 348 tests passed locally on Python 3.11, 3.12 and 3.13 on the release branch; check the release PR for the hosted CI result.

**v0.11.2 validation:** 287 Python 3.11 tests passed on [PR #20](https://github.com/americashowspy-create/hybrid-engine/pull/20), with successful CI and CLI smoke on the [merged main commit](https://github.com/americashowspy-create/hybrid-engine/actions/runs/44288317307). External Codex validation of the v0.11.1 batch engine reported 261 eligible files handled in two batches; this does not certify all platforms or production security.

**Historical v0.10.0 offline beta validation:** 251/251 Python 3.11 tests passed on the maintainer's Mac. A separate Radar Artístico checkout produced 12 suspected findings and 12 review orders with `BOUNDED_COMPLETE` scoped coverage and no repository changes. The hosted CI is **NOT VERIFIED** because GitHub Actions failed without retrievable logs while its included usage was exhausted. Earlier v0.9: 135 Python tests passed; its previous Radar pilot reported six suspected SQL policy findings.

- No automatic production deployment, merging or secret changes.
- No claim that static heuristics replace penetration testing or access-control validation.
- Local/offline tests do not consume GitHub-hosted Actions minutes; other execution services may have independent fees.
- Test results and CI are separate. Missing/pending checks are **not** passed checks.
- v0.8's Python suite passed **124 offline tests**, including four end-to-end tests against a **simulated GitHub client**; see [PR #9](https://github.com/americashowspy-create/hybrid-engine/pull/9). Real third-party GitHub projects require separate pilots.

**Public repository:** the Hybrid Engine source is public under the MIT license. The target project may be private and requires separate, authorized access. Feedback is welcome via [CONTRIBUTING.md](../CONTRIBUTING.md).

## More documentation

[Universal agent protocol](AGENT_AUTO.md) · [Full Portuguese README](../README.md) · [Workflow stages](WORKFLOWS.md) · [GitHub adapter](GITHUB_ADAPTER.md) · [Universal executor](UNIVERSAL_EXECUTOR.md) · [Evidence & task journal](TASK_JOURNAL.md)

Independent project implementing its own planning, diagnosis, review and verification workflows; **not** a fork or official integration of third-party frameworks. See [acknowledgements](../ACKNOWLEDGEMENTS.md). [MIT License](../LICENSE).
