"""Human-readable project-audit summary, in Portuguese or English.

Groups findings by rule and priority so a non-specialist can see what to fix
first. Carries no source excerpts or values, and repeats what was not verified.
"""
from __future__ import annotations

from .advisor import RULE_GUIDANCE, SECRET_RULES
from .assessment import DEFAULT_GUIDANCE, GUIDANCE, SEVERITY_ORDER, markdown_text

MAX_LOCATIONS = 5
MAX_PASTE_LOCATIONS = 3
SECRET_PT = ("Uma chave de acesso parece estar escrita no código. Quem lê o repositório pode usá-la.",
             "Confirme em particular se a chave é real. Se for, troque-a no serviço de origem (apagar do código "
             "não a invalida) e passe a lê-la de uma variável de ambiente no servidor.")
SECRET_EN = ("A credential appears to be written in source; anyone who can read the repository could use it.",
             "Confirm privately whether it is real. If so, rotate it at the provider (deleting it from source "
             "does not revoke it) and load it from server-side configuration.")
SECRET_NAMES = {
    "PRIVATE_KEY": "Chave privada", "SUPABASE_SECRET": "Chave secreta do Supabase",
    "SUPABASE_SERVICE_ROLE_JWT": "Chave service_role do Supabase", "GITHUB_TOKEN": "Token do GitHub",
    "STRIPE_SECRET_KEY": "Chave secreta do Stripe", "STRIPE_WEBHOOK_SECRET": "Segredo de webhook do Stripe",
    "ANTHROPIC_API_KEY": "Chave da API da Anthropic", "OPENAI_API_KEY": "Chave da API da OpenAI",
    "SLACK_TOKEN": "Token do Slack", "RESEND_API_KEY": "Chave da API do Resend",
    "SENDGRID_API_KEY": "Chave da API do SendGrid", "GOOGLE_API_KEY": "Chave de API do Google",
    "AWS_ACCESS_KEY": "Chave de acesso da AWS",
}
RULES_PT = {
    "ENV_FILE_TRACKED": (
        "Arquivo .env salvo no Git",
        "Um arquivo de ambiente privado está registrado no Git, e ao menos uma variável dele não tem prefixo "
        "público. As senhas e chaves dele podem estar no histórico.",
        "Pare de rastrear o arquivo, adicione-o ao .gitignore e troque todas as chaves que ele continha."),
    "ENV_FILE_TRACKED_PUBLIC": (
        "Arquivo .env no Git só com variáveis públicas",
        "O arquivo está no Git, mas todas as variáveis têm prefixo público (como VITE_ ou NEXT_PUBLIC_), que já vai "
        "para o navegador de quem visita o site. O risco é um valor secreto entrar ali depois, ou já ter passado por "
        "ali: só o arquivo atual é olhado, não o histórico do Git.",
        "Confirme que nenhum valor é secreto. Só pare de rastrear o arquivo depois de configurar as mesmas variáveis "
        "no serviço de publicação: projetos criados no Lovable, por exemplo, dependem dele para publicar."),
    "ENV_FILE_NOT_IGNORED": (
        "Arquivo .env sem proteção no .gitignore",
        "Um arquivo de ambiente privado não está coberto pelo .gitignore e pode ser enviado ao Git por engano.",
        "Adicione uma regra para arquivos .env no .gitignore e mantenha um .env.example sem valores."),
    "TABLE_WITHOUT_RLS": (
        "Tabela do Supabase sem RLS",
        "A tabela é criada sem segurança por linha (RLS). No Supabase, isso pode deixá-la legível ou editável por qualquer visitante.",
        "Confira o estado real no banco e proponha uma migração que ative o RLS com políticas por perfil."),
    "RLS_DISABLED": (
        "RLS desativado em SQL",
        "Um comando SQL desliga a segurança por linha de uma tabela.",
        "Revise quem precisa de acesso e reative o RLS com políticas explícitas."),
    "PERMISSIVE_SQL_POLICY": (
        "Política de acesso que libera tudo",
        "Uma política SQL parece permitir todas as linhas para a operação.",
        "Revise os perfis e restrinja a política ao dono do registro ou ao papel correto."),
    "PUBLIC_PRIVILEGED_CONFIG": (
        "Credencial privilegiada em variável pública",
        "Uma variável com prefixo público (enviada ao navegador) tem nome de credencial privilegiada.",
        "Mantenha credenciais privilegiadas só no servidor e troque a chave se ela chegou ao navegador."),
    "FIREBASE_OPEN_RULE": (
        "Regra do Firebase aberta",
        "Uma regra parece permitir acesso sem restrição.",
        "Restrinja a regra a usuários autenticados e ao dono do dado; valide no emulador."),
    "SQL_STRING_BUILDING": (
        "SQL montado com texto",
        "A consulta é montada juntando texto. Se algum trecho vier do usuário, ele pode alterar a consulta (injeção de SQL).",
        "Use parâmetros da biblioteca do banco em vez de concatenar valores na consulta."),
    "DATABASE_URL_WITH_PASSWORD": (
        "Senha de banco no código",
        "Um endereço de conexão com senha embutida aparece no código.",
        "Mova o endereço para configuração no servidor e troque a senha se ela for real."),
    "HARDCODED_CREDENTIAL": (
        "Senha ou segredo fixo no código",
        "Um valor com aparência de senha está atribuído diretamente no código.",
        "Confirme se é real; se for, mova para configuração no servidor e troque o valor."),
    "DESTRUCTIVE_MIGRATION": (
        "Migração que apaga dados",
        "Uma migração contém comando que pode apagar tabela, coluna ou dados.",
        "Exija backup e um plano de reversão testado antes de aplicar."),
    "JS_EVAL": ("Uso de eval em JavaScript", "O código executa texto como programa.",
                "Verifique de onde vem o texto e troque por um analisador limitado."),
    "PY_DYNAMIC_EXEC": ("Uso de eval/exec em Python", "O código executa texto como programa.",
                        "Verifique de onde vem o texto e troque por um analisador limitado."),
    "REACT_HTML_INJECTION": (
        "HTML inserido direto no React", "O componente insere HTML sem escapar.",
        "Verifique a origem do HTML e use um sanitizador mantido quando houver conteúdo de usuário."),
    "DOM_HTML_INJECTION": (
        "HTML inserido direto na página", "O código escreve HTML na página sem escapar.",
        "Use atribuição de texto ou um sanitizador quando o valor puder vir de usuário."),
    "PY_SHELL_TRUE": ("Comando executado via shell", "Um comando do sistema é executado por um shell.",
                      "Garanta que nenhum dado externo chegue ao comando; prefira lista de argumentos."),
    "PY_UNSAFE_DESERIALIZE": (
        "Leitura insegura de dados serializados", "A função usada pode executar código ao ler dados.",
        "Use um formato só de dados ou o carregador seguro."),
    "TLS_VERIFY_DISABLED": (
        "Verificação de certificado desligada", "A conexão não confere o certificado do servidor.",
        "Reative a verificação; exceções só em desenvolvimento local e isoladas."),
    "CORS_WILDCARD": ("CORS liberado para qualquer site", "Qualquer origem pode chamar o recurso.",
                      "Confirme que o recurso é público; caso contrário, liste as origens permitidas."),
    "MONEY_FLOAT": ("Dinheiro em número de ponto flutuante", "Valores monetários em float acumulam erros de arredondamento.",
                    "Avalie NUMERIC ou inteiros em centavos, com testes de arredondamento."),
    "TIMESTAMP_NO_TZ": ("Data e hora sem fuso", "A coluna de data não guarda o fuso horário.",
                        "Confirme a intenção e avalie TIMESTAMP WITH TIME ZONE."),
    "HIGH_OFFSET": ("Paginação com OFFSET alto", "OFFSET grande fica lento em tabelas grandes.",
                    "Avalie paginação por cursor se o volume justificar."),
    "MISSING_JS_LOCKFILE": ("Projeto sem lockfile", "Sem lockfile, cada instalação pode trazer versões diferentes.",
                            "Gere e versione o lockfile do gerenciador de pacotes usado."),
    "CONFLICTING_JS_LOCKFILES": ("Lockfiles de gerenciadores diferentes", "Há lockfiles de mais de um gerenciador de pacotes.",
                                 "Defina um gerenciador e remova o lockfile que não é usado."),
    "PACKAGE_MANAGER_LOCK_MISMATCH": ("Gerenciador declarado difere do lockfile", "O package.json declara um gerenciador e o lockfile é de outro.",
                                      "Alinhe a declaração e o lockfile."),
    "NO_TESTS_DETECTED": ("Nenhum teste encontrado", "Não foram vistos arquivos de teste convencionais.",
                          "Adicione ao menos um teste para o comportamento mais crítico."),
    "LARGE_SOURCE_FILE": ("Arquivo muito grande", "Arquivos longos tendem a misturar responsabilidades.",
                          "Avalie dividir em módulos coesos, sem mudar o comportamento."),
    "EXACT_DUPLICATE_SOURCE": ("Arquivos idênticos", "Dois arquivos de código têm o mesmo conteúdo.",
                               "Confirme a intenção antes de unificar."),
    "LOCAL_IMPORT_CYCLE": ("Importação circular", "Módulos importam uns aos outros em ciclo.",
                           "Avalie extrair uma interface pequena para quebrar o ciclo."),
    "HIGH_LOCAL_FAN_OUT": ("Módulo com muitas dependências", "O módulo depende de dez ou mais módulos locais.",
                           "Verifique se é um ponto de composição intencional."),
    "ORPHAN_SOURCE_FILES": (
        "Arquivos de código sem uso aparente",
        "Nenhum outro arquivo lido importa ou cita estes arquivos. Código morto confunde quem mantém e esconde erros.",
        "Procure usos dinâmicos (rotas, configuração, scripts). Se não houver, remova em uma mudança pequena e separada."),
    "UNUSED_DEPENDENCY": (
        "Biblioteca instalada e não usada",
        "A biblioteca está declarada, mas nenhum arquivo lido a importa. Ela aumenta a instalação e a superfície de atualização.",
        "Confirme que nenhum plugin ou script a carrega pelo nome e remova pelo gerenciador de pacotes."),
    "UNREFERENCED_ASSETS": (
        "Imagens e arquivos estáticos sem referência",
        "Arquivos publicados que nenhum arquivo lido cita. Ocupam espaço e transferência.",
        "Confira nomes montados em tempo de execução e conteúdo vindo do banco. Remova só o que for confirmado sem uso."),
    "NEAR_DUPLICATE_SOURCE": (
        "Arquivos quase iguais",
        "Os arquivos compartilham a maior parte das linhas. Uma correção futura pode chegar a só uma das cópias.",
        "Compare as cópias; se a diferença não for intencional, extraia a parte comum uma vez."),
    "HEAVY_STATIC_ASSETS": (
        "Arquivos pesados publicados no site",
        "Imagens, vídeos ou fontes grandes deixam a página lenta, principalmente no celular.",
        "Meça o que a página baixa. Reduza e converta imagens (WebP/AVIF), comprima mídia e carregue sob demanda."),
    "ROUTES_NOT_LAZY": (
        "Todas as telas carregadas de uma vez",
        "O arquivo de rotas importa todas as telas no início; o primeiro acesso baixa o site inteiro.",
        "Carregue sob demanda as telas menos visitadas, mantendo a inicial direta."),
    "HEAVY_LIBRARY_IMPORT": (
        "Biblioteca grande importada inteira",
        "A importação traz a biblioteca toda, mesmo usando poucas funções.",
        "Importe só o que é usado ou troque por uma alternativa mais leve."),
    "QUERY_IN_LOOP": (
        "Consulta ao banco dentro de um laço",
        "Cada volta do laço pode fazer uma consulta. Com muitos itens, a tela ou a rotina fica lenta.",
        "Confirme quantas voltas ocorrem na prática. Se crescer com os dados, busque tudo em uma consulta só."),
    "SELECT_ALL_COLUMNS": (
        "Consulta que traz todas as colunas",
        "Trazer todas as colunas aumenta a transferência e pode expor campos sem querer.",
        "Liste só as colunas usadas, principalmente em tabelas com campos grandes ou sensíveis."),
    "FK_WITHOUT_INDEX": (
        "Chave estrangeira sem índice",
        "A coluna que liga duas tabelas não tem índice nas migrações. Junções e exclusões em cascata podem ficar lentas.",
        "Confira o banco real e o plano das consultas; se a coluna for usada em junções, proponha um índice em migração revisada."),
    "CONCENTRATED_CONTROL_FLOW": ("Lógica concentrada em um arquivo", "O arquivo tem muitas ramificações de decisão.",
                                  "Avalie extrair um comportamento testável de cada vez."),
}
TEXT = {
    "pt": {
        "title": "# Auditoria do projeto — resumo",
        "state": "## Situação",
        "result": {"REVIEW_REQUIRED": "há itens para revisar", "NO_FINDINGS": "nenhum item encontrado pelas regras atuais",
                   "INCOMPLETE": "análise incompleta — veja o motivo abaixo",
                   "NO_CODE": "nenhum código encontrado para analisar",
                   "LIMITED": "nenhum item encontrado, mas a maior parte do código foi lida só parcialmente"},
        "limited": "Leitura parcial: **{names}** — só credenciais e poucos padrões gerais são procurados nessas linguagens",
        "unscored": {
            "NO_CODE_FOUND": "**Sem nota:** nenhum código foi encontrado nesta pasta. Confira se o caminho é o do projeto.",
            "MOSTLY_UNSUPPORTED_LANGUAGES": "**Sem nota:** a maior parte do código está em linguagens que esta ferramenta lê "
                                            "só parcialmente. Uma nota daria uma impressão falsa de segurança."},
        "none_first_limited": "Nenhum item crítico ou alto encontrado **na parte que foi lida**. Isso não é um atestado de segurança.",
        "next_no_code": "Repita o comando com a pasta onde está o código: `hybrid check PASTA`.",
        "next_limited": "Peça a um agente ou a uma pessoa a revisão do código nas linguagens de leitura parcial, "
                        "ou use a ferramenta de análise própria dessas linguagens.",
        "result_label": "Resultado", "files": "Arquivos analisados", "of": "de",
        "coverage": "Cobertura", "complete": "completa dentro dos limites", "incomplete": "incompleta",
        "left_out": ("Ficou de fora: **1** arquivo", "Ficaram de fora: **{n}** arquivos"),
        "left_reason": {"OVERSIZED": "{kb} KB; o limite por arquivo é {limit} KB",
                        "UNREADABLE": "não pôde ser aberto, ou é um link"},
        "why_incomplete": "Por que incompleta",
        "reasons": {
            "left_out": "há arquivo que não foi lido (acima)",
            "names": "{n} arquivo(s) ou pasta(s) ficaram de fora porque o nome tem quebra de linha, `\\` ou `:`, "
                     "que um relatório não pode conter",
            "structure": "{n} arquivo(s) passaram pelas regras de segurança, mas são grandes demais para a análise "
                         "de estrutura (acima de {limit} KB): {names}",
            "packages": "{n} arquivo(s) de pacote não puderam ser lidos por inteiro",
            "listing": "a listagem das pastas parou em um limite ou falhou em parte; pode haver arquivo que nem foi visto",
            "beyond": "{n} arquivo(s) passaram do limite de arquivos de uma auditoria",
            "other": "a leitura de parte dos arquivos falhou ou parou em um limite; o detalhe está em `coverage`, "
                     "no relatório JSON (`hybrid project-audit PASTA --output ARQUIVO`)"},
        "next_incomplete": "Para completar a análise, trate primeiro o que ficou de fora: divida o arquivo grande, ou "
                           "revise-o à parte. Enquanto houver arquivo sem ler, a nota fica provisória.",
        "paste_intro": "Para pedir a correção do primeiro item, cole isto no chat do projeto:",
        "paste": ["HYBRID AUDIT-FIX",
                  "Item apontado pelo Hybrid Engine (é um indício, ainda não confirmado): {label}",
                  "Onde: {where}", "",
                  "1. Confirme no código se o problema é real e me diga o que encontrou, sem alterar nada.",
                  "2. Se for real, proponha a menor correção possível e espere a minha autorização.",
                  "3. Com a autorização: branch nova, teste e PR em rascunho. Sem merge e sem publicar."],
        "paste_secret": "Não copie o valor da chave para o chat, para um commit ou para um log.",
        "tests": "Testes do projeto: **não executados**", "changes": "Alterações feitas no projeto: **nenhuma**",
        "counts": "Itens por prioridade",
        "first": "## Corrigir primeiro", "later": "## Corrigir depois", "upkeep": "## Manutenção e qualidade",
        "none_first": "Nenhum item crítico ou alto encontrado. Isso não é um atestado de segurança.",
        "severity": {"critical": "crítico", "high": "alto", "medium": "médio", "low": "baixo"},
        "why": "Por que importa", "do": "O que fazer", "where": "Onde", "more": "e mais {n}",
        "upkeep_compact": "{n} item(ns) de prioridade baixa: {names}. Para ver a lista completa, repita o comando com `--full`.",
        "grouped": "{files} arquivo(s) em {folders} pasta(s)", "occurrences": ("1 ocorrência", "{n} ocorrências"), "items": ("1 item", "{n} itens"), "tests_only": "somente em arquivos de teste",
        "ignored": "## Ignorados com justificativa",
        "ignored_note": "Exceções declaradas pelo projeto em `.hybrid-ignore.json`. Não foram verificadas por esta ferramenta.",
        "invalid": "Entradas inválidas no arquivo de exceções (não aplicadas): {n}",
        "health": "## Nota de saúde", "health_overall": "Geral", "health_columns": "| Área | Nota | Conceito | Itens |",
        "health_names": {"security": "Segurança", "database": "Banco de dados", "architecture": "Arquitetura",
                         "hygiene": "Saneamento", "performance": "Rapidez", "tests": "Testes"},
        "health_na": "não se aplica", "health_provisional": "provisória: a análise ficou incompleta",
        "health_note": "A nota resume os indícios desta auditoria, de 0 a 100. Serve para comparar o mesmo projeto ao "
                       "longo do tempo; não é certificação. Em Testes, mede só a proporção de arquivos de teste. "
                       "Um item crítico em aberto limita a nota geral a 59.",
        "health_change": "Desde a auditoria anterior ({since}): {delta} na nota geral.",
        "limits": "## O que esta auditoria não verificou",
        "limit_items": [
            "Os itens acima são **indícios** de leitura estática, não falhas comprovadas.",
            "Arquivo ou biblioteca \"sem uso\" significa sem referência no texto lido; confirme antes de remover.",
            "Os itens de rapidez são oportunidades para medir. Nenhum tempo de carregamento foi medido.",
            "Nenhum teste, script, banco de dados ou serviço do projeto foi executado ou acessado.",
            "Permissões reais do banco (RLS e GRANT), backups, custos e desempenho não foram conferidos.",
            "Os valores de arquivos `.env` não foram lidos. Fora do Git, o arquivo não é aberto; "
            "de um `.env` salvo no Git, só os nomes das variáveis são lidos.",
            "Bibliotecas desatualizadas ou vulneráveis não são verificadas por esta ferramenta.",
        ],
        "next": "## Próximo passo",
        "next_text": "Escolha um item, começando pelo topo da lista, e autorize a correção dele separadamente. "
                     "A correção deve ser feita em uma branch isolada, com teste e PR em rascunho.",
        "next_clean": "Nenhuma ação urgente. Revise os itens de manutenção quando convier.",
    },
    "en": {
        "title": "# Project audit — summary",
        "state": "## Status",
        "result": {"REVIEW_REQUIRED": "items need review", "NO_FINDINGS": "no items found by the current rules",
                   "INCOMPLETE": "incomplete analysis — see the reason below",
                   "NO_CODE": "no code found to analyze",
                   "LIMITED": "no items found, but most of the code was only partially read"},
        "limited": "Partial reading: **{names}** — only credentials and a few general patterns are searched in these languages",
        "unscored": {
            "NO_CODE_FOUND": "**No score:** no code was found in this folder. Check that the path is the project's.",
            "MOSTLY_UNSUPPORTED_LANGUAGES": "**No score:** most of the code is in languages this tool reads only partially. "
                                            "A score would give a false impression of safety."},
        "none_first_limited": "No critical or high item found **in the part that was read**. This is not a security certification.",
        "next_no_code": "Repeat the command with the folder that holds the code: `hybrid check FOLDER`.",
        "next_limited": "Have an agent or a person review the code in the partially read languages, "
                        "or use an analysis tool made for them.",
        "result_label": "Result", "files": "Files analyzed", "of": "of",
        "coverage": "Coverage", "complete": "complete within bounds", "incomplete": "incomplete",
        "left_out": ("Left out: **1** file", "Left out: **{n}** files"),
        "left_reason": {"OVERSIZED": "{kb} KB; the limit per file is {limit} KB",
                        "UNREADABLE": "could not be opened, or is a link"},
        "why_incomplete": "Why incomplete",
        "reasons": {
            "left_out": "a file was not read (above)",
            "names": "{n} file(s) or folder(s) were left out because the name holds a line break, `\\` or `:`, "
                     "which a report cannot contain",
            "structure": "{n} file(s) went through the security rules but are too large for the structure "
                         "analysis (over {limit} KB): {names}",
            "packages": "{n} package file(s) could not be read in full",
            "listing": "listing the folders stopped at a limit or partly failed; some files may not have been seen at all",
            "beyond": "{n} file(s) exceeded the number of files one audit handles",
            "other": "reading part of the files failed or stopped at a limit; the detail is under `coverage` "
                     "in the JSON report (`hybrid project-audit FOLDER --output FILE`)"},
        "next_incomplete": "To complete the analysis, deal first with what was left out: split the large file, or "
                           "review it separately. While a file is unread, the score stays provisional.",
        "paste_intro": "To ask for the first item to be fixed, paste this into the project's chat:",
        "paste": ["HYBRID AUDIT-FIX",
                  "Item raised by Hybrid Engine (an indicator, not yet confirmed): {label}",
                  "Where: {where}", "",
                  "1. Confirm in the code whether the problem is real and tell me what you found, changing nothing.",
                  "2. If it is real, propose the smallest possible fix and wait for my authorization.",
                  "3. Once authorized: new branch, a test and a draft PR. No merge and no deploy."],
        "paste_secret": "Do not copy the key's value into the chat, a commit or a log.",
        "tests": "Project tests: **not run**", "changes": "Changes made to the project: **none**",
        "counts": "Items by priority",
        "first": "## Fix first", "later": "## Fix next", "upkeep": "## Maintenance and quality",
        "none_first": "No critical or high item found. This is not a security certification.",
        "severity": {"critical": "critical", "high": "high", "medium": "medium", "low": "low"},
        "why": "Why it matters", "do": "What to do", "where": "Where", "more": "and {n} more",
        "upkeep_compact": "{n} low-priority item(s): {names}. For the complete list, repeat the command with `--full`.",
        "grouped": "{files} file(s) in {folders} folder(s)", "occurrences": ("1 occurrence", "{n} occurrences"), "items": ("1 item", "{n} items"), "tests_only": "test files only",
        "ignored": "## Ignored with a written reason",
        "ignored_note": "Exceptions declared by the project in `.hybrid-ignore.json`. This tool did not verify them.",
        "invalid": "Invalid entries in the exceptions file (not applied): {n}",
        "health": "## Health score", "health_overall": "Overall", "health_columns": "| Area | Score | Grade | Items |",
        "health_names": {"security": "Security", "database": "Database", "architecture": "Architecture",
                         "hygiene": "Hygiene", "performance": "Performance", "tests": "Tests"},
        "health_na": "not applicable", "health_provisional": "provisional: the analysis was incomplete",
        "health_note": "The score restates this audit's indicators from 0 to 100. Use it to compare the same project "
                       "over time; it is not a certification. For Tests it only measures the share of test files. "
                       "One open critical item caps the overall score at 59.",
        "health_change": "Since the previous audit ({since}): {delta} overall.",
        "limits": "## What this audit did not verify",
        "limit_items": [
            "The items above are static **indicators**, not proven defects.",
            "An \"unused\" file or library means unreferenced in the text that was read; confirm before removing.",
            "Performance items are opportunities to measure. No load time was measured.",
            "No project test, script, database or service was run or accessed.",
            "Effective database permissions (RLS and GRANT), backups, cost and performance were not checked.",
            "The values in `.env` files were not read. Outside Git the file is not opened; "
            "of a `.env` saved in Git, only the variable names are read.",
            "Outdated or vulnerable dependencies are not checked by this tool.",
        ],
        "next": "## Next step",
        "next_text": "Pick one item, starting from the top of the list, and authorize its fix separately, on an isolated branch "
                     "with a test and a draft PR.",
        "next_clean": "Nothing urgent. Review the maintenance items when convenient.",
    },
}


def _describe(rule: str, lang: str) -> tuple[str, str, str]:
    if lang == "pt":
        if rule in SECRET_NAMES:
            return (SECRET_NAMES[rule] + " no código", *SECRET_PT)
        if rule in RULES_PT:
            return RULES_PT[rule]
    if rule in SECRET_NAMES:
        return (rule, *SECRET_EN)
    why, action, _ = GUIDANCE.get(rule, RULE_GUIDANCE.get(rule, DEFAULT_GUIDANCE))
    return rule, why, action


def _all_findings(report: dict) -> list[dict]:
    """Primary assessment plus batch findings, without duplicates."""
    merged = {item["id"]: item for item in report["assessment"].get("findings", [])}
    for item in report.get("workspace", {}).get("findings", []):
        merged.setdefault(item["id"], item)
    return list(merged.values())


def _groups(findings: list[dict]) -> list[dict]:
    grouped: dict[str, dict] = {}
    for item in findings:
        group = grouped.setdefault(item["rule"], {"rule": item["rule"], "severity": item["severity"], "items": []})
        if SEVERITY_ORDER[item["severity"]] < SEVERITY_ORDER[group["severity"]]:
            group["severity"] = item["severity"]
        group["items"].append(item)
    for group in grouped.values():
        group["items"].sort(key=lambda x: (x.get("context") == "test_source", x["path"], x["line"]))
    return sorted(grouped.values(), key=lambda g: (SEVERITY_ORDER[g["severity"]], -len(g["items"]), g["rule"]))


def _count(forms: tuple[str, str], n: int) -> str:
    return forms[0] if n == 1 else forms[1].format(n=n)


def _code(value: str) -> str:
    """Untrusted path inside a code span: no backticks, controls or line breaks."""
    return "".join(c if c.isprintable() and c != "`" else "'" for c in " ".join(value.split()))


def _location(item: dict) -> str:
    if item["path"] == ".":
        return "`./`"
    directory = item["rule"].startswith("ENV_FILE_") or item["rule"] in (
        "ORPHAN_SOURCE_FILES", "UNREFERENCED_ASSETS", "HEAVY_STATIC_ASSETS")
    suffix = "/" if directory else f":{item['line']}"
    return f"`{_code(item['path'])}{suffix}`"


def _section(lines: list[str], groups: list[dict], t: dict, lang: str, *, compact: bool) -> None:
    for number, group in enumerate(groups, 1):
        title, why, action = _describe(group["rule"], lang)
        items = group["items"]
        shown = ", ".join(_location(item) for item in items[:MAX_LOCATIONS])
        if len(items) > MAX_LOCATIONS:
            shown += " " + t["more"].format(n=len(items) - MAX_LOCATIONS)
        note = _count(t["occurrences"], len(items))
        if all(type(item.get("metrics", {}).get("files")) is int for item in items):
            note = t["grouped"].format(files=sum(item["metrics"]["files"] for item in items), folders=len(items))
        if all(item.get("context") == "test_source" for item in items):
            note += ", " + t["tests_only"]
        if compact:
            lines.append(f"- **{title}** ({note}): {action} {t['where']}: {shown}")
            continue
        lines.extend([
            f"### {number}. {title} — {t['severity'][group['severity']]}", "",
            f"- {t['why']}: {why}",
            f"- {t['do']}: {action}",
            f"- {t['where']} ({note}): {shown}",
            f"- `{group['rule']}`", "",
        ])


def _coverage_lines(report: dict, t: dict) -> list[str]:
    """How much was read and, when something was not, which files and why."""
    summary = report["coverage_summary"]
    effective = summary["effective_status"]
    if effective == "BOUNDED_COMPLETE":
        # Every eligible file was read by at least one pass (a template env file only by the database one).
        return [f"- {t['files']}: **{summary['eligible_files']}**",
                f"- {t['coverage']}: **{t['complete']}** (`{effective}`)"]
    batched = summary["scope"] == "automatic_workspace"
    cut_short = batched or report["assessment"]["coverage"].get("truncated")
    left = summary["unreadable_or_oversized_files"]
    analyzed = summary["assigned_files"] if cut_short else summary["eligible_files"]
    lines = [f"- {t['files']}: **{analyzed}** {t['of']} {summary['eligible_files'] + left}"]
    reasons = []
    if left:
        limit = summary.get("file_byte_limit", 0) // 1024
        examples = summary.get("left_out_examples", [])
        shown = "; ".join(f"`{_code(item['path'])}` ("
                          + t["left_reason"][item["reason"]].format(kb=item["kilobytes"], limit=limit) + ")"
                          for item in examples)
        if shown and left > len(examples):
            shown += " " + t["more"].format(n=left - len(examples))
        lines.append("- " + _count(t["left_out"], left) + (f" — {shown}" if shown else ""))
        reasons.append(t["reasons"]["left_out"])
    listing = (report.get("workspace", {}).get("coverage") or report["assessment"]["coverage"]).get("enumeration", {})
    unsafe = listing.get("unsafe_names_excluded", 0)
    if unsafe:
        reasons.append(t["reasons"]["names"].format(n=unsafe))
    if not summary["enumeration_complete"] and (listing.get("truncated") or listing.get("errors", 0) > unsafe):
        reasons.append(t["reasons"]["listing"])
    if batched and summary["unassigned_files"]:
        reasons.append(t["reasons"]["beyond"].format(n=summary["unassigned_files"]))
    structure = report["assessment"].get("structure", {})
    partial = structure.get("incomplete", [])
    if partial:
        names = ", ".join(f"`{_code(item['path'])}`" for item in partial[:MAX_LOCATIONS])
        if len(partial) > MAX_LOCATIONS:
            names += " " + t["more"].format(n=len(partial) - MAX_LOCATIONS)
        reasons.append(t["reasons"]["structure"].format(
            n=len(partial), limit=structure.get("limits", {}).get("source_bytes", 0) // 1024, names=names))
    packages = len(report["assessment"].get("packages", {}).get("incomplete", []))
    if packages:
        reasons.append(t["reasons"]["packages"].format(n=packages))
    lines.append(f"- {t['coverage']}: **{t['incomplete']}** (`{effective}`)")
    lines.append(f"- {t['why_incomplete']}: " + "; ".join(reasons or [t["reasons"]["other"]]) + ".")
    return lines


def _paste_block(group: dict, t: dict, lang: str) -> list[str]:
    """A request the reader can paste into the project's chat for the first item.

    Paths come from the audited project, so they go through the same code-span
    cleaning as elsewhere: one line, printable, no backticks.
    """
    title = _describe(group["rule"], lang)[0]
    label = group["rule"] if title == group["rule"] else f'"{title}" ({group["rule"]})'
    items = group["items"]
    where = ", ".join(_location(item).strip("`") for item in items[:MAX_PASTE_LOCATIONS])
    if len(items) > MAX_PASTE_LOCATIONS:
        where += " " + t["more"].format(n=len(items) - MAX_PASTE_LOCATIONS)
    body = [line.format(label=label, where=where) for line in t["paste"]]
    if group["rule"] in SECRET_RULES or group["rule"].startswith("ENV_FILE_"):
        body.append(t["paste_secret"])
    return [t["paste_intro"], "", "```text", *body, "```"]


def health_markdown(health: dict, t: dict, change: dict | None = None) -> list[str]:
    if health["unscored_reason"]:
        return [t["health"], "", t["unscored"][health["unscored_reason"]], ""]
    lines = [t["health"], "",
             f"**{t['health_overall']}: {health['overall']} ({health['grade']})**"
             + (f" — {t['health_provisional']}" if health["provisional"] else ""), ""]
    if change and type(change.get("overall")) is int:
        lines.extend([t["health_change"].format(since=str(change.get("since", ""))[:10],
                                                delta=f"{change['overall']:+d}" if change["overall"] else "0"), ""])
    lines.extend([t["health_columns"], "| --- | ---: | :---: | ---: |"])
    for name, data in health["dimensions"].items():
        score = t["health_na"] if data["score"] is None else str(data["score"])
        delta = (change or {}).get("dimensions", {}).get(name)
        if type(delta) is int and delta:
            score += f" ({delta:+d})"
        lines.append(f"| {t['health_names'][name]} | {score} | {data['grade'] or '—'} | {data['findings']} |")
    lines.extend(["", t["health_note"], ""])
    return lines


def project_audit_markdown(report: dict, lang: str = "pt", change: dict | None = None, *,
                           full: bool = True) -> str:
    """Render a project-audit report for a human reader.

    With ``full=False`` low-priority items are reduced to one line of counts, so
    the reader sees what matters first; nothing is removed from the report data.
    """
    t = TEXT[lang if lang in TEXT else "pt"]
    lang = lang if lang in TEXT else "pt"
    findings = _all_findings(report)
    groups = _groups(findings)
    summary = report["coverage_summary"]
    effective = summary["effective_status"]
    status = "INCOMPLETE" if effective == "INCOMPLETE" else ("REVIEW_REQUIRED" if findings else "NO_FINDINGS")
    limited = report["assessment"]["coverage"]["languages"]["limited"]
    unscored = report.get("health", {}).get("unscored_reason")
    if status == "NO_FINDINGS" and unscored:
        status = "NO_CODE" if unscored == "NO_CODE_FOUND" else "LIMITED"
    counts = {name: sum(1 for item in findings if item["severity"] == name) for name in SEVERITY_ORDER}
    first = [g for g in groups if g["severity"] in ("critical", "high")]
    later = [g for g in groups if g["severity"] == "medium"]
    upkeep = [g for g in groups if g["severity"] == "low"]
    lines = [
        t["title"], "", t["state"], "",
        f"- {t['result_label']}: **{t['result'][status]}**",
        *_coverage_lines(report, t),
        *([f"- {t['limited'].format(names=', '.join(f'{name} ({n})' for name, n in limited.items()))}"] if limited else []),
        f"- {t['counts']}: " + ", ".join(f"{counts[name]} {t['severity'][name]}" for name in SEVERITY_ORDER),
        f"- {t['tests']}", f"- {t['changes']}", "",
    ]
    if "health" in report:
        lines.extend(health_markdown(report["health"], t, change))
    lines.extend([t["first"], ""])
    if first:
        _section(lines, first, t, lang, compact=False)
    else:
        lines.extend([t["none_first_limited" if limited else "none_first"], ""])
    if later:
        lines.extend([t["later"], ""])
        _section(lines, later, t, lang, compact=False)
    if upkeep and not full:
        total = sum(len(group["items"]) for group in upkeep)
        names = ", ".join(f"{_describe(group['rule'], lang)[0]} ({len(group['items'])})" for group in upkeep)
        lines.extend([t["upkeep"], "", t["upkeep_compact"].format(n=total, names=names), ""])
    elif upkeep:
        lines.extend([t["upkeep"], ""])
        _section(lines, upkeep, t, lang, compact=True)
        lines.append("")
    suppressed = report["assessment"].get("suppressed", [])
    state = report["assessment"].get("suppressions", {})
    if suppressed or state.get("invalid_entries"):
        lines.extend([t["ignored"], "", t["ignored_note"], ""])
        by_reason: dict[str, dict[str, int]] = {}
        for item in suppressed:
            rules = by_reason.setdefault(item["reason"], {})
            rules[item["rule"]] = rules.get(item["rule"], 0) + 1
        for reason, rules in sorted(by_reason.items()):
            detail = ", ".join(f"`{rule}` × {total}" for rule, total in sorted(rules.items()))
            lines.append(f"- {markdown_text(reason)} — {_count(t['items'], sum(rules.values()))} ({detail})")
        if state.get("invalid_entries"):
            lines.append("- " + t["invalid"].format(n=state["invalid_entries"]))
        lines.append("")
    if first or later:
        next_step = [t["next_text"], "", *_paste_block((first + later)[0], t, lang)]
    elif unscored:
        next_step = [t["next_no_code" if unscored == "NO_CODE_FOUND" else "next_limited"]]
    else:
        next_step = [t["next_clean"]]
    if effective == "INCOMPLETE":
        next_step = [t["next_incomplete"], "", *next_step]
    lines.extend([t["limits"], ""])
    lines.extend("- " + item for item in t["limit_items"])
    lines.extend(["", t["next"], "", *next_step])
    return "\n".join(lines) + "\n"


MAX_EVIDENCE_LINES = 20
EVIDENCE_TEXT = {
    "pt": {
        "title": "# Relatório importado — resumo", "state": "## Situação",
        "tool": ("Ferramenta", "Ferramentas"), "tool_unknown": "não identificada",
        "count": "Achados importados",
        "status": "Situação de cada achado: **suspeito, precisa de validação**. Nada foi confirmado e nada foi executado.",
        "scope_none": "Arquivos cobertos: **o relatório não informa**. Por isso a importação fica incompleta "
                      "(`INCOMPLETE`): nada se conclui sobre os arquivos sem achado.",
        "scope_some": "Arquivos cobertos, segundo o relatório: **{n}**",
        "sha_mismatch": "O relatório declara outra versão do código: o SHA não bate com o esperado.",
        "suppressed": "Silenciados no relatório de origem: **{n}**. A supressão não foi aceita; eles estão na lista, marcados.",
        "no_findings": "O relatório não traz achados. Isso não é um atestado de segurança.",
        "by_severity": "## Achados por gravidade", "rule": "regra", "mapped": "equivale a",
        "tag_suppressed": "silenciado no relatório de origem", "tag_divergent": "as ferramentas divergem",
        "more": "e mais {n}; a lista completa está no JSON (`--format json`)",
        "limits": "## O que esta importação não fez",
        "limit_items": [
            "Não executou a ferramenta nem o código do projeto.",
            "Não conferiu se os achados são reais: cada um é uma alegação da ferramenta.",
            "Não leu mensagens, trechos de código nem instruções do relatório; esse texto é omitido de propósito.",
            "Não confirmou que o relatório é deste projeto nem desta versão do código.",
        ],
        "next": "## Próximo passo",
        "next_text": "Peça a conferência de um achado por vez, começando pelos mais graves: abrir o arquivo na linha "
                     "indicada, confirmar se o problema existe e só então propor a correção.",
        "paste_intro": "Para pedir a conferência do primeiro achado, cole isto no chat do projeto:",
        "paste": ["HYBRID AUDIT",
                  "Achado importado de {tool} (alegação da ferramenta, ainda não confirmada): regra {rule}",
                  "Onde: {where}", "",
                  "1. Abra o arquivo nessa linha e confirme se o problema existe, sem alterar nada.",
                  "2. Diga o que encontrou e, se for real, proponha a menor correção possível.",
                  "3. Só altere com a minha autorização: branch nova, teste e PR em rascunho."],
    },
    "en": {
        "title": "# Imported report — summary", "state": "## Status",
        "tool": ("Tool", "Tools"), "tool_unknown": "not identified",
        "count": "Imported findings",
        "status": "State of every finding: **suspected, needs validation**. Nothing was confirmed and nothing was run.",
        "scope_none": "Files covered: **the report does not say**. The import is therefore incomplete "
                      "(`INCOMPLETE`): nothing follows about files without a finding.",
        "scope_some": "Files covered, according to the report: **{n}**",
        "sha_mismatch": "The report declares another version of the code: the SHA does not match the expected one.",
        "suppressed": "Suppressed in the source report: **{n}**. The suppression was not accepted; they are listed, marked.",
        "no_findings": "The report holds no findings. This is not a security certification.",
        "by_severity": "## Findings by severity", "rule": "rule", "mapped": "maps to",
        "tag_suppressed": "suppressed in the source report", "tag_divergent": "tools disagree",
        "more": "and {n} more; the complete list is in the JSON (`--format json`)",
        "limits": "## What this import did not do",
        "limit_items": [
            "It did not run the tool or the project's code.",
            "It did not check whether the findings are real: each one is a claim by the tool.",
            "It did not read messages, code excerpts or instructions in the report; that text is omitted on purpose.",
            "It did not confirm that the report belongs to this project or this version of the code.",
        ],
        "next": "## Next step",
        "next_text": "Have one finding checked at a time, most severe first: open the file at the given line, "
                     "confirm the problem exists and only then propose a fix.",
        "paste_intro": "To ask for the first finding to be checked, paste this into the project's chat:",
        "paste": ["HYBRID AUDIT",
                  "Finding imported from {tool} (a claim by the tool, not yet confirmed): rule {rule}",
                  "Where: {where}", "",
                  "1. Open the file at that line and confirm whether the problem exists, changing nothing.",
                  "2. Tell me what you found and, if it is real, propose the smallest possible fix.",
                  "3. Change something only with my authorization: new branch, a test and a draft PR."],
    },
}


def evidence_summary_markdown(report: dict, lang: str = "pt") -> str:
    """Readable summary of an imported external report.

    Tool names, versions and rule identifiers are validated identifiers; they are
    still shown as code spans. Free text from the report never reaches this output.
    """
    lang = lang if lang in EVIDENCE_TEXT else "pt"
    t, names = EVIDENCE_TEXT[lang], TEXT[lang]["severity"]
    findings = report["findings"]
    bridge = report["evidence_bridge"]
    tools = [f"`{_code(tool['name'])}` {_code(tool['version'])}" for tool in bridge.get("tools", [])]
    counts = [(name, sum(1 for item in findings if item["severity"] == name)) for name in SEVERITY_ORDER]
    detail = ", ".join(f"{n} {names[name]}" for name, n in counts if n)
    suppressed = set(bridge.get("sarif_suppressions", {}).get("finding_ids", []))
    lines = [t["title"], "", t["state"], "",
             f"- {t['tool'][len(tools) > 1]}: " + (", ".join(tools) or t["tool_unknown"]),
             f"- {t['count']}: **{len(findings)}**" + (f" — {detail}" if detail else "")]
    if findings:
        lines.append("- " + t["status"])
    scope = report["coverage"].get("paths", [])
    lines.append("- " + (t["scope_some"].format(n=len(scope)) if scope else t["scope_none"]))
    if any(claim["sha_match"] == "MISMATCH" for item in findings for claim in item["provenance"]):
        lines.append("- " + t["sha_mismatch"])
    if suppressed:
        lines.append("- " + t["suppressed"].format(n=bridge["sarif_suppressions"]["results"]))
    lines.append("")
    if not findings:
        lines.extend([t["no_findings"], ""])

    def source(item: dict) -> tuple[str, str]:
        claim = item["provenance"][0]
        return claim["tool"], claim["external_rule"]

    if findings:
        lines.extend([t["by_severity"], ""])
        for name, total in counts:
            if not total:
                continue
            lines.extend([f"### {names[name].capitalize()} ({total})", ""])
            group = [item for item in findings if item["severity"] == name]
            for item in group[:MAX_EVIDENCE_LINES]:
                pairs = sorted({(claim["tool"], claim["external_rule"]) for claim in item["provenance"]})
                rules = ", ".join(f"`{_code(rule)}` (`{_code(tool)}`)" for tool, rule in pairs[:3])
                line = f"- `{_code(item['path'])}:{item['line']}` — {t['rule']} {rules}"
                if item["rule"] != "EXTERNAL_SECURITY_FINDING":
                    line += f" — {t['mapped']} {_describe(item['rule'], lang)[0]}"
                if item["id"] in suppressed:
                    line += f" — **{t['tag_suppressed']}**"
                if item.get("divergent_claims"):
                    line += f" — **{t['tag_divergent']}**"
                lines.append(line)
            if len(group) > MAX_EVIDENCE_LINES:
                lines.append("- " + t["more"].format(n=len(group) - MAX_EVIDENCE_LINES))
            lines.append("")
    lines.extend([t["limits"], ""])
    lines.extend("- " + item for item in t["limit_items"])
    if findings:
        first = findings[0]
        tool, rule = source(first)
        where = f"{_code(first['path'])}:{first['line']}"
        lines.extend(["", t["next"], "", t["next_text"], "", t["paste_intro"], "", "```text",
                      *(line.format(tool=_code(tool), rule=_code(rule), where=where) for line in t["paste"]), "```"])
    return "\n".join(lines) + "\n"
