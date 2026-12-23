# ⚡ Hybrid Engine

**Do pedido à análise. Da análise à mudança revisável — com evidências, limites e controle humano.**

O **Hybrid Engine** é um framework público e independente de fornecedor para orientar agentes de IA no diagnóstico, na revisão e na evolução de software. Combina um **protocolo portátil** (Codex, Claude Code, ChatGPT com ferramentas, IDEs e outros) com uma **CLI Python opcional** de análise estática e integração controlada com GitHub.

**Versão atual: `0.16.0`** · Python **3.11+** · Licença [MIT](LICENSE) · Repositório **público** · [English](docs/README_EN.md)

> **Importante:** o Hybrid **não é um modelo de IA**, não é plugin nativo, não substitui o raciocínio do agente e não concede automaticamente acesso a código ou sistemas. Um agente precisa de **ferramentas e permissões reais**. Auditorias amplas são **somente leitura por padrão**; correções, PRs, merges e deploys exigem autorização apropriada.

[Comece aqui](#-comece-em-3-passos) · [Recursos](#-o-que-já-funciona) · [O que é detectado](docs/DETECCAO.md) · [Qualidade e nota de saúde](docs/QUALIDADE.md) · [Projeto novo](docs/PROJETO_NOVO.md) · [Terminal](#-uso-pelo-terminal) · [Evidências](#-validação-e-evidências) · [Prompts prontos](docs/EXEMPLOS_DE_COMANDOS.md) · [Protocolo dos agentes](AGENTS.md) · [English](docs/README_EN.md)

---

## 🎯 Qual problema resolve?

Pedidos como “audite meu sistema” ou “corrija meu projeto” podem produzir confusão: **qual é o projeto-alvo? qual commit foi examinado? o que realmente rodou? quais riscos estão comprovados? há autorização para alterar código?**

O Hybrid organiza a resposta em etapas auditáveis:

~~~text
Solicitação do usuário
         ↓
Identificar projeto-ALVO, branch, SHA e permissões
         ↓
Inspecionar e registrar escopo, evidências e limitações
         ↓
Propor correções em ordem de prioridade
         ↓
[AUTORIZAÇÃO SEPARADA] agente implementa mudança mínima
         ↓
Branch isolada + testes reais + PR Draft
         ↓
Revisão humana; merge/deploy somente quando autorizados
~~~

**O repositório do Hybrid Engine é a ferramenta. O projeto informado pelo usuário é o alvo.** Não confundir os dois faz parte do protocolo. A ferramenta não promete que uma IA entendeu perfeitamente um pedido: exige que o agente **declare sua interpretação e as evidências**.

## 🚀 Comece em 3 passos

### 1. Escolha um projeto sob seu controle

Abra um repositório num agente que realmente possa acessá-lo (por exemplo, Codex, Claude Code, ChatGPT conectado ao GitHub ou uma IDE). Se você informar **apenas um site público**, o agente poderá avaliar somente o que estiver publicamente acessível e permitido; não poderá afirmar ter examinado código, banco ou fluxos internos.

### 2. Copie este prompt para a primeira análise

~~~text
Quero utilizar o Hybrid Engine:
https://github.com/americashowspy-create/hybrid-engine

PROJETO-ALVO: https://github.com/OWNER/REPOSITORY

Leia AGENTS.md e docs/PROJECT_AUDIT.md do Hybrid.
Identifique e confirme qual projeto, branch e commit você pode acessar.
Analise arquitetura, qualidade, dependências, dados, confiabilidade
e riscos defensivos, de acordo com as ferramentas realmente disponíveis.

Se houver checkout local e Python 3.11+, execute project-audit e
informe a versão, os comandos executados, a cobertura e os limites.
Caso não consiga executar algo, marque NOT_RUN ou NOT_VERIFIED.
Diferencie achados comprovados de suspeitas; não invente resultados.

Quero apenas o diagnóstico e uma lista priorizada de melhorias.
Não altere código, banco, credenciais, infraestrutura ou produção;
não faça commits, PRs, merges, deploys ou testes invasivos.
~~~

Substitua `OWNER/REPOSITORY` pelo **seu** projeto, não pelo próprio Hybrid. Depois do diagnóstico, selecione quais melhorias deseja autorizar.

### 3. Verifique o resultado

Peça **SHA real, arquivos e linhas relevantes, cobertura, comandos e saídas**, além de resultados `PASSED` / `FAILED` / `NOT_RUN`. Um deploy `READY` ou uma IA afirmando que “usou o Hybrid” **não comprova** que as ferramentas foram executadas.

[Guia para iniciantes](docs/COMECE_AQUI.md) · [Prompt genérico para sites e repositórios](docs/AGENT_COMPATIBILITY.md) · [Exemplos de tarefas](docs/EXEMPLOS_DE_COMANDOS.md).

## 🛡️ Hybrid Guardian + Checkpoint

**Nova opção de governança para qualquer repositório Git sob sua autorização**, incluindo projetos existentes, sem instalar nada automaticamente nos projetos externos. O Guardian pode instalar um protocolo com três níveis:

- **`guided` (Orientado):** orientações para agentes, contexto do projeto e verificador consultivo, sem bloquear PRs por falta de checkpoint.
- **`protected` (Protegido):** exige onboarding registrado, checkpoint compatível com o diff e atualização de handoff/estado para alterações da aplicação.
- **`strict` (Rigoroso):** acrescenta `CODEOWNERS` com proprietário obrigatório e impede checkpoints marcados com testes `FAILED`. O resultado só é comprovado quando o próprio Guardian roda os testes (`finish --run-tests`); sem isso, é uma declaração do autor.

```bash
# Requer um checkout Git local do projeto-alvo.
# Sem --apply, somente prévia: nenhum arquivo é alterado.
python3 -m hybrid_engine guardian init --target /meu/projeto --mode protected

# Aplicar somente após revisar a prévia:
python3 -m hybrid_engine guardian init --target /meu/projeto --mode protected --apply

# No próprio repositório-alvo: admitir agente e registrar mudança.
python3 .hybrid-guardian/guardian.py onboard --target . --agent "Codex" --acknowledge --apply
python3 .hybrid-guardian/guardian.py checkpoint --target . --base-ref origin/main --note "Mudança revisada" --tests NOT_RUN --apply
python3 .hybrid-guardian/guardian.py verify --target . --base-ref origin/main

# Tudo em um passo: anexa a nota ao handoff/estado, roda os testes do projeto,
# grava o checkpoint, faz o commit e envia a branch. Sem --apply, só prévia.
python3 .hybrid-guardian/guardian.py finish --target . --base-ref origin/main \
  --note "Mudança revisada" --update-docs --run-tests --push --apply

# Ver os checkpoints e voltar a um deles em uma branch nova (nada é descartado).
python3 .hybrid-guardian/guardian.py history --target . --format text
python3 .hybrid-guardian/guardian.py restore --target . --checkpoint ID --apply
```

A instalação adiciona arquivos `AGENTS.md`/`CLAUDE.md` ou seções marcadas, política, documentos de arquitetura, decisões, estado, handoff, script autônomo e workflow de CI. Os documentos de arquitetura e estado já nascem com o que foi detectado pelos nomes de arquivos (marcado `NOT_VERIFIED`, para o responsável confirmar). **Não sobrescreve** arquivos preexistentes sem consentimento: conflitos bloqueiam a instalação.

**A proteção obrigatória da `main` depende do administrador configurar no GitHub Rulesets/Branch protection** o status check `guardian-gate`, aprovação de PR e proteção de `CODEOWNERS` quando aplicável. Um programador pode ignorar instruções locais; quem tiver permissão de bypass pode alterar a governança. Em `protected` sem proprietário de confiança, um autor de PR também poderia modificar o checker; use `strict --owner @usuario` e revisão protegida para maior rigor. Checkpoints são **metadados e hashes**, não backups do banco. O `finish` faz o commit; o envio ao GitHub só acontece com `--push`, e nunca na branch principal. O `restore` depende de o checkpoint ter sido salvo em um commit.

[Guia completo, instalação, limites e desinstalação](docs/HYBRID_GUARDIAN.md).

## ✨ O que já funciona

| Recurso | O que entrega |
| --- | --- |
| **Guardian + Checkpoint (v0.15.0)** | Instalador opt-in para protocolo de agentes, checkpoint com hashes, `finish` em um passo com testes reais e push opcional, `history` e `restore`, verificação de PR e **gate que barra credencial ou arquivo de segredo adicionado na mudança**. |
| **Projeto novo (v0.15.0)** | `hybrid new` prepara a base de um projeto: `.gitignore` de segredos, `.env.example`, requisitos e plano para preencher, CI e Guardian. Não gera o código da aplicação. [Guia](docs/PROJETO_NOVO.md). |
| **Saneamento e rapidez (v0.15.0)** | Arquivos, bibliotecas e imagens sem uso, arquivos quase duplicados, assets pesados, consulta em laço, telas carregadas de uma vez, chave estrangeira sem índice. [Guia](docs/QUALIDADE.md). |
| **Mapa da arquitetura (v0.15.0)** | `hybrid map` mostra módulos, quem depende de quem, maiores arquivos e onde a interface acessa dados, com diagrama. |
| **Nota de saúde (v0.15.0)** | Nota de 0 a 100 por área (segurança, banco, arquitetura, saneamento, rapidez, testes), com histórico para comparar o mesmo projeto ao longo do tempo. Não é certificação. |
| **`check` (v0.16.0)** | Ponto de entrada: auditoria somente leitura com nota de saúde, prioridades e resumo do mapa em uma resposta curta. `--full` mostra tudo. |
| **`project-audit`** | Relatório somente leitura combinando Assessment e Advisor, em JSON ou em **resumo legível em português** (`--format markdown`); não executa scripts do projeto-alvo. |
| **Detecção ampliada (v0.14.0)** | Chaves de Stripe, OpenAI, Anthropic, Slack, Resend, SendGrid, Google e `service_role` do Supabase; `.env` salvo no Git; tabelas do Supabase sem RLS; SQL montado com texto e outros padrões de código arriscado. [Lista completa](docs/DETECCAO.md). |
| **Exceções com justificativa (v0.14.0)** | `.hybrid-ignore.json` move falsos positivos revisados para uma lista separada, que continua visível e contada. |
| **Auditoria automática de projetos grandes (v0.11.1)** | Segunda análise em lotes **exatos de até 250 arquivos**, até **16 lotes / 4.000 arquivos elegíveis atribuídos**, quando a primeira leitura alcança o teto. |
| **Resumo de cobertura (v0.11.2)** | `coverage_summary` informa arquivos enumerados, elegíveis, atribuídos, pendentes, descartados e contagens efetivamente examinadas pelos scanners. |
| **Cobertura estrita para CI (v0.11.2)** | `--strict-coverage` retorna **1** se a cobertura estática efetiva ficar `INCOMPLETE`, ainda gravando o relatório; **0 não certifica segurança**. |
| **Manifesto opcional (v0.11.2)** | `--include-file-manifest` lista caminhos relativos por lote e pendências com opt-in, até **4.096 nomes**, exigindo saída fora do projeto. |
| **Audit Intelligence / DB Guard** | Heurísticas estáticas de código, imports locais, estrutura, workspaces, configurações e indícios de problemas SQL/RLS. |
| **Implementation Advisor** | `advise` transforma achados em ordens de revisão e prioridades, sem aplicar patches por conta própria. |
| **Evidence Bridge** | `evidence-import` recebe evidências JSON/SARIF dentro de limites e mantém informações de origem. |
| **Protocolos para agentes** | Fluxos `AUTO`, `AUDIT`, `AUDIT-FIX`, `DEBUG`, `BUILD`, `REVIEW` e `STATUS`. |
| **GitHub com permissão** | Ferramentas `gh-audit`, `gh-workorder`, `gh-chat-package`, `gh-advice-package`, `gh-execute`, `gh-verify`, `gh-task` e outras. Branch e PR Draft apenas nos fluxos compatíveis e com autorização explícita. |
| **Rastreabilidade** | Registro de cobertura, limites, resultados de testes, evidências, SHAs, propostas e caminhos de rollback. |

A CLI local usa **biblioteca padrão Python em tempo de execução**; não consome uma API de IA por si só. Custos de agentes, runners ou plataformas externas são separados.

## 🔍 Como interpretar a auditoria

Desde a versão 0.11.2, a auditoria mantém a primeira leitura em `assessment` e as recomendações iniciais em `advisor`. Quando o limite de arquivos exige lotes, inclui `workspace`; o resumo `coverage_summary` indica o estado **efetivo** da cobertura.

- **`enumerated_regular_files`**: arquivos regulares encontrados, inclusive os não elegíveis.
- **`eligible_files`**: arquivos elegíveis segundo os tipos, tamanhos e limites suportados.
- **`assigned_files` / `unassigned_files`**: arquivos atribuídos à leitura por lotes ou que ficaram pendentes. Na opção `--no-auto-scope`, referem-se à seleção da primeira passagem.
- **`general_files_scanned` / `db_files_scanned`**: contagens próprias dos scanners; não representam testes funcionais, autenticação real ou segurança comprovada.
- **`BOUNDED_COMPLETE`**: conclusão do **escopo estático delimitado**, não certificação de ausência de vulnerabilidades. Relações entre lotes, comportamento em produção, backups, permissões efetivas de banco e testes da aplicação exigem verificações adicionais.
- **`INCOMPLETE`**: trabalho truncado, arquivo inacessível ou limite atingido; quantidade de arquivos não enumerados pode ser desconhecida.

O `--strict-coverage` altera **apenas o código de saída** em uma execução válida: `0` para cobertura estática efetiva concluída, `1` para incompleta e `2` para erro operacional/de argumentos. Não falha simplesmente porque encontrou achados suspeitos. Sem a opção, o comportamento de sucesso técnico permanece o anterior.

**Privacidade:** o manifesto de nomes é **desativado por padrão**. `--include-file-manifest` exige `--output` externo à árvore-alvo, lista no máximo 4.096 caminhos e registra omissões. Não inclui os conteúdos dos arquivos nem valores de `.env` privados; **os próprios nomes ainda podem ser sensíveis**, portanto não publique relatórios privados.

## 💻 Uso pelo terminal

Para executar com **Python 3.11+** a partir de um clone local:

~~~bash
git clone https://github.com/americashowspy-create/hybrid-engine.git
cd hybrid-engine
python3 -m hybrid_engine --version
python3 -m unittest discover -s tests -v
~~~

Também é possível instalar localmente com `python3 -m pip install .` para usar o comando `hybrid`.

Sem clonar, também funciona `python3 -m pip install git+https://github.com/americashowspy-create/hybrid-engine.git`.

**Comece por aqui — um comando só, somente leitura:**

~~~bash
python3 -m hybrid_engine check --target /caminho/do/projeto
~~~

Mostra a nota de saúde, o que corrigir primeiro e um resumo do mapa do projeto. Os itens de prioridade baixa aparecem como contagem; acrescente `--full` para a lista completa e `--history ARQUIVO` (fora do projeto) para comparar com a vez anterior. Os demais comandos abaixo são para quando você precisar de algo específico.

**Mapa da arquitetura e nota de saúde com histórico:**

~~~bash
python3 -m hybrid_engine map --target /caminho/do/projeto
python3 -m hybrid_engine health --target /caminho/do/projeto --history ~/hybrid-historico/projeto.json
~~~

**Projeto novo (prévia; acrescente `--apply` para criar):**

~~~bash
python3 -m hybrid_engine new --target ~/Projetos/meu-projeto --name "Meu Projeto"
~~~

**Auditoria padrão (leitura estática, saída fora do alvo), com o resumo ao lado:**

~~~bash
python3 -m hybrid_engine project-audit --target /caminho/do/projeto --output /tmp/hybrid-audit.json --summary /tmp/hybrid-audit.md
~~~

**CI: cobertura incompleta deve resultar em código 1:**

~~~bash
python3 -m hybrid_engine project-audit --target /caminho/do/projeto --output /tmp/hybrid-ci.json --strict-coverage
~~~

**Manifesto privado opcional:**

~~~bash
python3 -m hybrid_engine project-audit --target /caminho/do/projeto --output /tmp/hybrid-private.json --include-file-manifest
~~~

**Comparação com a primeira leitura limitada:**

~~~bash
python3 -m hybrid_engine project-audit --target /caminho/do/projeto --output /tmp/hybrid-legacy.json --no-auto-scope
~~~

**Ferramentas adicionais:**

~~~bash
python3 -m hybrid_engine assess --target /caminho/do/projeto --output /tmp/assessment.json
python3 -m hybrid_engine advise --report /tmp/assessment.json --output /tmp/advice.json
python3 -m hybrid_engine db-audit --target /caminho/do/projeto
python3 -m hybrid_engine gh-audit --repo OWNER/REPOSITORY --ref main
python3 -m hybrid_engine gh-verify --repo OWNER/REPOSITORY --pr 123
~~~

`assess` isolado mantém seu limite próprio de 250 arquivos. `gh-audit` é uma análise **remota separada**, não equivale ao `project-audit` com checkout. Para repositórios privados, operações de GitHub podem exigir um `GH_TOKEN` com acesso mínimo. Revisar scripts do alvo antes de optar por executá-los.

[Documentação técnica](docs/ASSESSMENT.md) · [Auditoria multidimensional](docs/PROJECT_AUDIT.md) · [Adaptador GitHub](docs/GITHUB_ADAPTER.md).

## 🧭 Qual fluxo pedir ao agente?

| Pedido | Finalidade | Permissão padrão |
| --- | --- | --- |
| `HYBRID AUDIT` | Revisar sistema e propor prioridades | Somente leitura |
| `HYBRID DEBUG` | Investigar erro específico | Investigar; corrigir após autorização |
| `HYBRID AUDIT-FIX` | Corrigir achado reproduzível | Branch/PR Draft somente se autorizado |
| `HYBRID BUILD` | Implementar recurso com critérios de aceite | Mudança revisável autorizada |
| `HYBRID REVIEW` | Revisar uma PR | Somente leitura |
| `HYBRID STATUS` | Retomar uma tarefa com evidências | Somente leitura |
| `HYBRID AUTO` | Escolher o fluxo adequado ao pedido | Não concede permissões automaticamente |

Essas expressões são **convenções portáteis**, não comandos nativos de todas as plataformas.

## 🧪 Validação e evidências

**v0.16.0 — simplificação:** 382 testes aprovados localmente em Python 3.11, 3.12 e 3.13 na branch da versão (6 novos). O comando `check` foi exercitado, somente leitura, em três projetos reais e privados. A atualização de um projeto com Guardian 0.15.0 foi exercitada de ponta a ponta. O resultado do CI hospedado deve ser conferido na PR.

**v0.15.0 — saneamento, rapidez, mapa, nota de saúde, projeto novo e gate de credenciais:** 376 testes aprovados localmente em Python 3.11, 3.12 e 3.13 na branch da versão (28 novos). As regras novas foram exercitadas, somente leitura, em três projetos reais e privados (React/Vite com Supabase); uma amostra dos resultados foi conferida no código, o que levou a agrupar órfãos por pasta, a ignorar laços em blocos e a corrigir um falso alarme de RLS ativado por laço em SQL. A atualização de um projeto com Guardian 0.14.0 foi exercitada de ponta a ponta. Nenhum tempo de carregamento foi medido, e o resultado do CI hospedado deve ser conferido na PR.

**v0.14.0 — detecção, relatório legível e Guardian:** 348 testes aprovados localmente em Python 3.11, 3.12 e 3.13 na branch da versão, incluindo 31 testes novos. Um projeto de exemplo com falhas propositais passou de 4 achados leves para 14, entre eles `.env` salvo no Git, chave do Stripe no código, tabelas sem RLS e SQL montado com texto. A atualização de um projeto com Guardian 0.13.0 foi exercitada de ponta a ponta. O resultado do CI hospedado deve ser conferido na PR da versão, não presumido.

**v0.12.0 — Guardian + Checkpoint:** 305 testes Python 3.11 aprovados na [PR #22](https://github.com/americashowspy-create/hybrid-engine/pull/22), incluindo 18 testes específicos do novo recurso; smoke da CLI aprovado no [GitHub Actions](https://github.com/americashowspy-create/hybrid-engine/actions/runs/47970328631). Esse resultado valida o código da PR, não as proteções administrativas de cada repositório-alvo.

**v0.11.2 — cobertura rastreável:** integrada à `main` no commit [`71b83204135fc2adde959149f20de2bcc98f141a`](https://github.com/americashowspy-create/hybrid-engine/commit/71b83204135fc2adde959149f20de2bcc98f141a).

- **287 testes Python aprovados** na PR [#20](https://github.com/americashowspy-create/hybrid-engine/pull/20), com CI e smoke da CLI bem-sucedidos no [GitHub Actions](https://github.com/americashowspy-create/hybrid-engine/actions/runs/44286423222).
- O **CI da própria `main`** também concluiu com sucesso após o merge, incluindo o smoke da CLI e a auditoria remota do repositório: [execução #44288317307](https://github.com/americashowspy-create/hybrid-engine/actions/runs/44288317307).
- Na **v0.11.1**, um teste independente com Codex relatou **261/261 arquivos elegíveis em dois lotes**, achado SQL após o 250º arquivo e limite honesto de **4.000/4.001 atribuídos**. Este teste externo não substitui validação específica da experiência de agentes na v0.11.2.

**O que foi validado:** suíte automatizada, comandos de CLI e execução estática por lotes em cenários controlados. **O que não foi certificado:** ausência de vulnerabilidades, segurança de produção, comportamento de todos os agentes ou qualidade de qualquer projeto externo.

[Changelog completo](CHANGELOG.md) · [Como contribuir](CONTRIBUTING.md).

## 🔒 Segurança e responsabilidade

Não envie tokens ou dados privados para prompts públicos. O framework não realiza automaticamente pentest ativo, acesso a banco real, migrações, merge ou deploy. Achados estáticos são **indícios**, e mudanças de alto impacto exigem revisão específica. Nunca reformule pedidos para contornar controles de segurança de uma plataforma.

**Para experimentar:** o repositório Hybrid é **público**; o **seu projeto-alvo** pode ser privado e requer acesso independente. Use repositórios de teste sob sua autorização. Envie problemas reproduzíveis sem segredos seguindo [CONTRIBUTING.md](CONTRIBUTING.md).

---

Documentação: [Comece aqui](docs/COMECE_AQUI.md) · [Projeto novo](docs/PROJETO_NOVO.md) · [Detecção e exceções](docs/DETECCAO.md) · [Qualidade e nota de saúde](docs/QUALIDADE.md) · [Prompts](docs/EXEMPLOS_DE_COMANDOS.md) · [Protocolo](AGENTS.md) · [Compatibilidade](docs/AGENT_COMPATIBILITY.md) · [Arquitetura](docs/ARCHITECTURE.md) · [Segurança](docs/SECURITY.md) · [English](docs/README_EN.md).

**Projeto independente e aberto, sob licença [MIT](LICENSE).** O Hybrid aplica métodos próprios de análise e organização do trabalho; não é integração oficial de fornecedores de IA.