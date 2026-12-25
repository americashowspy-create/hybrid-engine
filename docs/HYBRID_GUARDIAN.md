# Hybrid Guardian + Checkpoint — v0.16.0

O Hybrid Guardian é um **recurso opcional, instalável em qualquer repositório Git local**, para manter a continuidade do projeto quando diferentes programadores e agentes de IA participam do desenvolvimento. O instalador não exige dependências Python externas em tempo de execução; o gate instalado pode ser executado independentemente do checkout do Hybrid Engine.

O componente entrega **três mecanismos complementares**:

- **Anjo da Guarda**: arquivos `AGENTS.md`/`CLAUDE.md` com regras compartilhadas, documentação de arquitetura/decisões/estado, CI de verificação e instruções de proteção da `main`.
- **Onboarding**: registro de entrada em que um agente declara que recebeu a política e os documentos; o registro aponta para hashes do contexto. Não comprova identidade nem compreensão.
- **Checkpoint**: JSON versionável que relaciona alterações de uma branch a caminhos e hashes SHA-256 dos seus conteúdos. O gate exige um registro compatível com o estado mais recente da PR, quando o modo é `protected` ou `strict`.

## A. Instalar em um projeto-alvo

```bash
# Rode na raiz do checkout do Hybrid Engine que já inclui este módulo.
python3 -m hybrid_engine.guardian init \
  --target /caminho/repositorio-alvo --mode protected

# Revise a prévia (nenhum arquivo é alterado).
python3 -m hybrid_engine.guardian init \
  --target /caminho/repositorio-alvo --mode protected --apply
```

No modo `strict`, informe também o dono ou equipe da revisão obrigatória:

```bash
python3 -m hybrid_engine.guardian init \
  --target /caminho/repositorio-alvo --mode strict \
  --owner @org/equipe --apply
```

Para uma branch padrão diferente de `main`, use `--default-branch nome`. O instalador só aceita o **topo de um repositório Git existente**; não cria um repositório remoto nem escreve fora do alvo. Um arquivo existente de nome reservado que tenha conteúdo diferente **bloqueia a instalação** (exceção: adição delimitada de instruções em `AGENTS.md` e `CLAUDE.md`, e inclusão opcional de CODEOWNERS). A opção `--apply` habilita gravação; sem ela, o comando mostra apenas a prévia.

Arquivos criados:

```text
AGENTS.md                  # seção HYBRID_GUARDIAN delimitada
CLAUDE.md                  # mesma instrução para agentes compatíveis
.github/workflows/hybrid-guardian.yml
.github/CODEOWNERS         # apenas se --owner for informado
.hybrid-guardian/
  guardian.py              # gate autocontido: status, checkpoint, verify, finish, history, restore
  manifest.json            # hashes dos arquivos do Guardian, usados pelo upgrade
  policy.json
  README.md
  GITHUB_SETUP.md
  context/ARCHITECTURE.md
  context/DECISIONS.md
  context/CURRENT_STATE.md
  context/HANDOFF.md
  onboarding/              # é criado quando o primeiro agente confirma entrada
  checkpoints/             # é criado quando o primeiro registro é salvo
```

**A instalação não confirma a arquitetura real do projeto**. Desde a v0.14.0, `ARCHITECTURE.md` e `CURRENT_STATE.md` nascem com uma seção "Detected at install" montada só a partir dos nomes dos arquivos rastreados e dos nomes dos scripts do `package.json` (tecnologias, pastas, migrações SQL, testes, workflows, branch e commit). É um ponto de partida: os documentos continuam marcados `NOT_VERIFIED` até que o responsável os valide. Depois de criados, os documentos de contexto pertencem ao projeto e o instalador nunca mais os compara nem reescreve. Um humano ou agente autorizado deve registrar os invariantes de negócios, UI/UX, testes e operação.

## B. O ciclo de trabalho obrigatório

1. Novo agente/colaborador lê os documentos e confirma o commit, branch, restrições e tarefas abertas. Em seguida registra explicitamente a entrada com `python3 .hybrid-guardian/guardian.py onboard --target . --agent "Claude Code" --acknowledge --apply`. O arquivo de onboarding também deve ser versionado na PR.
2. Cria uma branch isolada. Mudanças em `main` não são necessárias para preparar uma PR.
3. Documenta alterações e regressões evitadas em `CURRENT_STATE.md` e `HANDOFF.md`.
4. Registra um checkpoint da diferença em relação à branch principal. Nos modos `protected` e `strict`, o comando recusa criar o checkpoint sem um onboarding novo na branch:

   ```bash
   python3 .hybrid-guardian/guardian.py checkpoint --target . \
      --base-ref origin/main --note "Corrigida a ordenação do menu" --tests PASSED --apply
   ```

5. Executa `git add`, `git commit` e `git push` normalmente. O checkpoint **não faz commit, push, upload ou cópia do código**. Ele contém apenas nomes relativos e hashes dos arquivos modificados, inclusive exclusões, além de nota, status dos testes e referência base.
6. Antes de integrar, o workflow `guardian-gate` confere se existe **registro novo de onboarding e checkpoint novo na PR** que corresponde ao conjunto atual de arquivos e conteúdos. Se alguém alterou código após o último registro, a PR precisa de novo checkpoint.
7. A `main` só fica **tecnicamente bloqueada** se o administrador do GitHub configurar o Ruleset exigindo `guardian-gate`, PRs e revisões adequadas; veja `GITHUB_SETUP.md` após instalar.

Teste local:

```bash
python3 .hybrid-guardian/guardian.py verify --target . --base-ref origin/main
python3 .hybrid-guardian/guardian.py status --target .
```

### Atalhos: `finish` e `merge`

```bash
# Prévia; acrescente --apply para gravar checkpoint, verificar e fazer o commit.
python3 .hybrid-guardian/guardian.py finish --target . \
   --base-ref origin/main --note "Corrigida a ordenação do menu" --tests PASSED

# Consulta a PR; acrescente --apply, com autorização, para integrar.
python3 .hybrid-guardian/guardian.py merge --target . --pr 12
```

Arquivos novos exigem `--include-untracked`, e nomes típicos de segredo (`.env`, `*.pem`, `*.key`) são recusados; isso **não** examina o conteúdo dos arquivos.

Desde a v0.14.0 o `finish`:

- **Mostra tudo o que falta de uma vez.** Se não houver onboarding na branch ou se `HANDOFF.md`/`CURRENT_STATE.md` não tiverem sido alterados, o resultado é `BLOCKED` com a lista completa em `issues` e o comando para resolver cada item em `next`, antes de gravar qualquer coisa.
- **`--update-docs`** anexa a nota, com data e agente, a uma seção "Work log" nos dois documentos. Se o gate reprovar depois, os documentos voltam ao que eram.
- **`--run-tests`** roda o comando de teste reconhecido do projeto (`npm test`, `pytest` ou `unittest`) e grava no checkpoint o comando, o código de saída e a duração, com `tests_source: executed_by_guardian`. Use `--test-command "..."` para um comando específico; ele é executado sem shell. Se os testes falharem, ou se criarem arquivos novos não ignorados, nada é gravado nem commitado. A saída dos testes não é armazenada. **Isso executa código do projeto**: só use onde rodar os testes já é permitido.
- **`--push`** envia a branch de trabalho para `origin` depois do commit. Nunca envia a branch principal. Se o envio falhar, o commit continua local e o resultado traz o erro e o comando para repetir.

Sem `--push`, o `finish` não envia nada.

**Registre a mudança, não a burocracia dela (v0.16.0).** `CURRENT_STATE.md` e `HANDOFF.md` são atualizados **na própria PR da tarefa**, descrevendo o que mudou e por quê. Não escreva número de PR nem "aguardando merge" neles, e não abra uma segunda PR só para registrar que a primeira foi integrada: o Git já guarda isso (`git log`, `history`). Uma PR por tarefa. Projetos que adotaram uma regra própria de registro continuam com ela até o responsável decidir mudar.

```bash
python3 .hybrid-guardian/guardian.py finish --target . --base-ref origin/main \
   --note "Corrigida a ordenação do menu" --update-docs --run-tests --push --apply
```

### Histórico e restauração

```bash
# Lista os checkpoints, do mais novo ao mais antigo, com o commit de cada um.
python3 .hybrid-guardian/guardian.py history --target . --format text

# Prévia; acrescente --apply para criar a branch restore/ID naquele commit.
python3 .hybrid-guardian/guardian.py restore --target . --checkpoint ID
```

Na lista, `PASSED*` indica testes executados pelo Guardian; sem asterisco, o resultado foi declarado pelo autor. O `restore` **não apaga nem reescreve nada**: cria uma branch nova no commit que salvou o checkpoint e muda para ela; a branch em que você estava continua intacta, e o resultado informa o comando para voltar. Ele exige a árvore de trabalho limpa e só funciona para checkpoints que chegaram a um commit. Restaura arquivos do repositório, **não** banco de dados, armazenamento ou configuração de produção.

O `status` passa a avisar quando arquivos com nome típico de segredo estão rastreados pelo Git.

### Gate de credenciais (v0.15.0)

O `verify`, que roda no CI e dentro do `finish`, passa a reprovar a mudança quando ela **adiciona**:

- um valor com formato de credencial em uma linha nova: chave privada, chave secreta do Stripe, token do GitHub, chave da AWS, token do Slack, chave secreta ou JWT `service_role` do Supabase, chave da Anthropic ou da OpenAI;
- um arquivo com nome de segredo (`.env`, `*.pem`, `*.key`). Modelos como `.env.example` passam.

Como funciona:

- Só as **linhas adicionadas** na mudança são examinadas. O que já estava no repositório não bloqueia trabalho posterior; para isso existe a auditoria (`ENV_FILE_TRACKED` e as regras de credencial).
- A mensagem traz arquivo, linha e regra. **O valor nunca é mostrado.**
- O `finish` avisa disso antes de gravar checkpoint ou fazer commit.
- A chave pública `anon` do Supabase não é bloqueada.
- A pasta `.hybrid-guardian/` e linhas com mais de 4.000 caracteres não são examinadas.
- Um falso positivo revisado é liberado com uma entrada justificada em [`.hybrid-ignore.json`](DETECCAO.md#3-marcar-um-falso-positivo) (use a regra `SECRET_FILE` para um arquivo). Entradas sem justificativa ou do tipo "tudo em todos os arquivos" não valem.
- Para desligar em um projeto, acrescente `"secret_gate": false` ao `.hybrid-guardian/policy.json`. Isso fica visível no diff do PR.

O gate usa só padrões de alta confiança e não substitui a auditoria nem um scanner de segredos dedicado. Se ele disparar com uma chave real, removê-la do código não basta: a chave precisa ser trocada no serviço de origem.

Projetos com Guardian 0.14.0 ou anterior ganham o gate ao rodar `guardian upgrade`. O `merge` exige o GitHub CLI (`gh`) autenticado, PR fora de rascunho e todos os checks verdes no commit exato. Ele é um atalho seguro, **não uma trava**: quem usar o botão do GitHub passa por fora, a menos que exista um Ruleset.

### Atualizar um projeto que já usa o Guardian

A partir de um clone atualizado do Hybrid Engine, numa branch de trabalho do projeto-alvo:

```bash
# Prévia; acrescente --apply para gravar.
python3 -m hybrid_engine guardian upgrade --target /meu/projeto
```

O `upgrade` troca somente os arquivos do Guardian. Contexto, decisões, checkpoints, onboarding, modo e `CODEOWNERS` ficam intactos. Se o projeto editou algum arquivo do Guardian, o resultado é `BLOCKED` com a lista; use `--replace-customized` só depois de revisar. Em seguida, faça o onboarding, revise o `git diff`, rode `finish` e abra a PR.

## C. Três níveis

| Nível | Instruções compartilhadas | Checkpoint | CI | Exigência externa |
| --- | --- | --- | --- | --- |
| `guided` | Sim | Recomendado | Verifica integridade básica | Nenhuma trava obrigatória é ativada automaticamente |
| `protected` | Sim | Obrigatório por PR | Bloqueia checkpoints ausentes/desatualizados e handoff/estado não alterados | Ruleset exigindo check e PR |
| `strict` | Sim | Obrigatório por PR | Mesmas travas; rejeita checkpoint com testes `FAILED` | `--owner` para CODEOWNERS, aprovação de dono, ruleset e proteção de admin |

A verificação automática exige que `HANDOFF.md` e `CURRENT_STATE.md` **sejam alterados na PR** quando há alterações fora da área do Guardian. Ela exige uma declaração de onboarding por PR protegida, mas não consegue provar identidade nem que o conteúdo das notas é verdadeiro ou que um agente leu tudo — isso exige revisão e testes independentes.

## D. O que é e não é obrigatório

**Enforceable:** o gate em CI pode reprovar a PR, e o GitHub Ruleset pode impedir a integração da `main` por usuários sem permissão de bypass. O checkpoint verifica integridade do conjunto de alterações relativamente à base. Um código de saída diferente de zero significa gate bloqueado ou execução inválida.

**Não garantido somente pelo instalador:** leitura de instruções por todos os LLMs/IDE; entendimento semântico; proteção contra um autor que altera o próprio checker; prevenção de edição local ou push em branches alternativas; prevenção de bypass administrativo; backup de bancos, anexos, credenciais, segredos e infraestrutura. Para maior confiabilidade, use `CODEOWNERS` obrigatório para o checker e workflow e considere um verificador hospedado externamente e fixado em SHA confiável, não modificável no mesmo PR.

## E. Validar no Hybrid Engine e controlar instalação externa

O Guardian **0.16.0** acompanha o Hybrid Engine v0.17.1 sem mudanças: projetos que já estão no Guardian 0.16.0 não precisam atualizar. No Windows nativo o Guardian ainda não foi adaptado (codificação e fim de linha dos arquivos); use o WSL para ele. Ele não é instalado automaticamente nos demais projetos. Para validar o framework na sua máquina, execute na raiz do Hybrid Engine:

```bash
python3 -m unittest discover -s tests -v
python3 -m hybrid_engine.guardian --help
```

Antes de aplicar no projeto-alvo, revise a prévia, confira permissões e ative Rulesets somente com autorização do administrador. A PR #22 (v0.12.0) teve CI completo aprovado com 305 testes no Python 3.11; a v0.14.0 foi validada localmente com 348 testes em Python 3.11, 3.12 e 3.13, incluindo a atualização de um projeto com Guardian 0.13.0; a v0.15.0, com 376 testes nas mesmas versões, incluindo a atualização a partir da 0.14.0; a v0.16.0, com 382 testes, incluindo a atualização a partir da 0.15.0. **Nenhuma instalação automática em outros projetos é realizada**. Para remover o Guardian de um projeto, primeiro desative com autorização o status check obrigatório no GitHub, depois remova os arquivos por PR de manutenção e preserve o histórico de checkpoints conforme a política da organização.
