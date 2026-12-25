# Detecção, exceções e relatório legível — v0.17.1

Este guia descreve o que a auditoria estática procura, como marcar um falso positivo com justificativa e como obter o resumo em português.

[Voltar à página principal](../README.md) · [Saneamento, rapidez e nota de saúde](QUALIDADE.md) · [Auditoria multidimensional](PROJECT_AUDIT.md) · [Documentação técnica](ASSESSMENT.md) · [DB Guard](DB_GUARD.md)

> Todo achado é um **indício** de leitura estática, com confiança `suspected`. Nada é executado, nenhum banco é consultado e nenhum valor encontrado é copiado para o relatório.

## 1. Resumo legível

```bash
# Imprime o resumo em português, agrupado por prioridade.
python3 -m hybrid_engine project-audit --target /caminho/do/projeto --format markdown

# Grava o JSON completo e, junto, o resumo. Ambos fora da pasta auditada.
python3 -m hybrid_engine project-audit --target /caminho/do/projeto \
  --output /tmp/auditoria.json --summary /tmp/auditoria.md

# Em inglês.
python3 -m hybrid_engine project-audit --target /caminho/do/projeto --format markdown --lang en
```

O resumo traz, nesta ordem: situação e cobertura, **Corrigir primeiro** (crítico e alto), **Corrigir depois** (médio), **Manutenção e qualidade** (baixo), exceções declaradas pelo projeto e o que a auditoria não verificou. Achados da mesma regra aparecem agrupados, com até cinco locais.

`--summary` e `--output` são recusados dentro da pasta auditada, como já ocorria com o JSON.

## 2. O que é procurado

### Credenciais no código

| Regra | Indício |
| --- | --- |
| `PRIVATE_KEY` | Bloco de chave privada (RSA, EC, OpenSSH, DSA, PGP) |
| `SUPABASE_SECRET` | Chave secreta do Supabase (`sb_secret_…`) |
| `SUPABASE_SERVICE_ROLE_JWT` | JWT cujo conteúdo declara o papel `service_role`. A chave pública `anon` **não** é reportada |
| `GITHUB_TOKEN` | Tokens clássicos e `github_pat_…` |
| `STRIPE_SECRET_KEY`, `STRIPE_WEBHOOK_SECRET` | Chaves `sk_live_…`, `rk_live_…` e `whsec_…` |
| `ANTHROPIC_API_KEY`, `OPENAI_API_KEY` | Chaves de API desses provedores |
| `SLACK_TOKEN`, `RESEND_API_KEY`, `SENDGRID_API_KEY` | Tokens desses serviços |
| `GOOGLE_API_KEY`, `AWS_ACCESS_KEY` | Chaves `AIza…` e `AKIA…` |
| `DATABASE_URL_WITH_PASSWORD` | Endereço de conexão com senha embutida. Endereços locais e de exemplo são ignorados |
| `HARDCODED_CREDENTIAL` | Valor com aparência de senha atribuído a `password`, `senha`, `secret`, `api_key`, `token` e similares. Textos de interface, variáveis de ambiente e valores de exemplo são ignorados |

### Arquivos `.env`

| Regra | Indício |
| --- | --- |
| `ENV_FILE_TRACKED` | Um `.env` privado está no índice do Git e ao menos uma variável dele não tem prefixo público (ou o arquivo não pôde ser interpretado). As chaves dele podem estar no histórico. **Crítico** |
| `ENV_FILE_TRACKED_PUBLIC` | Um `.env` está no índice do Git, mas todas as variáveis têm prefixo público (`VITE_`, `NEXT_PUBLIC_`, `PUBLIC_`, `REACT_APP_`, `EXPO_PUBLIC_`, `NUXT_PUBLIC_`, `GATSBY_`, `VUE_APP_`). **Médio** |
| `ENV_FILE_NOT_IGNORED` | Um `.env` privado existe e nenhuma regra do `.gitignore` o cobre |

**Os valores nunca são lidos.** Um `.env` fora do Git **não é aberto**. De um `.env` que já está no Git, e portanto já faz parte do repositório, só os **nomes** das variáveis são lidos, para graduar o alerta (desde a v0.17.0): o que vem depois do `=` é descartado na hora e não é guardado, comparado nem contado, e os nomes também não aparecem no relatório. Um nome com prefixo público que pareça credencial privilegiada (`SERVICE_ROLE`, `SECRET`, `PRIVATE`, `PASSWORD`, `DATABASE_URL`) mantém o alerta crítico.

Variável com prefixo público vai para o navegador de quem visita o site de qualquer forma; por isso o alerta cai para médio. Só o arquivo atual é olhado: versões antigas dele, no histórico do Git, não são conferidas. Antes de parar de rastrear o arquivo, confirme se a publicação depende dele: projetos criados no Lovable, por exemplo, publicam a partir do `.env` do repositório.

A verificação lê o índice do Git (versões 2 e 3) e as regras do `.gitignore`, sem executar o `git`. O relatório aponta a **pasta** onde o arquivo está, não o nome dele. Modelos como `.env.example`, `.env.sample` e `.env.template` não contam.

### Banco de dados

| Regra | Indício |
| --- | --- |
| `TABLE_WITHOUT_RLS` | Tabela do schema `public` criada em SQL do Supabase sem `ENABLE ROW LEVEL SECURITY` em nenhum arquivo |
| `RLS_DISABLED`, `PERMISSIVE_SQL_POLICY`, `PUBLIC_PRIVILEGED_CONFIG`, `FIREBASE_OPEN_RULE` | Já existentes; ver [DB Guard](DB_GUARD.md) |
| `MONEY_FLOAT`, `TIMESTAMP_NO_TZ`, `DESTRUCTIVE_MIGRATION`, `HIGH_OFFSET` | Já existentes |

`TABLE_WITHOUT_RLS` lê todos os arquivos `.sql` dentro de uma pasta `supabase/`, independentemente do limite de 250 arquivos por lote, e desconta tabelas que foram removidas depois. Se algum desses arquivos não puder ser lido, a verificação fica `INCOMPLETE` e não acusa nada, para não gerar falso alarme. Desde a v0.15.0, RLS ativado por laço em PL/pgSQL (`EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY', t)`) é reconhecido: as tabelas citadas como texto no mesmo arquivo contam como protegidas, e um laço sobre o catálogo (`pg_tables`) cobre todas. O resultado descreve as **migrações**, não o banco em produção.

### Código arriscado

| Regra | Indício |
| --- | --- |
| `SQL_STRING_BUILDING` | Consulta SQL montada com concatenação, f-string, `%`, `.format()` ou `${…}` |
| `DOM_HTML_INJECTION`, `REACT_HTML_INJECTION` | `innerHTML`, `outerHTML`, `document.write` e `dangerouslySetInnerHTML` |
| `JS_EVAL`, `PY_DYNAMIC_EXEC` | `eval` e `exec` |
| `PY_SHELL_TRUE` | `shell=True` e `os.system` |
| `PY_UNSAFE_DESERIALIZE` | `pickle.load(s)`, `marshal.load(s)` e `yaml.load` sem `Loader` |
| `TLS_VERIFY_DISABLED` | `verify=False`, `rejectUnauthorized: false`, `NODE_TLS_REJECT_UNAUTHORIZED=0` |
| `CORS_WILDCARD` | Origem `*` em configuração de CORS |

Cada regra tem orientação própria no Advisor (`advise` e `project-audit`).

### Linguagens e leitura parcial

| Leitura | Arquivos |
| --- | --- |
| Regras completas | Python, JavaScript, TypeScript, Vue, Svelte, Astro e SQL |
| **Parcial**: credenciais e poucos padrões gerais (TLS desligado, CORS aberto) | PHP, Ruby, Java, Kotlin, C#, Dart, Swift, Go, Rust, C/C++, Scala e Elixir |

Em Vue, Svelte e Astro, as verificações de tamanho, ciclos e acoplamento ainda não se aplicam. O resumo informa quantos arquivos tiveram leitura parcial, e `coverage.languages` traz a contagem no JSON. Outras linguagens não são lidas nem contadas.

## 3. Marcar um falso positivo

Crie `.hybrid-ignore.json` na raiz do projeto auditado:

```json
{
  "schema_version": 1,
  "ignore": [
    {
      "rule": "SUPABASE_SECRET",
      "path": "tests/**",
      "reason": "Chaves sintéticas usadas só nos testes do scanner."
    },
    {
      "rule": "CORS_WILDCARD",
      "path": "src/public-api.ts",
      "line": 12,
      "reason": "Endpoint público de leitura, sem credenciais."
    }
  ]
}
```

- `rule`: nome exato da regra, ou `*` para todas as regras **de um caminho específico**.
- `path`: caminho relativo. Aceita `pasta/**` e curingas de nome (`*.test.ts`).
- `line`: opcional; restringe a uma linha.
- `reason`: obrigatório, de 10 a 300 caracteres.

Regras de segurança do próprio mecanismo:

- O mesmo arquivo vale para o gate de credenciais do Guardian (v0.15.0), que bloqueia um PR quando a mudança adiciona uma credencial.
- O achado ignorado **não some**. Ele vai para a lista `suppressed` do JSON e para a seção **Ignorados com justificativa** do resumo, com contagem.
- Uma entrada sem justificativa, com caminho inválido ou do tipo "todas as regras em todos os arquivos" é **recusada** e contada em `suppressions.invalid_entries`.
- Um arquivo malformado é reportado como `INVALID` e nenhuma exceção é aplicada.
- A ferramenta não confere se a justificativa é verdadeira. Em revisão de PR, trate mudanças nesse arquivo como mudanças de segurança.

## 4. O que continua fora do alcance

- **Bibliotecas vulneráveis ou desatualizadas** não são verificadas. Use a ferramenta do seu ecossistema (`npm audit`, `pip-audit`, `osv-scanner`) e, se ela gerar SARIF 2.1.0, importe com `hybrid evidence-import`. O Hybrid aceita um subconjunto restrito de SARIF. A importação foi conferida com relatórios reais do Semgrep 1.190.0 ([como importar](ASSESSMENT.md#importar-um-relatório-do-semgrep)); a compatibilidade com as ferramentas citadas aqui e com qualquer outra **não foi verificada**.
- **Chaves dentro de `.env`** não são lidas. O alerta é sobre o arquivo estar exposto ao Git.
- **Histórico do Git** não é analisado: uma chave removida do código pode continuar em commits antigos.
- **Estado real do banco**, permissões efetivas, backups e desempenho exigem verificação autorizada no ambiente.
- Padrões novos de chave, código ofuscado e fluxos de dados entre arquivos podem passar despercebidos. Ausência de achados não é atestado de segurança.
