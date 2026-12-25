# ⚡ Hybrid Engine

**Descubra o que corrigir primeiro no seu projeto, em português, sem alterar nenhum arquivo.**

O Hybrid Engine lê o código do projeto e mostra credenciais expostas, riscos no banco, código arriscado, arquivos sem uso e sinais de lentidão, em ordem de prioridade. Também traz um protocolo para que agentes de IA (Claude Code, Codex, ChatGPT, IDEs) façam auditorias e correções com evidências e com a sua autorização.

Versão `0.17.1` · Python 3.11+ · sem dependências · Licença [MIT](LICENSE) · [English](docs/README_EN.md)

## 🚀 Comece agora

**1. Instale** (macOS, Linux ou Windows, com Python 3.11 ou mais novo e Git):

```bash
python3 -m pip install git+https://github.com/americashowspy-create/hybrid-engine.git
```

**No Windows**, escreva `python` no lugar de `python3`. As auditorias funcionam direto no PowerShell. Só o Guardian ainda precisa do [WSL](https://learn.microsoft.com/pt-br/windows/wsl/install).

<details>
<summary>O pip recusou a instalação, ou você prefere não instalar?</summary>

Se aparecer `externally-managed-environment`, instale em um ambiente separado:

```bash
python3 -m venv ~/.hybrid-venv
~/.hybrid-venv/bin/pip install git+https://github.com/americashowspy-create/hybrid-engine.git
~/.hybrid-venv/bin/hybrid --version
```

Para usar sem instalar, baixe o repositório e troque `hybrid` por `python3 -m hybrid_engine`:

```bash
git clone https://github.com/americashowspy-create/hybrid-engine.git
cd hybrid-engine
python3 -m hybrid_engine check /caminho/do/projeto
```

</details>

**2. Rode, indicando a pasta do seu projeto:**

```bash
hybrid check /caminho/do/projeto
```

**3. Leia o resultado.** Trecho real, de um projeto de exemplo com falhas propositais:

```text
Itens por prioridade: 2 crítico, 2 alto, 3 médio, 3 baixo

Nota de saúde
Geral: 58 (D)

Corrigir primeiro

1. Arquivo .env salvo no Git — crítico
   Por que importa: Um arquivo de ambiente privado está registrado no Git,
   e ao menos uma variável dele não tem prefixo público. As senhas e chaves
   dele podem estar no histórico.
   O que fazer: Pare de rastrear o arquivo, adicione-o ao .gitignore e
   troque todas as chaves que ele continha.
```

Cada item é um **indício** para confirmar, não uma falha comprovada. Use `--full` para ver também os itens de prioridade baixa. O resumo termina com um pedido pronto para colar no chat do projeto e, se algum arquivo ficou de fora, diz qual e por quê.

## 🤖 Use com um agente de IA

Abra o seu projeto no agente e cole:

```text
Use o Hybrid Engine: https://github.com/americashowspy-create/hybrid-engine
PROJETO-ALVO: https://github.com/OWNER/REPOSITORY

Leia AGENTS.md e docs/PROJECT_AUDIT.md do Hybrid.
Confirme qual projeto, branch e commit você consegue acessar.
Se tiver terminal com Python 3.11+, execute project-audit e informe
os comandos, a cobertura e os limites. O que não rodar, marque NOT_RUN.
Separe achados comprovados de suspeitas e não invente resultados.

Quero só o diagnóstico e uma lista priorizada de melhorias.
Não altere código, banco, credenciais ou produção, e não faça
commits, PRs, merges ou deploys.
```

Troque `OWNER/REPOSITORY` pelo **seu** projeto. O endereço não dá acesso ao agente: ele precisa ter permissão de leitura. Depois do diagnóstico, escolha o que autorizar.

[Mais pedidos prontos](docs/EXEMPLOS_DE_COMANDOS.md) · [Guia para iniciantes](docs/COMECE_AQUI.md) · [Se o agente recusar ou falhar](docs/AGENT_COMPATIBILITY.md)

## 🧰 Comandos do dia a dia

| Quero… | Comando |
| --- | --- |
| Saber como está o projeto | `hybrid check PASTA` |
| Entender como ele é organizado | `hybrid map PASTA` |
| Comparar a nota ao longo do tempo | `hybrid health PASTA --history ~/hybrid-historico/projeto.json` |
| Ver a nota em cada PR, sem rodar nada | Copie [`examples/github/hybrid-check.yml`](examples/github/hybrid-check.yml) para `.github/workflows/` do projeto ([como funciona](docs/QUALIDADE.md#7-resumo-em-cada-pr)) |
| Ler o relatório de outra ferramenta (Semgrep) | `hybrid evidence-import --report /tmp/semgrep.sarif --format markdown` |
| Gerar um relatório completo para um agente | `hybrid project-audit PASTA --output /tmp/auditoria.json --summary /tmp/auditoria.md` |
| Preparar um projeto novo (prévia; `--apply` cria) | `hybrid new --target PASTA --name "Meu Projeto"` |
| Manter regras e registros entre agentes | `hybrid guardian init --target PASTA --mode protected` |

`hybrid --help` lista todos os comandos, inclusive os de CI e de GitHub.

## ✅ O que ele faz e o que não faz

| Faz | Não faz |
| --- | --- |
| Lê os arquivos sem alterar o projeto nas auditorias | Corrigir o código sozinho |
| Procura credenciais, `.env` no Git, tabelas sem RLS e SQL inseguro | Pentest, acesso ao banco real ou teste em produção |
| Aponta arquivos e bibliotecas sem referência e sinais de lentidão | Medir tempo de carregamento ou provar que algo está sem uso |
| Dá uma nota para comparar o mesmo projeto ao longo do tempo | Certificar segurança ou qualidade |
| Avisa quando a leitura foi parcial | Verificar bibliotecas vulneráveis ou o histórico do Git |

As regras completas cobrem Python, JavaScript, TypeScript, Vue, Svelte, Astro e SQL. PHP, Ruby, Java, C#, Go, Rust e outras têm [leitura parcial](docs/DETECCAO.md#linguagens-e-leitura-parcial), basicamente em busca de credenciais.

A ferramenta não usa API de IA e não tem custo próprio. As auditorias locais não acessam a internet.

## 🛡️ Hybrid Guardian (opcional)

Para projetos em que várias pessoas ou agentes trabalham, o Guardian instala regras compartilhadas, registros de cada mudança (*checkpoints*) e uma verificação de PR que barra credenciais novas. Tem três níveis: `guided` (só orienta), `protected` (exige registro) e `strict` (exige também um responsável).

Sem `--apply`, o comando só mostra a prévia. A proteção da `main` precisa ser ativada por um administrador no GitHub, e os checkpoints não são backup do banco. [Guia completo](docs/HYBRID_GUARDIAN.md).

## 🧭 Pedidos para agentes

| Pedido | Finalidade | Permissão padrão |
| --- | --- | --- |
| `HYBRID AUDIT` | Revisar o sistema e propor prioridades | Somente leitura |
| `HYBRID DEBUG` | Investigar um erro específico | Corrigir só após autorização |
| `HYBRID AUDIT-FIX` | Corrigir um achado reproduzível | Branch e PR em rascunho, se autorizado |
| `HYBRID BUILD` | Implementar um recurso | Mudança revisável, se autorizada |
| `HYBRID REVIEW` | Revisar uma PR | Somente leitura |
| `HYBRID STATUS` | Retomar uma tarefa | Somente leitura |
| `HYBRID AUTO` | Escolher o fluxo adequado | Não concede permissões |

São convenções para escrever no chat, não comandos nativos das plataformas. As regras que o agente deve seguir estão em [AGENTS.md](AGENTS.md).

## 📚 Documentação

- **Começar:** [Guia para iniciantes](docs/COMECE_AQUI.md) · [Projeto novo](docs/PROJETO_NOVO.md) · [Pedidos prontos](docs/EXEMPLOS_DE_COMANDOS.md)
- **Entender o resultado:** [O que é detectado e como marcar um falso positivo](docs/DETECCAO.md) · [Nota de saúde, saneamento e rapidez](docs/QUALIDADE.md) · [Auditoria completa e cobertura](docs/PROJECT_AUDIT.md)
- **Avançado:** [Guardian](docs/HYBRID_GUARDIAN.md) · [GitHub](docs/GITHUB_ADAPTER.md) · [Documentação técnica](docs/ASSESSMENT.md) · [Arquitetura](docs/ARCHITECTURE.md)
- **Projeto:** [Mudanças e testes de cada versão](CHANGELOG.md) · [Como contribuir](CONTRIBUTING.md) · [Segurança](docs/SECURITY.md)

Não publique tokens, dados privados ou relatórios de projetos privados. Este é um projeto independente, sob licença [MIT](LICENSE), sem vínculo oficial com fornecedores de IA.
