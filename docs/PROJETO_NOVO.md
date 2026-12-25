# Começar um projeto novo — v0.17.0

Para quem vai iniciar um projeto e quer que ele nasça organizado: segredos fora do Git, requisitos escritos, verificação automática e o Anjo da Guarda (Hybrid Guardian) desde o primeiro dia.

[Voltar à página principal](../README.md) · [Comece aqui](COMECE_AQUI.md) · [Guardian](HYBRID_GUARDIAN.md) · [Qualidade e nota de saúde](QUALIDADE.md)

## O que o comando faz e o que não faz

`hybrid new` prepara a **base** do projeto. Ele **não** cria o código da aplicação: isso continua sendo feito pelo gerador da tecnologia escolhida (Vite, Next.js, Django e assim por diante), que faz esse trabalho melhor.

| Arquivo criado | Para que serve |
| --- | --- |
| `.gitignore` | Mantém `.env`, chaves e pastas geradas fora do Git |
| `.env.example` | Modelo das variáveis, sem valores, com o aviso sobre prefixos públicos (`VITE_`, `NEXT_PUBLIC_`) |
| `README.md` | Esqueleto com o que é, como rodar e regras de trabalho |
| `docs/REQUISITOS.md` | Objetivo, perfis, funcionalidades com critério de aceite, dados, integrações e riscos |
| `docs/PLANO.md` | Etapas, da aprovação dos requisitos à publicação, com como conferir cada uma |
| `.editorconfig` | Formatação básica igual para todas as ferramentas |
| `.github/workflows/ci.yml` | Lint, testes e build em todo PR (só para `web` e `python`) |
| `.github/workflows/hybrid-check.yml` | Nota de saúde em cada PR, comparada com a branch base, em um comentário. Não reprova a PR ([detalhes](QUALIDADE.md#7-resumo-em-cada-pr)) |
| Guardian | Protocolo para agentes, arquitetura, decisões, estado, handoff e o gate de PR |

Regras do comando:

- **Sem `--apply`, só mostra a prévia.**
- **Nunca sobrescreve** um arquivo que já existe; ele aparece em `existing_files_kept`.
- Inicia o Git (`main`) se a pasta ainda não for um repositório. Não faz commit, push nem publicação.
- Pode ser rodado de novo sem efeito colateral.

## Passo a passo

**1. Instale o Hybrid Engine** (uma vez):

```bash
python3 -m pip install git+https://github.com/americashowspy-create/hybrid-engine.git
```

**2. Veja a prévia:**

```bash
hybrid new --target ~/Projetos/minha-loja --name "Minha Loja"
```

**3. Crie a base:**

```bash
hybrid new --target ~/Projetos/minha-loja --name "Minha Loja" --apply
```

Opções:

- `--stack web` (padrão), `python` ou `generic` (sem workflow de CI próprio).
- `--guardian protected` (padrão), `guided`, `strict` ou `none`.
- `--owner @usuario` para o `CODEOWNERS` do modo `strict`.
- `--lang en` para os documentos em inglês.

**4. Preencha `docs/REQUISITOS.md`** antes de escrever código. O que não estiver decidido fica como `A DEFINIR`.

**5. Crie a aplicação** dentro da pasta, com o gerador da sua tecnologia. Por exemplo:

```bash
cd ~/Projetos/minha-loja
npm create vite@latest . -- --template react-ts
```

A pasta já tem arquivos, então o gerador vai perguntar o que fazer. Escolha a opção de **manter os arquivos e continuar** (no Vite, "Ignore files and continue"). **Não** escolha a que remove os arquivos existentes: ela apagaria a base e o Guardian. Se o gerador trocar o `README.md` ou o `.gitignore`, confira com `git status` e recupere as regras de segredo do `.gitignore`.

**6. Primeiro commit e GitHub:** crie um repositório **privado**, faça o primeiro commit e envie. Depois ative a proteção da `main` conforme `.hybrid-guardian/GITHUB_SETUP.md`.

**7. Trabalhe em branches.** A cada tarefa:

```bash
python3 .hybrid-guardian/guardian.py onboard --target . --agent "nome/modelo" --acknowledge --apply
# ... faça a mudança ...
python3 .hybrid-guardian/guardian.py finish --target . --base-ref origin/main \
  --note "O que mudou" --update-docs --run-tests --push --apply
```

**8. Audite ao fim de cada etapa:**

```bash
hybrid project-audit --target . --format markdown
hybrid health --target . --history ~/hybrid-historico/minha-loja.json
```

## Usando com um agente de IA

Depois do passo 3, o projeto já tem `AGENTS.md` e `CLAUDE.md` com as regras. Em qualquer agente com acesso à pasta, peça:

```text
Leia AGENTS.md e os documentos em .hybrid-guardian/context/ antes de qualquer coisa.
Ajude-me a preencher docs/REQUISITOS.md fazendo uma pergunta de cada vez.
Não escreva código até eu aprovar os requisitos.
```

## Projeto que já existe

Não use `hybrid new` para reorganizar um projeto em andamento. O caminho é:

1. `hybrid project-audit --target . --format markdown` para ver a situação e a nota de saúde;
2. `hybrid map --target .` para o desenho atual;
3. `hybrid guardian init --target . --mode protected` (prévia) e depois `--apply`, em uma branch, para adotar o Guardian;
4. corrigir um item por vez, começando por "Corrigir primeiro".

Rodar `hybrid new` em uma pasta existente é seguro, porque nada é sobrescrito, mas só acrescenta os arquivos que faltarem.

## Limites

- Os modelos são um ponto de partida. Requisitos, arquitetura e decisões continuam sendo responsabilidade de quem conduz o projeto.
- O workflow de CI gerado só executa o que existir no `package.json` ou em `tests/`; sem testes escritos, ele não prova nada.
- A proteção da `main` depende de configuração no GitHub, que o comando não faz.
- Nenhuma conta, banco, domínio ou hospedagem é criado.
