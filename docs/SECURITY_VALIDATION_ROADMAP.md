# Security Validation + Pentest Gate — roadmap

> **Status after v0.16.0 (reviewed 2026-12-23; Phase A fixed for real Semgrep reports on 2026-12-24, not yet released): Phase A shipped in v0.10.0; Phases B, C and D are proposals and are not implemented.** This page records the architecture and admission gates for the remaining phases. It does not enable scanners, install skills, authorize active tests, or modify the current `hybrid assess` behavior. Follow [Issue #14](https://github.com/americashowspy-create/hybrid-engine/issues/14) for scope and acceptance criteria.

## Why this belongs in Hybrid Engine

Hybrid Engine provides bounded offline static findings (`check`, `project-audit`, `assess`, DB Guard), review orders (`advise`) and offline import of external reports (`evidence-import`). These outputs **do not verify** exploitability, effective authorization, actual RLS, or security of running applications.

The future security layer should **validate risk evidence**, then hand confirmed or unresolved issues to the existing AI Implementation Advisor and SHA-checked branch/PR workflow. It should not become a second product, a required third-party provider, or an implicit active scanner.

## Product sequence and boundaries

1. **Audit Intelligence — delivered in v0.10.0:** normalized static findings, recommendations, coverage and honest `NOT_VERIFIED` statuses ([Issue #13](https://github.com/americashowspy-create/hybrid-engine/issues/13), [PR #15](https://github.com/americashowspy-create/hybrid-engine/pull/15)).
2. **AI Implementation Advisor — delivered in v0.10.0:** `hybrid advise` turns findings into scoped, reversible review orders. It never applies them.
3. **Security Validation (staged):**
   - Phase A — **delivered in v0.10.0; real Semgrep reports accepted since the fix described below:** `hybrid evidence-import` reads native JSON and a SARIF 2.1.0 subset offline, with provenance, omission of free text and de-duplication, tested on synthetic fixtures and on two unmodified Semgrep reports. See [ASSESSMENT.md](ASSESSMENT.md).
   - Phase B — **not implemented:** **optional** deterministic scanners and code-review agents under isolated, permissioned execution.
   - Phase C — **not implemented:** independent confirmation on a disposable test environment; optional Supabase Advisors **read-only** with separate permission.
   - Phase D — **not implemented:** authorized DAST/pentest on isolated staging using optional Strix integration; never as a default command.
4. **Later:** opt-in recurring scans only after gated workflows have been validated; no implicit authorization or scheduled probing.

Version numbers and delivery dates for the remaining phases are intentionally unset.

### When a remaining phase may start

Phases B, C and D are **proposals, not scheduled work**. Merging this page starts none of them. A phase starts only when all of these hold:

1. **A real need is named.** The owner points to a concrete project and a question the read-only audit cannot answer. Nothing is built in anticipation of a use.
2. **The step before it works on real input.** Phase B waits for Phase A to import unmodified reports from the tool in question (verified only for Semgrep, see below); C waits for B, and D for C.
3. **The owner authorizes that phase by name**, as a task of its own with its own draft PR. Approving this page, or an earlier phase, does not authorize the next one.
4. **It stays optional.** `hybrid check` remains the single entry point and gains no mandatory step, dependency, credential or rule. A user who never asks for security validation should not notice that a phase exists.

Until then, the command names under "Proposed opt-in command semantics" are placeholders: do not implement them, do not add them to `AGENTS.md`, the README or the CLI help, and do not present them to a user as available. Leaving B, C and D unbuilt is an acceptable outcome of this roadmap.

### Phase A and real tool reports

On 2026-12-23 and 2026-12-24, `evidence-import` at v0.16.0 **rejected** unmodified SARIF reports produced by Semgrep 1.190.0 (local rules, run offline on throwaway sample files), and what it did import after edits by hand lost information. The cause was the supported subset, not the reports. It was fixed on 2026-12-24 (unreleased, after v0.16.0):

| In a real Semgrep report | At v0.16.0 | After the fix |
| --- | --- | --- |
| `uriBaseId` `%SRCROOT%` on every location | Refused | Read as relative to the project root |
| Tool name `Semgrep OSS` | Refused (space) | Recorded as `Semgrep-OSS` |
| Version only in `semanticVersion` | Recorded as `unknown` | Recorded (`1.190.0`) |
| No `level` on results | Every finding `medium` | Level of the rule's `defaultConfiguration` |
| Rule identifier over 100 characters | Refused | Accepted up to 200 |
| Finding silenced in source (`# nosemgrep`) | Whole report refused | Imported as `NEEDS_VALIDATION` and listed; the suppression is not accepted |

The boundaries were kept: a location is still an exact relative file inside the project (no absolute path, `..` or URI scheme), no other base is accepted, the tool name is joined into the existing identifier alphabet instead of becoming free text, and every imported finding is still `suspected` / `NEEDS_VALIDATION` with `advise` returning `BLOCKED`. Two unmodified Semgrep reports, produced from synthetic sample code, are kept as regression fixtures in `tests/fixtures/evidence/semgrep-1.190.0/`.

Also imported unmodified with the fixed code: both sets of Semgrep severity names, Python and TypeScript files, paths with spaces and with non-ASCII letters, a taint-mode rule, a file with a syntax error and a scan with no findings.

What a real report still does not give:

- **Declared scope.** A Semgrep report does not say which files it covered, so its import is always `INCOMPLETE`. That default is deliberate. How a scope could be supplied is undecided and nothing is built for it.
- **Right paths from the wrong folder.** Paths are relative to where Semgrep ran. Run it from the project root; an absolute target produces absolute paths, which are refused.

`NOT_TESTED`: reports from other tools, registry rule packs, large reports and Semgrep on Windows. Artifact `index` and results with more than one location remain unsupported.

## Tool fit: adapters, not bundled dependencies

| Component | Appropriate role | Hard boundary |
| --- | --- | --- |
| Built-in scanner + DB Guard (available) | Free, offline source leads and coverage | Not a pentest; does not attest to live RLS |
| Optional deterministic SAST/dependency/secret tools | Reproducible signals with pinned binaries, no LLM required | Review supply chain, install and offline/online behavior individually |
| [Cloudflare Security Audit Skill](https://github.com/cloudflare/security-audit-skill) | Structured, source-first agent audit with independent validation | Requires a capable coding agent; safe sandbox for any target execution; otherwise `NEEDS_VALIDATION` |
| [Codex Security](https://github.com/openai/codex-security) | Optional provider for code/diff analysis, validation and exported findings | Provider access, authentication, billing and network policies are external; not a framework requirement |
| [Supabase Advisors](https://supabase.com/docs/guides/observability/advisors) | Optional observed DB security/performance signals | Explicit project selection, read-only metadata privileges; no production mutations or secret exposure |
| [Strix](https://github.com/usestrix/strix) | Dynamic, controlled validation of web/API issues on staging | Active probing only after a **separate signed-off test scope** and enforceable network/safety gates |

Do not vendor these projects into the Hybrid Engine core. Do not make the base Python package require Docker, credentials, APIs, paid plans, Codex or cloud runners. Third-party installers and skills are not automatically trustworthy or version pinned; review them before any installation and never run `curl | bash` or unreviewed `npx latest` inside an assessment.

## Proposed opt-in command semantics (NOT IMPLEMENTED)

- `HYBRID SECURITY-AUDIT`: source assessment plus optional import/run of explicitly enabled **non-invasive** analyzers; read-only by default.
- `HYBRID PENTEST`: **always explicitly invoked**, invokes a constrained external executor after authorization and staging validation.
- `HYBRID AUTO` and `hybrid assess` must **never** enable pentest or access live production automatically.

These are protocol proposals, not commands available in the current CLI. The names are placeholders until a phase is admitted under "When a remaining phase may start".

## Shared evidence contract

Phase A already uses the existing assessment structure rather than a new risk database. Imported claims always stay `suspected` / `NEEDS_VALIDATION`, and the Advisor keeps them `BLOCKED` until independent review. Later phases must keep this contract:

- Findings: stable ID/fingerprint, rule, category, severity, source, tool version, target Git SHA, location, confidence and proof metadata (redacted), no secrets or raw exploit payloads in generic reports.
- Evidence lifecycle: `SUSPECTED`, `NEEDS_VALIDATION`, `CONFIRMED_IN_ISOLATION`, `CONFIRMED_IN_STAGING`, `FALSE_POSITIVE_REVIEWED`, `NOT_TESTED`.
- Coverage: file inventory, network target allowlist, excluded paths, truncation, scan duration and result status `INCOMPLETE` or `BLOCKED` when appropriate.
- Deduplicate by underlying issue and affected trust boundary while preserving each tool's individual evidence and contradictory findings.
- Recommendations feed the existing Advisor; no patch, PR, merge, deploy or security-policy change without separate authorization.
- Report formats: JSON and Markdown first; SARIF import/export only where technically verified.

A tool's claim of "validated" is not itself enough for `CONFIRMED_IN_STAGING`: require reproducible, scoped evidence and independent review where possible.

## Threat-aware execution gate for future DAST

**No test starts unless all gates below pass. Missing gate => `BLOCKED` / `NOT_RUN`.**

- Explicit, per-run permission from the asset owner; exact URLs/hosts and allowed operations, testing window, named staging environment and contact for emergency stop.
- Separate disposable staging with **synthetic users/data** and isolated database; no production databases, production domains, third-party APIs, real payment/email/SMS endpoints, or customer accounts.
- Runtime-enforced domain/IP/DNS/port allowlists, egress restrictions, anti-SSRF and DNS rebinding protection, resource limits, rate limits, request/time/cost caps and a working kill switch. A prompt-level instruction alone is insufficient.
- No destructive requests, persistent modification, denial-of-service, credential theft, lateral movement or third-party probing. Isolate, monitor and discard the sandbox.
- No real secrets in prompt, scan result, logs or external SaaS uploads. Uploading proprietary source to cloud tools requires deliberate review of permissions, retention and price.
- Versions and installer hashes pinned and reviewed. If the external tool cannot respect the envelope, refuse active execution.
- All cloud/provider costs, permission requirements and result limitations must be shown **before** scanning.

## Proposed validation progression

1. **Done for Phase A.** Synthetic fixtures: valid/invalid reports, conflicting tool findings, duplicate vulnerabilities, redaction of tokens and hostile or oversized parser inputs.
2. Fixtures from real tool reports (**done for Semgrep 1.190.0**; other tools `NOT_TESTED`), then a local simulated scan on deliberately vulnerable sample code and throwaway database, with networking disabled.
3. Provider adapters under sandbox, verifying zero surprise network access and correct `NOT_TESTED` handling when unavailable.
4. Strix test in intentionally vulnerable **staging** with measured bounds; verify safety-stop behavior before any real project pilot.
5. Only after approval, try **clones/staging** of real projects (auth/tenant isolation, RLS, Edge Functions, API exposure) using test identities and synthetic records. No production probe as part of this roadmap.

## Explicit exclusions

No mandatory skill installation; no direct cloud scanning; no automatic tests of URLs; no exploitation of live services; no production migrations, secret access, auto-remediation, or unreviewed PR merging.

**Decision:** Keep a **defense-in-depth, adapter-based security-validation architecture**. The offline evidence bridge came first and now accepts real Semgrep reports. No further increment is scheduled: Phases B, C and D stay proposals until the conditions in "When a remaining phase may start" are met, and an active pentesting agent is not the next step.
