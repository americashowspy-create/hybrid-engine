# Saneamento, rapidez, mapa da arquitetura e nota de saúde — v0.17.1

Este guia cobre o que o Hybrid Engine passou a medir além de segurança e banco: código e arquivos sem uso, sinais de lentidão, o desenho do projeto e uma nota para acompanhar a evolução.

[Voltar à página principal](../README.md) · [Detecção e exceções](DETECCAO.md) · [Projeto novo](PROJETO_NOVO.md) · [Auditoria multidimensional](PROJECT_AUDIT.md)

> Tudo aqui é **leitura estática**. Nada é executado, instalado, medido em navegador ou consultado no banco. Cada item é um indício para revisar, com confiança `suspected`.

## 1. Um comando para começar, três para detalhar

```bash
# Ponto de entrada: nota, prioridades e resumo do mapa. --full mostra a lista completa.
python3 -m hybrid_engine check --target /caminho/do/projeto
```

Na tela, os itens de prioridade baixa viram uma linha com a contagem por tipo. O arquivo gravado com `--summary` continua completo.

```bash
# Resumo completo em português, agora com a nota de saúde no topo.
python3 -m hybrid_engine project-audit --target /caminho/do/projeto --format markdown

# Só o mapa da arquitetura (Markdown com diagrama, ou --format json).
python3 -m hybrid_engine map --target /caminho/do/projeto

# Só a nota de saúde. Com --history, grava a nota e mostra a diferença para a auditoria anterior.
python3 -m hybrid_engine health --target /caminho/do/projeto --history ~/hybrid-historico/meu-projeto.json
```

`--output`, `--summary` e `--history` são recusados dentro da pasta auditada: a auditoria não escreve no projeto.

**Quando o resumo diz "incompleta"**, ele diz também o motivo, logo abaixo: qual arquivo ficou de fora e por quê (por exemplo, `src/dados.ts` com 293 KB, acima do limite de 256 KB por arquivo), ou qual limite foi atingido. Um arquivo entre 128 KB e 256 KB passa pelas regras de segurança, mas fica fora da análise de estrutura, e isso também aparece. Enquanto houver arquivo sem ler, a nota fica marcada como provisória.

**O resumo termina com um pedido pronto**, em um bloco de texto, para colar no chat do projeto e pedir a correção do primeiro item. É uma sugestão: quem autoriza a correção é você.

## 2. Saneamento

| Regra | Indício | Cuidado antes de agir |
| --- | --- | --- |
| `ORPHAN_SOURCE_FILES` | Arquivos de código que nenhum outro arquivo lido importa ou cita, agrupados por pasta | Rotas montadas em tempo de execução, scripts chamados por fora e plugins podem usar o arquivo |
| `UNUSED_DEPENDENCY` | Biblioteca em `dependencies` do `package.json` que nenhum arquivo importa nem cita em configuração ou scripts | Plugins carregados pelo nome em tempo de execução |
| `UNREFERENCED_ASSETS` | Imagens, fontes, áudio e vídeo publicados que nenhum arquivo cita, agrupados por pasta | Nomes montados no código (`/fotos/${slug}.jpg`) e nomes guardados no banco |
| `NEAR_DUPLICATE_SOURCE` | Arquivos que compartilham 85% ou mais das linhas significativas | A diferença pode ser intencional |

Como a leitura evita falso alarme:

- Apelidos de importação (`@/components/x`, `~/x`) não são resolvidos pelo empacotador. Qualquer arquivo cujo caminho termine com o trecho importado conta como referenciado.
- Pontos de entrada nunca são órfãos: `index`, `main`, `app`, arquivos de configuração, testes, `api/`, `supabase/functions/`, `scripts/`, arquivos na raiz e, em projetos com rotas por arquivo (Next.js, Astro, Nuxt, SvelteKit, Remix), as pastas `pages/`, `app/` e `routes/`.
- Órfãos só são reportados em projetos com pelo menos cinco arquivos de código e alguma importação resolvida.
- Uma pasta cujo nome aparece antes de um trecho variável (`fotos/${…}`) é tratada como referenciada por inteiro.
- Nomes convencionais (`favicon`, `robots.txt`, `manifest`, `apple-touch-icon`) são ignorados.
- Só `dependencies` é verificado. `devDependencies`, `@types/*` e frameworks usados pelo compilador (React, Next, Vue) ficam de fora.

**Leitura parcial:** se algum arquivo de código for grande demais ou ilegível, as quatro regras que dependem de ter visto tudo (`ORPHAN_SOURCE_FILES`, `UNUSED_DEPENDENCY`, `UNREFERENCED_ASSETS`, `FK_WITHOUT_INDEX`) não são emitidas, e o relatório registra isso em `coverage.quality.rules_withheld`.

## 3. Rapidez

| Regra | Indício | Prioridade |
| --- | --- | --- |
| `HEAVY_STATIC_ASSETS` | Imagem acima de 400 KB, fonte acima de 300 KB ou mídia acima de 5 MB em pasta publicada | Média se houver imagem acima de 1,5 MB ou o total da pasta passar de 8 MB; senão baixa |
| `QUERY_IN_LOOP` | Chamada ao banco dentro de `for`, `while` ou `.map(async …)` | Média |
| `ROUTES_NOT_LAZY` | Arquivo de rotas com seis ou mais telas importadas de uma vez, sem carregamento sob demanda | Baixa |
| `HEAVY_LIBRARY_IMPORT` | Biblioteca grande importada inteira (`lodash`, `moment`, pacotes de ícones) | Baixa |
| `SELECT_ALL_COLUMNS` | `.select('*')` ou `SELECT * FROM` no código | Baixa |
| `FK_WITHOUT_INDEX` | Coluna de chave estrangeira sem índice que comece por ela, nas migrações | Baixa |

Observações:

- `QUERY_IN_LOOP` ignora laços que claramente trabalham em blocos ou sobre uma lista fixa (`i += 500`, `.slice(`, `chunk`, `batch`, `for (x of ["a", "b"])`).
- `FK_WITHOUT_INDEX` lê todos os arquivos `.sql` fora de `docs/` e `tests/`, considera chave primária e `UNIQUE` como índice e desconta tabelas removidas. Descreve as **migrações**, não o banco em produção.
- Arquivos em `scripts/`, `tools/`, `docs/` e testes não entram nos indícios de rapidez.
- Nenhum tempo foi medido. Antes de otimizar, meça a página ou a consulta real.

## 4. Mapa da arquitetura

`hybrid map` mostra:

- tecnologias detectadas e o tipo de rota;
- módulos (pastas de primeiro nível, ou `src/<pasta>`), com arquivos, linhas, testes e quantos arquivos acessam dados;
- **quem depende de quem**, em lista e em diagrama Mermaid;
- os dez maiores arquivos e os pontos de entrada;
- quantos arquivos acessam o banco e quais deles são arquivos de interface.

Acesso direto ao banco a partir da interface é normal em algumas tecnologias, como Supabase com RLS. O mapa lista esses arquivos para que a fronteira seja revista, não como defeito.

O mapa também entra em `architecture_map` no JSON do `project-audit` e, na instalação do Guardian feita a partir de um checkout do Hybrid, um resumo dele já preenche o `ARCHITECTURE.md` (marcado `NOT_VERIFIED`).

## 5. Nota de saúde

Cada área recebe uma nota de 0 a 100 e um conceito de A a E:

| Área | De onde vem |
| --- | --- |
| Segurança | Achados da categoria segurança |
| Banco de dados | Achados do DB Guard (modelagem, migrações, transações). "Não se aplica" se não houver banco |
| Arquitetura | Achados estruturais (arquivo grande, ciclo, acoplamento) e de lockfile |
| Saneamento | Seção 2 deste guia |
| Rapidez | Seção 3 deste guia |
| Testes | Proporção de arquivos de teste em relação aos demais arquivos de código |

**Como é calculada.** Cada área começa em 100 e perde pontos por achado: crítico 30, alto 15, médio 6, baixo 2. A mesma regra para de descontar depois de cinco ocorrências médias ou baixas. Achados em arquivos de teste aparecem no relatório, mas não entram na nota. A nota geral é a média ponderada (segurança 30%, banco 15%, arquitetura 15%, rapidez 15%, testes 15%, saneamento 10%), e **um item crítico em aberto limita a nota geral a 59**. Conceitos: A a partir de 90, B de 75, C de 60, D de 40, E abaixo disso.

**Testes:** sem nenhum arquivo de teste, 30. Com testes, 55, 70, 85 ou 100 conforme a proporção passa de 5%, 10% e 20%. Isso **não** é cobertura de testes e não diz se os testes passam.

**Para que serve e para que não serve:**

- Serve para comparar o **mesmo projeto** ao longo do tempo, com as mesmas regras.
- Não é certificação, não compara projetos diferentes e não mede qualidade que as regras não enxergam.
- Indícios revisados e justificados em `.hybrid-ignore.json` saem da nota, e continuam listados no relatório.
- **Sem nota:** se não houver código na pasta, ou se a maior parte dele estiver em linguagem de [leitura parcial](DETECCAO.md#linguagens-e-leitura-parcial), nenhuma nota é dada e o resumo explica o motivo. No JSON, `overall` fica `null` e `unscored_reason` traz o motivo. Os achados continuam listados.
- Se a cobertura da auditoria ficar incompleta, a nota sai marcada como **provisória**.

**Histórico.** `--history CAMINHO` acrescenta a nota a um arquivo JSON fora do projeto (data, commit quando disponível, nota geral e por área) e mostra a diferença para o registro anterior. O arquivo guarda até 500 registros.

## 6. Limites

- Importações dinâmicas, apelidos e nomes montados em tempo de execução são aproximados. Confirme antes de apagar qualquer coisa.
- A leitura cobre até 6.000 arquivos de texto, 512 KB por arquivo e 64 MB no total.
- Dependências Python (`requirements.txt`) não são verificadas quanto ao uso.
- Peso real da página, tempo de carregamento, plano de consulta e uso de memória exigem medição no ambiente.
- A nota reflete as regras desta versão. Regras novas podem mudar a nota do mesmo código.

## 7. Resumo em cada PR

Para a nota aparecer em cada PR do projeto, sem ninguém rodar comando, copie [`examples/github/hybrid-check.yml`](../examples/github/hybrid-check.yml) para `.github/workflows/hybrid-check.yml` do projeto. Projetos criados com `hybrid new` já recebem o arquivo.

O que ele faz, a cada PR:

1. Calcula a nota da branch base e a nota da PR, com a mesma versão da ferramenta.
2. Publica **um comentário** na PR com a tabela da nota e a diferença por área. O comentário é atualizado a cada novo envio, não repetido.
3. Deixa o resumo completo (o mesmo do `hybrid check`) na página da execução, em "Summary".

O que ele não faz: não reprova a PR (se um passo falhar, o check continua verde e o comentário diz qual), não executa o código nem os testes do projeto, não usa segredos do repositório e não altera arquivos. A única permissão de escrita é a do token automático do GitHub em PRs, usada para comentar. Em PR vinda de um fork, o GitHub não dá essa permissão; nesse caso só o resumo da execução é gerado. O comentário traz só a tabela da nota, sem nomes de arquivos.

O arquivo busca, sem pip, a versão indicada em `HYBRID_REF`. Em repositório privado, cada execução conta como 1 minuto do GitHub Actions. Para acompanhar uma versão nova do Hybrid Engine, troque essa tag. Uma tag pode ser movida por quem administra o repositório; para fixar de forma rígida, troque a tag pelo SHA do commit.
