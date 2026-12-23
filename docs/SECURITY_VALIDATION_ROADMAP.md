# Security Validation + Pentest Gate — roadmap

> **Status at v0.16.0 (reviewed 2026-12-23): Phase A shipped in v0.10.0; Phases B, C and D are not implemented.** This page records the architecture and admission gates for the remaining phases. It does not enable scanners, install skills, authorize active tests, or modify the current `hybrid assess` behavior. Follow [Issue #14](https://github.com/americashowspy-create/hybrid-engine/issues/14) for scope and acceptance criteria.

## Why this belongs in Hybrid Engine

Hybrid Engine provides bounded offline static findings (`check`, `project-audit`, `assess`, DB Guard), review orders (`advise`) and offline import of external reports (`evidence-import`). These outputs **do not verify** exploitability, effective authorization, actual RLS, or security of running applications.

The future security layer should **validate risk evidence**, then hand confirmed or unresolved issues to the existing AI Implementation Advisor and SHA-checked branch/PR workflow. It should not become a second product, a required third-party provider, or an implicit active scanner.

## Product sequence and boundaries

1. **Audit Intelligence — delivered in v0.10.0:** normalized static findings, recommendations, coverage and honest `NOT_VERIFIED` statuses ([Issue #13](https://github.com/americashowspy-create/hybrid-engine/issues/13), [PR #15](https://github.com/americashowspy-create/hybrid-engine/pull/15)).
2. **AI Implementation Advisor — delivered in v0.10.0:** `hybrid advise` turns findings into scoped, reversible review orders. It never applies them.
3. **Security Validation (staged):**
   - Phase A — **delivered in v0.10.0, with a known gap:** `hybrid evidence-import` reads native JSON and a SARIF 2.1.0 subset offline, with provenance, omission of free text and de-duplication, tested on synthetic fixtures. See [ASSESSMENT.md](ASSESSMENT.md) and the gap below.
   - Phase B — **not implemented:** **optional** deterministic scanners and code-review agents under isolated, permissioned execution.
   - Phase C — **not implemented:** independent confirmation on a disposable test environment; optional Supabase Advisors **read-only** with separate permission.
   - Phase D — **not implemented:** authorized DAST/pentest on isolated staging using optional Strix integration; never as a default command.
4. **Later:** opt-in recurring scans only after gated workflows have been validated; no implicit authorization or scheduled probing.

Version numbers and delivery dates for the remaining phases are intentionally unset.

### Known gap in Phase A and next step

On 2026-12-23, `evidence-import` at v0.16.0 **rejected** an unmodified SARIF report produced by Semgrep 1.190.0 from a one-file sample:

- `uriBaseId` (`%SRCROOT%`) in the file location is outside the supported subset;
- with that field removed, the tool name `Semgrep OSS` is still refused because it contains a space.

With both changed by hand, the report was imported. Reports from other tools were not tested. **Next increment:** accept these forms safely, with regression fixtures based on real tool output, before adding any Phase B adapter.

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

These are protocol proposals, not commands available in the current CLI.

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
2. Fixtures from real tool reports (see the known gap), then a local simulated scan on deliberately vulnerable sample code and throwaway database, with networking disabled.
3. Provider adapters under sandbox, verifying zero surprise network access and correct `NOT_TESTED` handling when unavailable.
4. Strix test in intentionally vulnerable **staging** with measured bounds; verify safety-stop behavior before any real project pilot.
5. Only after approval, try **clones/staging** of real projects (auth/tenant isolation, RLS, Edge Functions, API exposure) using test identities and synthetic records. No production probe as part of this roadmap.

## Explicit exclusions

No mandatory skill installation; no direct cloud scanning; no automatic tests of URLs; no exploitation of live services; no production migrations, secret access, auto-remediation, or unreviewed PR merging.

**Decision:** Keep a **defense-in-depth, adapter-based security-validation architecture**. The offline evidence bridge came first and exists; the next increment is making it accept real tool reports, not integrating an active pentesting agent.
