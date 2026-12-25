# Architecture — Hybrid Engine v0.17.1 (visão geral)

Este documento descreve as camadas arquiteturais originalmente implementadas. A evolução desde a v0.10 acrescentou `assess`, `advise`, `evidence-import`, `project-audit`, DB Guard, análise estrutural por partições, `workspace` com lotes de arquivos e `coverage_summary`. Na v0.11.2, `--strict-coverage` e `--include-file-manifest` ampliam a rastreabilidade de auditorias locais sem executar o projeto-alvo. A v0.14.0 acrescentou `env_guard` (arquivos `.env` expostos ao Git), a verificação de RLS nas migrações do Supabase, `suppressions` (exceções com justificativa em `.hybrid-ignore.json`) e `summary` (resumo legível em português ou inglês), além de `history`, `restore` e do `finish` em um passo no Guardian. A v0.15.0 acrescentou `quality` (uma leitura única e limitada do projeto, usada pelo saneamento e pelos indícios de rapidez), `archmap` (mapa da arquitetura), `health` (nota por área e histórico), `scaffold` (base de projeto novo) e o gate de credenciais no Guardian. A v0.16.0 acrescentou o comando `check`, ponto de entrada que reúne nota de saúde, prioridades e resumo do mapa sem criar outro analisador. Veja [README](../README.md), [Qualidade](QUALIDADE.md), [Projeto novo](PROJETO_NOVO.md), [Detecção](DETECCAO.md), [Assessment](ASSESSMENT.md) e [Project Audit](PROJECT_AUDIT.md).

## Layer model

1. **Protocol / agent adapters**: AGENTS.md and portable markdown instructions. ChatGPT-first, no mandatory Codex.
2. **Router / Spec Engine**: `hybrid_engine.core` interprets user intent and chooses a single workflow with stages and gates.
3. **Security Engine**: `hybrid_engine.audit` performs low-impact repository checks, recognizes likely secrets, flags dynamic-code hazards, and reports stack evidence.
4. **Runner**: `hybrid_engine.runner` executes only recognized local test commands after explicit opt-in and collects real subprocess status.
5. **Continuity**: `hybrid_engine.store` writes JSON plans, security reports, and state in `.hybrid/`. These are local files; decide whether to commit selected artifacts.
6. **GitHub adapter**: optional authenticated read-only remote inventory, SHA-checked reviewed change-set, single atomic commit, isolated branch, draft PR; GitHub connector can independently perform the equivalent chat steps.
7. **GitHub / CI**: pull requests for code changes, workflow checks as independent evidence.

The Core does **not** automatically load and execute external prompt instructions. External frameworks remain optional and independently versioned.

## Future phases

- Scoped, permissioned executor integration for GitHub API/CLI, optional MCP adapters and machine-readable tool contracts.
- Safe fix suggestions with structured patches and human/agent review.
- Pluggable linters (Gitleaks, Opengrep, OWASP ZAP in passive mode), using pinned versions and constrained execution.
- **Security Validation + Pentest Gate**: offline report import (`evidence-import`) already exists; optional scanners, isolated confirmation and staging-only active tests are **not implemented and never enabled by HYBRID AUTO**. See the [Security Validation roadmap](SECURITY_VALIDATION_ROADMAP.md) and [Issue #14](https://github.com/americashowspy-create/hybrid-engine/issues/14).
- Advanced capability detection; target-project-specific policy; persistent cross-chat state and audit histories; CI validation against fixture repositories.

No production deployment is included in the MVP.

## Optional deterministic executor (v0.4)

`auto_executor.run_auto` selects a workflow from the intent and uses an existing
read-only GitHub audit plus pinned commit checks. For an explicit `audit-fix`
intent, it can propose missing protective `.gitignore` patterns, and **only**
with `--apply` create an isolated draft PR via the existing GitHub adapter.
It rejects truncated audits, stale snapshots and unsafe file encodings.
It does not silently install software, execute source, call an LLM or claim
security fixes outside its specific rule.

## Agent-neutral code handoff (v0.5)

The `agent_bridge` module outputs bounded read-only repository findings,
routing, task steps and source SHA in JSON. A capable connected AI agent prepares
the actual source patch and tests. `gh-execute` rejects stale or mismatched
manifests and, only with explicit opt-in, opens a draft PR through the GitHub
adapter. No LLM API dependency, token in the chat, automatic merge, deploy or
arbitrary shell execution is included.

## Assessment e Advisor (desde a v0.10.0)

`assessment` combina os scanners existentes com heurísticas arquiteturais.
`source_io` centraliza leitura limitada de arquivos regulares por descritores.
`advisor` transforma evidência estrutural de assessment v1 em propostas
independentes de fornecedor e reutiliza `core.FLOWS`/`GATES` (review/audit-fix).
Não chama executores, modelos ou APIs. A vinculação a SHAs continua pertencendo
ao fluxo existente de handoff, sem um segundo mecanismo de aplicação.

## Módulos de apoio do assessment (desde a v0.10.0)

- `enumeration`: inventário iterativo e determinístico com orçamento global,
  compartilhado por assessment/audit/DB Guard; contagens e lacunas explícitas.
- `source_io.SourceReader`: cache de bytes limitado a 8 MiB por assessment; cada
  consumidor mantém seu limite de tamanho, sem persistir código ou AST.
- `structure`: AST Python padrão e subconjunto lexical JS/TS para grafo local,
  componentes fortemente conectados e métricas observadas, sem execução de imports.
- `packages`: manifests/workspaces/lockfiles com herança contextual e parsing limitado.
- `report_io`: fronteira comum de JSON estrito e caminhos relativos.
- `evidence_bridge`: JSON nativo v1/SARIF 2.1.0 limitado para assessment v1, claims e
  proveniência preservados; não autentica ferramentas nem confirma vulnerabilidades.

Não foi criado segundo planejador/gerenciador de risco. Advisor continua usando
FLOWS/GATES existentes e exige vinculação posterior aos SHAs do fluxo de execução.
Novos campos são aditivos ao assessment schema v1; dependências runtime seguem
exclusivamente na biblioteca padrão Python 3.11+. Contratos e limites em ASSESSMENT.md.
