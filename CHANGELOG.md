# Changelog

## [0.17.1] — Correções no modelo da nota em cada PR

Só o workflow `hybrid-check.yml` muda (o exemplo, o que `hybrid new` cria e o deste repositório).
As auditorias e o Guardian (0.16.0) são os mesmos.

- **Falha não deixa mais o check vermelho.** Cada passo tolera a própria falha, e o comentário
  diz qual passo falhou. Antes ficava o comentário antigo, sem aviso.
- **Sem pip.** O Hybrid Engine é buscado direto da tag, sem baixar nada do PyPI.
- **Arquivo do projeto não é carregado por engano.** Um `types.py` na raiz, por exemplo, seria
  executado no lugar do módulo do Python; `PYTHONSAFEPATH` impede isso.
- **O comentário mostra o commit** a que a nota se refere.
- **Cabeçalho mais preciso** sobre o token automático do GitHub.

Quem já copiou o arquivo da v0.17.0 deve copiá-lo de novo.

## [0.17.0] — Experiência de uso: resumo mais claro, alerta do `.env` calibrado, Windows e nota em cada PR

Nenhuma regra de detecção foi removida. O JSON só ganhou campos novos.

### Resumo do `check`

- **"Incompleta" passa a dizer o motivo.** O resumo nomeia o arquivo que ficou de fora e por
  quê (por exemplo, 293 KB contra o limite de 256 KB), ou o limite atingido. Arquivo entre
  128 KB e 256 KB, lido para segurança mas fora da análise de estrutura, também é nomeado.
  No JSON: `coverage_summary.left_out_examples` e `file_byte_limit`.
- **Contagem sem ambiguidade.** Auditoria completa mostra só "Arquivos analisados: N". Antes
  aparecia "198 de 199 elegíveis" quando o arquivo restante tinha sido lido só pela checagem
  de banco, e "238 de 238" numa auditoria incompleta.
- **Pedido pronto para colar.** O resumo termina com um bloco de texto para pedir, no chat do
  projeto, a correção do primeiro item: confirmar antes, menor mudança, branch nova, teste e
  PR em rascunho. É uma sugestão; não autoriza nada sozinho.
- **Nome de arquivo estranho não derruba mais a auditoria.** Um arquivo com quebra de linha,
  `\` ou `:` no nome fazia o comando terminar com erro. Agora ele fica de fora, e o resumo
  diz isso.

### Alerta do `.env`

- **`.env` salvo no Git é graduado pelos nomes das variáveis.** De um `.env` que o Git já
  rastreia, só os nomes são lidos; os valores são descartados na hora e nunca aparecem. Se
  todas as variáveis têm prefixo público (`VITE_`, `NEXT_PUBLIC_` e semelhantes), o alerta
  passa a ser `ENV_FILE_TRACKED_PUBLIC`, médio, em vez do crítico que limitava a nota a 59.
  Qualquer outro nome, um nome privilegiado sob prefixo público, ou um arquivo que não dá
  para interpretar mantém o alerta crítico.
- **Muda uma promessa antiga:** antes, nenhum `.env` era aberto. Agora isso vale para o
  `.env` fora do Git. Os valores continuam sem ser lidos em qualquer caso.
- A orientação avisa para não parar de rastrear o arquivo antes de configurar as variáveis
  no serviço de publicação: projetos criados no Lovable publicam a partir dele.

### Nota e leitura

- **Sem nota quando a leitura não sustenta uma nota.** Pasta sem código, ou projeto com a
  maior parte do código em linguagem de leitura parcial, deixa de receber nota alta: o
  resumo mostra "Sem nota" e o motivo. No JSON, `health.overall` e as notas por área ficam
  `null`, e `health.unscored_reason` traz `NO_CODE_FOUND` ou `MOSTLY_UNSUPPORTED_LANGUAGES`.
- **Credenciais em mais arquivos:** PHP, Ruby, Java, Kotlin, C#, Dart, Swift, C/C++, Scala
  e Elixir passam a ser lidos em busca de credenciais. O resumo avisa que essa leitura é
  parcial, também para Go e Rust. `coverage.languages` traz a contagem.
- **Vue, Svelte, Astro, `.mjs`, `.cjs`, `.mts` e `.cts`** passam pelas mesmas regras de
  segurança por linha do JavaScript.
- Projeto sem código conta "Testes" como "não se aplica", em vez de 100.

### Importação de relatórios (`evidence-import`)

- **Relatório real do Semgrep importa sem ajuste manual.** O SARIF do Semgrep 1.190.0 era
  recusado. Passam a ser aceitos: `uriBaseId` `%SRCROOT%` (lido como relativo à raiz do
  projeto), nome de ferramenta com espaço (`Semgrep OSS` vira `Semgrep-OSS`), versão em
  `semanticVersion` e identificador de regra de até 200 caracteres (antes, 100).
- **Severidade correta:** resultado sem `level` herda o nível da regra descrita em
  `tool.driver.rules`. Antes, todo achado importado assim saía como médio.
- **Supressão não é aceita:** um achado silenciado no código fazia o relatório inteiro ser
  recusado. Agora ele entra como os demais (`NEEDS_VALIDATION`) e fica listado em
  `evidence_bridge.sarif_suppressions`. A justificativa escrita não é lida.
- **Resumo em português:** `--format markdown` mostra ferramenta e versão, achados por
  gravidade com a regra que acusou cada ponto, os silenciados marcados e um pedido pronto
  para conferir o primeiro. `--lang en` para inglês. `evidence_bridge.tools` é novo no JSON.
- **Travas mantidas:** o caminho continua relativo e exato; outras bases, índice de
  artefato e mais de um local por resultado continuam recusados; o nome da ferramenta não
  vira texto livre; todo achado importado continua `suspected`, com o Advisor em `BLOCKED`.
- Caminho absoluto no relatório é recusado com a orientação de rodar a ferramenta na raiz
  do projeto, sem repetir o caminho na mensagem.
- Conferido só com o Semgrep 1.190.0, com regras locais e sem rede. Outras ferramentas,
  pacotes de regras do registro, relatórios grandes e Semgrep no Windows **não foram
  testados**. Um relatório real não declara escopo, então a importação dele continua
  `INCOMPLETE`. Detalhes em `docs/ASSESSMENT.md`.

### Windows

- **As auditorias funcionam no Windows nativo, sem WSL.** Onde não existe leitura relativa a
  descritor, entra um leitor portátil: cada parte do caminho é conferida antes e depois da
  leitura, e links simbólicos e junções são recusados. É uma conferência em volta da
  leitura, não um descritor mantido aberto: uma troca feita e desfeita durante a leitura
  não seria notada.
- A suíte inteira roda em um executor Windows do GitHub Actions a cada PR. Ficam marcados
  como não aplicáveis os testes com recursos só de POSIX e os do **Guardian, que ainda não
  foi adaptado ao Windows nativo** (codificação e fim de linha dos arquivos). Para o
  Guardian, use o WSL.
- No Linux, a suíte inteira roda também com o leitor portátil forçado.
- Saída no terminal com página de código antiga troca o caractere que não existe nela, em
  vez de terminar com erro. Arquivos gravados com `--output` e `--summary` seguem em UTF-8.

### Nota em cada PR

- **`examples/github/hybrid-check.yml`**: workflow que calcula a nota da branch base e a da
  PR e publica um comentário com a tabela e a diferença por área; o resumo completo fica na
  página da execução. Não reprova a PR, não executa código do projeto e não usa segredos.
  A única permissão de escrita é a de comentar na PR.
- Projetos criados com `hybrid new` já recebem o arquivo. Este repositório usa o mesmo
  workflow nas próprias PRs.

### Terminal

- `hybrid check PASTA` funciona sem `--target`, que continua aceito. Vale para todos os
  comandos que leem uma pasta local.
- `hybrid` sozinho mostra por onde começar, com código de saída 0 (antes, erro 2).
- Mensagens claras para pasta inexistente, arquivo, link do GitHub e comando digitado errado.
- `hybrid --help` agrupa os comandos por uso.
- `hybrid new` mostra um texto legível no terminal. Com a saída redirecionada continua em
  JSON; `--format text|json` escolhe.

### Documentação

- `README.md` reorganizado: instalação, um comando e um exemplo de resultado vêm primeiro. O
  registro de validação por versão passou para o fim deste arquivo.
- **Plano de validação de segurança** (`docs/SECURITY_VALIDATION_ROADMAP.md`): separa o que
  existe (importação offline de relatórios, desde a v0.10.0) do que é só proposta (fases B,
  C e D). Uma fase só começa com necessidade real apontada pelo responsável, a etapa
  anterior funcionando com relatórios reais e autorização específica; nenhuma cria regra,
  comando ou dependência obrigatória.

### Guardian

- Sem mudanças: continua na versão 0.16.0. Projetos que já estão nela não precisam atualizar.

## [0.16.0] — Simplificação: um comando de entrada, menos regras, menos ruído

Nenhuma regra de detecção foi removida e o JSON não mudou de formato.

- **`hybrid check --target PASTA`**: ponto de entrada único. Mostra a nota de saúde, o que
  corrigir primeiro e um resumo do mapa do projeto. Aceita `--full`, `--lang` e `--history`.
- **Menos ruído na tela**: itens de prioridade baixa aparecem como contagem por tipo;
  `--full` mostra a lista. Vale também para `project-audit --format markdown`. O arquivo
  gravado com `--summary` continua completo.
- **`AGENTS.md` em uma página**, organizado por tarefa (auditar, corrigir, projeto novo,
  banco, Guardian) em vez de camadas por versão. As regras de segurança são as mesmas.
- **Guardian 0.16.0 — sem "PR de registro"**: estado e handoff são atualizados na própria
  PR da tarefa; a integração fica registrada pelo Git. A instrução gerada para os agentes
  passa a dizer isso. Projetos com regra própria de registro não são alterados.
- **Lockfile grande não derruba a auditoria**: `package-lock.json` e equivalentes acima do
  limite de tamanho deixavam o resultado `INCOMPLETE` e a nota "provisória". Eles deixam de
  contar como arquivo elegível; a checagem de presença de lockfile continua.

## [0.15.0] — Saneamento, rapidez, mapa da arquitetura, nota de saúde e projeto novo

### Saneamento e rapidez (somente leitura)

- `ORPHAN_SOURCE_FILES`, `UNUSED_DEPENDENCY`, `UNREFERENCED_ASSETS` e `NEAR_DUPLICATE_SOURCE`:
  arquivos de código, bibliotecas e arquivos estáticos sem referência no texto lido, e
  arquivos quase iguais. Órfãos e assets são agrupados por pasta.
- `HEAVY_STATIC_ASSETS`, `QUERY_IN_LOOP`, `ROUTES_NOT_LAZY`, `HEAVY_LIBRARY_IMPORT`,
  `SELECT_ALL_COLUMNS` e `FK_WITHOUT_INDEX`: indícios de lentidão. Nada é medido.
- Uma leitura única e limitada do projeto (6.000 arquivos, 512 KB cada, 64 MB) alimenta
  todas as regras. Se a leitura for parcial, as regras que dependem de ter visto tudo não
  são emitidas, e isso fica registrado em `coverage.quality.rules_withheld`.
- Apelidos de importação, pontos de entrada, rotas por arquivo e nomes montados em tempo
  de execução são tratados de forma conservadora para reduzir falso alarme.

### Mapa da arquitetura e nota de saúde

- `hybrid map`: tecnologias, módulos, dependências entre módulos (com diagrama Mermaid),
  maiores arquivos, pontos de entrada e onde a interface acessa dados.
- `hybrid health` e seção "Nota de saúde" no resumo: nota de 0 a 100 por área. `--history`
  grava a nota fora do projeto e mostra a diferença para a auditoria anterior.
- `project-audit` inclui `architecture_map` e `health` no JSON; a dimensão de desempenho
  passa de `NOT_VERIFIED` para `PARTIAL_STATIC`.

### Projeto novo

- `hybrid new --target PASTA --name NOME [--stack web|python|generic] [--guardian MODO]`:
  prévia por padrão; com `--apply` cria `.gitignore` de segredos, `.env.example`,
  `README.md`, `docs/REQUISITOS.md`, `docs/PLANO.md`, `.editorconfig`, CI e Guardian.
  Nunca sobrescreve, não faz commit e não gera o código da aplicação.

### Guardian 0.15.0

- O gate (`verify`) reprova mudança que adiciona credencial em linha nova ou arquivo com
  nome de segredo. Só linhas adicionadas; o valor nunca é mostrado; exceções justificadas
  em `.hybrid-ignore.json`; `"secret_gate": false` na política desliga.
- `finish` informa o bloqueio antes de gravar qualquer coisa.
- `status` funciona antes do primeiro commit.
- `init`, a partir de um checkout do Hybrid, inclui módulos e dependências detectados.

### Correções

- `TABLE_WITHOUT_RLS` (0.14.0) acusava tabelas cujo RLS é ativado por laço em PL/pgSQL
  (`EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY', t)`). Agora as
  tabelas citadas no mesmo arquivo contam como protegidas. Encontrado em projeto real.

### Compatibilidade

- Assessment schema v1 mantido; campos novos são aditivos. O Advisor aceita as métricas
  `files`, `kilobytes`, `occurrences` e `similarity_percent`.
- Projetos já auditados podem ver **mais achados**, quase todos de prioridade baixa.
- Projetos com Guardian passam a ter o gate de credenciais depois de `guardian upgrade`.

### Validação e limites

- **376 testes aprovados localmente** em Python 3.11, 3.12 e 3.13 (28 novos).
- Regras exercitadas, somente leitura, em três projetos reais e privados. Uma amostra dos
  resultados foi conferida no código; nem todo achado foi verificado.
- "Sem uso" significa sem referência no texto lido. Importações dinâmicas, nomes vindos
  do banco e plugins carregados pelo nome podem não ser vistos.
- Nenhum tempo de carregamento, plano de consulta ou peso real de página foi medido.
- A nota de saúde compara o mesmo projeto ao longo do tempo. Não é certificação.
- Uso de dependências Python e bibliotecas vulneráveis continuam fora do alcance.

## [0.14.0] — Detecção ampliada, relatório legível e Guardian em um passo

### Detecção

- 24 regras no scanner (eram 6): chaves de Stripe, OpenAI, Anthropic, Slack, Resend,
  SendGrid e Google, tokens `github_pat_`, JWT `service_role` do Supabase (a chave
  pública `anon` não é reportada), URL de banco com senha, credencial fixa no código,
  SQL montado com texto, `innerHTML`, `shell=True`, `pickle`/`yaml.load`, `eval`/`exec`
  em Python, verificação TLS desativada e CORS curinga. Todas com orientação no Advisor.
- `ENV_FILE_TRACKED` e `ENV_FILE_NOT_IGNORED`: `.env` privado registrado no índice do
  Git ou sem regra no `.gitignore`. O arquivo não é aberto, o `git` não é executado e o
  relatório aponta a pasta, não o nome do arquivo.
- `TABLE_WITHOUT_RLS`: tabela do schema `public` criada nas migrações do Supabase sem
  `ENABLE ROW LEVEL SECURITY`. Lê todos os `.sql` de `supabase/`, fora do limite de 250
  arquivos; fica `INCOMPLETE`, sem acusar nada, se algum não puder ser lido.
- A pasta `.hybrid-guardian/` deixa de ser analisada como código do projeto.

### Exceções com justificativa

- `.hybrid-ignore.json` na raiz do alvo move falsos positivos revisados para a lista
  `suppressed`, que continua no relatório e na contagem. Justificativa obrigatória;
  entradas inválidas ou do tipo "tudo em todos os arquivos" são recusadas e contadas.
- O próprio Hybrid declara como exceção os dados sintéticos de `tests/`.

### Relatório legível

- `project-audit --format markdown` imprime um resumo em português (ou `--lang en`),
  agrupado em "Corrigir primeiro", "Corrigir depois" e "Manutenção", com as exceções
  declaradas e o que não foi verificado. `--summary CAMINHO` grava o resumo junto do JSON.
- `init`, `inspect`, `run` e `status` passam a ter descrição na ajuda.

### Guardian

- `finish` lista de uma vez tudo o que falta, com o comando para resolver cada item.
- `finish --update-docs` anexa a nota a `HANDOFF.md` e `CURRENT_STATE.md`; `--run-tests`
  e `--test-command` rodam os testes do projeto e gravam o resultado real no checkpoint;
  `--push` envia a branch de trabalho. Falha em qualquer etapa não deixa resíduo.
- `history` lista checkpoints com o commit de cada um. `restore` abre uma branch nova no
  commit do checkpoint, sem apagar nem reescrever nada.
- `init` pré-preenche arquitetura e estado com sinais detectados (`NOT_VERIFIED`) e
  nunca reescreve documentos de contexto existentes.
- `status` avisa sobre arquivos com nome de segredo rastreados pelo Git.
- O workflow gerado usa `actions/checkout@v5` e `actions/setup-python@v6`.
- `guardian upgrade` a partir da 0.13.0 foi exercitado de ponta a ponta.

### Compatibilidade

- Assessment schema v1 mantido; campos novos são aditivos (`suppressed`, `suppressions`,
  `coverage.env_exposure`, `coverage.rls_coverage`, contagens em `summary`).
- Projetos auditados antes podem ver **mais achados** com as mesmas fontes. Uma
  verificação de RLS incompleta torna a cobertura `INCOMPLETE`.
- Checkpoints ganham `tests_source` e, quando houver execução, `tests_evidence`;
  checkpoints antigos continuam válidos.

### Validação e limites

- **348 testes aprovados localmente** em Python 3.11, 3.12 e 3.13 (31 novos). O CI passa
  a rodar nas três versões; o resultado hospedado deve ser lido na PR, não presumido.
- Projeto de exemplo com falhas propositais: de 4 achados leves para 14, incluindo
  `.env` no Git, chave do Stripe, tabelas sem RLS e SQL montado com texto.
- Continuam fora do alcance: bibliotecas vulneráveis, histórico do Git, conteúdo de
  `.env`, estado real do banco. Compatibilidade de SARIF de ferramentas externas com o
  `evidence-import` **não foi verificada**. Nenhum projeto real de terceiros foi auditado
  nesta versão.

## [0.13.0] — Guardian `finish`, `merge` e `upgrade`

- `guardian upgrade`: atualiza num projeto apenas os arquivos do próprio Guardian
  (script, workflow, guias, seção marcada em `AGENTS.md`/`CLAUDE.md` e versão na
  política). Não toca em `context/`, checkpoints, onboarding, modo nem `CODEOWNERS`.
  Arquivo alterado pelo projeto bloqueia a atualização, salvo `--replace-customized`.
- Novo `.hybrid-guardian/manifest.json` com hashes dos arquivos instalados, para
  detectar essas alterações. A 0.12.0 é reconhecida por hashes embutidos.

- `guardian finish`: checkpoint, verificação e commit em um passo, só em branch de
  trabalho. Sem `--apply`, apenas prévia. Recusa conflitos, nomes típicos de
  arquivos de segredo e arquivos não rastreados sem `--include-untracked`. Se o
  gate reprovar, não deixa checkpoint nem commit. Nunca faz push.
- `guardian merge`: integra uma PR somente se `guardian-gate` e os demais checks do
  commit exato estiverem verdes. Usa o `gh` autenticado do usuário e exige `--apply`.
  Não impede merge pelo site do GitHub; para isso continua necessário o Ruleset.
- Correção: falha do git ao listar alterações agora gera `ERROR` com código 2, em vez de traceback.

## [0.12.0] — Guardian + Checkpoint (PR #22)

- Novo módulo opcional `hybrid_engine.guardian`, acessível também por
  `hybrid guardian`. Não modifica projetos externos sem `--apply`.
- Instala política local, orientação em `AGENTS.md`/`CLAUDE.md`, documentação
  de arquitetura/decisões/estado/handoff, workflow GitHub e guia de Rulesets.
- Três modos: `guided`, `protected` e `strict`; este último requer
  `--owner @usuario` para gerar regras CODEOWNERS.
- Onboarding registrado do próximo programador/agente e checkpoint com
  SHA-256 de arquivos alterados, incluindo remoções, para validação em PR.
- O gate verifica checkpoint, onboarding e atualização de estado/handoff
  no modo protegido. No modo rígido, rejeita checkpoint com `tests=FAILED`.
- Sem overwrites silenciosos; prévia não mutante, proteção contra caminhos
  simbólicos e limite para arquivos ou mudanças excessivos.
- **Importante:** proteção real de `main` só após um administrador exigir
  PR, aprovações e check `guardian-gate` no GitHub. O checkpoint armazena
  metadados, não cria commit/push ou backup de dados.
- **VALIDADA NO HEAD DA PR #22:** 305 testes Python 3.11 aprovados no GitHub Actions, incluindo 18 testes novos, com smoke da CLI bem-sucedido ([run #47970328631](https://github.com/americashowspy-create/hybrid-engine/actions/runs/47970328631)). Resultado de CI na main pós-merge ainda não verificado.
- Recurso instalado no **Hybrid Engine**, mas não aplicado automaticamente
  em repositórios de terceiros.

## [0.11.2] — integrada à main (18/11/2026, PR #20)

- `coverage_summary` no `project-audit` com arquivos enumerados,
  elegíveis, atribuídos, não atribuídos e leituras dos scanners; o resumo
  compacto mostra os mesmos indicadores, inclusive com `--no-auto-scope`.
- `--strict-coverage` opcional: código **1** se a cobertura estática
  efetiva é `INCOMPLETE`; relatório continua sendo gerado. Código **0**
  mantém o significado de execução bem-sucedida, nunca de segurança certificada.
  Erros operacionais continuam gerando código **2**.
- `--include-file-manifest` explicitamente opcional e exigindo `--output`
  externo à árvore auditada: caminhos relativos por lote e pendências,
  truncados a 4.096 caminhos, priorizando pendências.
- Nenhuma saída de conteúdo de código ou `.env` privado; mantém `assessment`
  e `advisor` da análise original, sem execuções de scripts ou acesso a banco.
- Testes de regressão com 261 arquivos, 1 lote pendente, privacidade,
  limites de manifesto e comparação com `--no-auto-scope`.
- **VALIDADA:** 287 testes Python 3.11 aprovados na [PR #20](https://github.com/americashowspy-create/hybrid-engine/pull/20), com smoke CLI e CI hospedado aprovados na PR ([run #44286423222](https://github.com/americashowspy-create/hybrid-engine/actions/runs/44286423222)) e no commit de integração da main ([run #44288317307](https://github.com/americashowspy-create/hybrid-engine/actions/runs/44288317307)). Merge: `71b83204135fc2adde959149f20de2bcc98f141a`. Testes externos específicos da 0.11.2 com outros agentes permanecem não verificados.

## [0.11.1] — integrada à main (18/11/2026, PR #19)

- `project-audit` tenta automaticamente análise offline em lotes de até 250
  arquivos exatos quando a primeira varredura trunca por limite de arquivos.
- Limite de 16 lotes, exclusão de .env privados, saídas fora da árvore do alvo,
  sem invocar scripts, SQL, redes ou operações de GitHub.
- Relatório `workspace` aditivo, com contagem de arquivos elegíveis,
  cobertura por lote, achados e ordens consolidados, limites explícitos,
  sinalização de faltas, separação do estado da varredura original.
- `--no-auto-scope` mantém o comportamento da v0.11 para comparação.
- Guia de compatibilidade Codex/ChatGPT/Claude, sem instruções para contornar
  restrições de segurança e sem alegar integração nativa.
- Documentação de onboarding e README atualizados, com histórico real da v0.11.0.
- **HOMOLOGADA:** GitHub Actions passou 275 testes; validação externa no Codex relatou análise de 261 arquivos elegíveis em dois lotes, sem alterações no projeto sintético. Commit de merge `4b1b3b4`.

## [0.11.0] — integrada em 2026-11-17

- Project Audit com Assessment + Advisor em modo read-only.
- Safe Handoff privado com escopo de arquivos e SHA de revisão.
- Scanner AST particionado e declaração explícita de incompletude.
- 266 testes locais aprovados na candidata final (HEAD `670f07e`).
- PR #18 integrada à main em `1289684185e48cfbefc9bea7e3f1fe4f9e2a8513`.
- CI hospedado falhou sem apresentar etapas; não declarar aprovação.

## [0.10.0] — 2026-11-17 (beta offline)

Integrado à `main` pela PR #15, após homologação local (251 testes Python 3.11 e piloto
Radar Artístico offline com 12 ordens de revisão e projeto intacto). GitHub Actions
hospedado **NOT_VERIFIED** por falha sem logs e franquia esgotada. O código foi
homologado na branch no commit `f028e8b`; alterações desta preparação são apenas
versão e documentação, sem alterar a lógica de avaliação.

### Funcionalidades integradas na versão beta

- Assessment offline unificado, Advisor determinístico e importação JSON/SARIF
  limitada de evidências externas, sem ferramentas ou modelos obrigatórios.
- Orçamentos globais de enumeração, estrutura/imports locais e package managers/
  workspaces; cache de bytes limitado por assessment.

### Consolidação pré-PR (base 8ee1285)

- Corrigida herança de workspace/lockfile: `*` não atravessa separadores; `**`
  corresponde a níveis explícitos; globs não suportados indicam cobertura incompleta.
- Corrigida omissão silenciosa de arquivos substituídos por symlinks; nomes sem
  UTF-8 produzem cobertura incompleta sem derrubar o relatório. Caminhos relativos
  acima de 1024 caracteres são excluídos com cobertura incompleta, preservando o
  contrato assess → advise.
- Resolução Python prioriza packages sobre módulos homônimos; imports relativos
  fora do package e alvos JS/TS ambíguos ficam não resolvidos, sem arestas inventadas.
- Evidence Bridge isola fontes sem SHA por arquivo/run e repositórios declarados
  distintos; Advisor rejeita confiança/origem contraditórias em evidências externas.
- Limitada expansão de escopos, quantidade global de caminhos e saída JSON
  consolidada, que deve caber no limite de entrada de 8 MiB do Advisor.
- Smoke tests offline de assessment/Advisor/Evidence Bridge preparados no workflow;
  executados apenas localmente nesta missão. GitHub Actions NOT_VERIFIED.

### Compatibilidade e limitações

- Sem novas dependências runtime, comandos ou alterações no schema_version=1.
  Campos de proveniência repository/snapshot_partition e unresolved_imports são
  aditivos. A integração preservou as funcionalidades existentes da v0.9, acrescentando os módulos beta.
- IDs de evidências com SHA conhecido e sem repositório novo preservados. Sem SHA
  ou com namespace repository explícito, a identidade muda para impedir mistura.
- Relatórios antigos sem SHA que já misturaram múltiplas fontes podem ser rejeitados
  pelo Advisor: reimporte os arquivos originais para particionamento correto.
- Globs antes aceitos por interpretação excessivamente ampla agora podem gerar
  INCOMPLETE; relatórios grandes/expansivos antes aceitos agora são rejeitados.
- Nenhuma alegação de ferramenta externa é confirmação de vulnerabilidade; revisão
  independente continua obrigatória. O tratamento macOS de pai /tmp canônico é
  preservado e symlink no arquivo final permanece bloqueado.

Evidências, resultados reais dos testes e ressalvas: docs/EXECUTION_PLAN.md.

## Registro de validação por versão

Movido do README. Descreve o que foi testado em cada versão, na época.

**v0.17.0 — experiência de uso:** 467 testes aprovados localmente em Python 3.11, 3.12 e 3.13 (5 deles só rodam no Windows), e de novo com o leitor portátil forçado. No GitHub Actions, a suíte inteira passou também em um executor Windows; lá ficam marcados como não aplicáveis os 46 testes do Guardian e os que usam recursos só de POSIX. O `check` foi exercitado, somente leitura, em três projetos reais e privados: em um deles o alerta do `.env` passou de crítico para médio e o motivo da análise incompleta apareceu com o nome do arquivo. O workflow de nota em PR rodou na própria PR desta versão. **Não testado:** Guardian no Windows, relatórios de outras ferramentas além do Semgrep, e o workflow de PR dentro de outro projeto.

**v0.16.0 — simplificação:** 382 testes aprovados localmente em Python 3.11, 3.12 e 3.13 na branch da versão (6 novos). O comando `check` foi exercitado, somente leitura, em três projetos reais e privados. A atualização de um projeto com Guardian 0.15.0 foi exercitada de ponta a ponta. O resultado do CI hospedado deve ser conferido na PR.

**v0.15.0 — saneamento, rapidez, mapa, nota de saúde, projeto novo e gate de credenciais:** 376 testes aprovados localmente em Python 3.11, 3.12 e 3.13 na branch da versão (28 novos). As regras novas foram exercitadas, somente leitura, em três projetos reais e privados (React/Vite com Supabase); uma amostra dos resultados foi conferida no código, o que levou a agrupar órfãos por pasta, a ignorar laços em blocos e a corrigir um falso alarme de RLS ativado por laço em SQL. A atualização de um projeto com Guardian 0.14.0 foi exercitada de ponta a ponta. Nenhum tempo de carregamento foi medido, e o resultado do CI hospedado deve ser conferido na PR.

**v0.14.0 — detecção, relatório legível e Guardian:** 348 testes aprovados localmente em Python 3.11, 3.12 e 3.13 na branch da versão, incluindo 31 testes novos. Um projeto de exemplo com falhas propositais passou de 4 achados leves para 14, entre eles `.env` salvo no Git, chave do Stripe no código, tabelas sem RLS e SQL montado com texto. A atualização de um projeto com Guardian 0.13.0 foi exercitada de ponta a ponta. O resultado do CI hospedado deve ser conferido na PR da versão, não presumido.

**v0.12.0 — Guardian + Checkpoint:** 305 testes Python 3.11 aprovados na [PR #22](https://github.com/americashowspy-create/hybrid-engine/pull/22), incluindo 18 testes específicos do novo recurso; smoke da CLI aprovado no [GitHub Actions](https://github.com/americashowspy-create/hybrid-engine/actions/runs/47970328631). Esse resultado valida o código da PR, não as proteções administrativas de cada repositório-alvo.

**v0.11.2 — cobertura rastreável:** integrada à `main` no commit [`71b83204135fc2adde959149f20de2bcc98f141a`](https://github.com/americashowspy-create/hybrid-engine/commit/71b83204135fc2adde959149f20de2bcc98f141a).

- **287 testes Python aprovados** na PR [#20](https://github.com/americashowspy-create/hybrid-engine/pull/20), com CI e smoke da CLI bem-sucedidos no [GitHub Actions](https://github.com/americashowspy-create/hybrid-engine/actions/runs/44286423222).
- O **CI da própria `main`** também concluiu com sucesso após o merge, incluindo o smoke da CLI e a auditoria remota do repositório: [execução #44288317307](https://github.com/americashowspy-create/hybrid-engine/actions/runs/44288317307).
- Na **v0.11.1**, um teste independente com Codex relatou **261/261 arquivos elegíveis em dois lotes**, achado SQL após o 250º arquivo e limite honesto de **4.000/4.001 atribuídos**. Este teste externo não substitui validação específica da experiência de agentes na v0.11.2.

**O que foi validado:** suíte automatizada, comandos de CLI e execução estática por lotes em cenários controlados. **O que não foi certificado:** ausência de vulnerabilidades, segurança de produção, comportamento de todos os agentes ou qualidade de qualquer projeto externo.
