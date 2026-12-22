"""Human-readable project-audit summary, in Portuguese or English.

Groups findings by rule and priority so a non-specialist can see what to fix
first. Carries no source excerpts or values, and repeats what was not verified.
"""
from __future__ import annotations

from .advisor import RULE_GUIDANCE
from .assessment import DEFAULT_GUIDANCE, GUIDANCE, SEVERITY_ORDER, markdown_text

MAX_LOCATIONS = 5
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
        "Um arquivo de ambiente privado está registrado no Git. As senhas e chaves dele podem estar no histórico.",
        "Pare de rastrear o arquivo, adicione-o ao .gitignore e troque todas as chaves que ele continha."),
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
    "CONCENTRATED_CONTROL_FLOW": ("Lógica concentrada em um arquivo", "O arquivo tem muitas ramificações de decisão.",
                                  "Avalie extrair um comportamento testável de cada vez."),
}
TEXT = {
    "pt": {
        "title": "# Auditoria do projeto — resumo",
        "state": "## Situação",
        "result": {"REVIEW_REQUIRED": "há itens para revisar", "NO_FINDINGS": "nenhum item encontrado pelas regras atuais",
                   "INCOMPLETE": "análise incompleta — veja a cobertura"},
        "result_label": "Resultado", "files": "Arquivos analisados", "of": "de", "eligible": "elegíveis",
        "coverage": "Cobertura", "complete": "completa dentro dos limites", "incomplete": "incompleta",
        "tests": "Testes do projeto: **não executados**", "changes": "Alterações feitas no projeto: **nenhuma**",
        "counts": "Itens por prioridade",
        "first": "## Corrigir primeiro", "later": "## Corrigir depois", "upkeep": "## Manutenção e qualidade",
        "none_first": "Nenhum item crítico ou alto encontrado. Isso não é um atestado de segurança.",
        "severity": {"critical": "crítico", "high": "alto", "medium": "médio", "low": "baixo"},
        "why": "Por que importa", "do": "O que fazer", "where": "Onde", "more": "e mais {n}",
        "occurrences": ("1 ocorrência", "{n} ocorrências"), "items": ("1 item", "{n} itens"), "tests_only": "somente em arquivos de teste",
        "ignored": "## Ignorados com justificativa",
        "ignored_note": "Exceções declaradas pelo projeto em `.hybrid-ignore.json`. Não foram verificadas por esta ferramenta.",
        "invalid": "Entradas inválidas no arquivo de exceções (não aplicadas): {n}",
        "limits": "## O que esta auditoria não verificou",
        "limit_items": [
            "Os itens acima são **indícios** de leitura estática, não falhas comprovadas.",
            "Nenhum teste, script, banco de dados ou serviço do projeto foi executado ou acessado.",
            "Permissões reais do banco (RLS e GRANT), backups, custos e desempenho não foram conferidos.",
            "O conteúdo de arquivos `.env` privados não foi aberto.",
            "Bibliotecas desatualizadas ou vulneráveis não são verificadas por esta ferramenta.",
        ],
        "next": "## Próximo passo",
        "next_text": "Escolha um item de **Corrigir primeiro** e autorize a correção dele separadamente. "
                     "A correção deve ser feita em uma branch isolada, com teste e PR em rascunho.",
        "next_clean": "Nenhuma ação urgente. Revise os itens de manutenção quando convier.",
    },
    "en": {
        "title": "# Project audit — summary",
        "state": "## Status",
        "result": {"REVIEW_REQUIRED": "items need review", "NO_FINDINGS": "no items found by the current rules",
                   "INCOMPLETE": "incomplete analysis — see coverage"},
        "result_label": "Result", "files": "Files analyzed", "of": "of", "eligible": "eligible",
        "coverage": "Coverage", "complete": "complete within bounds", "incomplete": "incomplete",
        "tests": "Project tests: **not run**", "changes": "Changes made to the project: **none**",
        "counts": "Items by priority",
        "first": "## Fix first", "later": "## Fix next", "upkeep": "## Maintenance and quality",
        "none_first": "No critical or high item found. This is not a security certification.",
        "severity": {"critical": "critical", "high": "high", "medium": "medium", "low": "low"},
        "why": "Why it matters", "do": "What to do", "where": "Where", "more": "and {n} more",
        "occurrences": ("1 occurrence", "{n} occurrences"), "items": ("1 item", "{n} items"), "tests_only": "test files only",
        "ignored": "## Ignored with a written reason",
        "ignored_note": "Exceptions declared by the project in `.hybrid-ignore.json`. This tool did not verify them.",
        "invalid": "Invalid entries in the exceptions file (not applied): {n}",
        "limits": "## What this audit did not verify",
        "limit_items": [
            "The items above are static **indicators**, not proven defects.",
            "No project test, script, database or service was run or accessed.",
            "Effective database permissions (RLS and GRANT), backups, cost and performance were not checked.",
            "The contents of private `.env` files were not opened.",
            "Outdated or vulnerable dependencies are not checked by this tool.",
        ],
        "next": "## Next step",
        "next_text": "Pick one item under **Fix first** and authorize its fix separately, on an isolated branch "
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
    suffix = "/" if item["rule"].startswith("ENV_FILE_") else f":{item['line']}"
    return f"`{_code(item['path'])}{suffix}`"


def _section(lines: list[str], groups: list[dict], t: dict, lang: str, *, compact: bool) -> None:
    for number, group in enumerate(groups, 1):
        title, why, action = _describe(group["rule"], lang)
        items = group["items"]
        shown = ", ".join(_location(item) for item in items[:MAX_LOCATIONS])
        if len(items) > MAX_LOCATIONS:
            shown += " " + t["more"].format(n=len(items) - MAX_LOCATIONS)
        note = _count(t["occurrences"], len(items))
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


def project_audit_markdown(report: dict, lang: str = "pt") -> str:
    """Render a project-audit report for a human reader."""
    t = TEXT[lang if lang in TEXT else "pt"]
    lang = lang if lang in TEXT else "pt"
    findings = _all_findings(report)
    groups = _groups(findings)
    summary = report["coverage_summary"]
    effective = summary["effective_status"]
    status = "INCOMPLETE" if effective == "INCOMPLETE" else ("REVIEW_REQUIRED" if findings else "NO_FINDINGS")
    counts = {name: sum(1 for item in findings if item["severity"] == name) for name in SEVERITY_ORDER}
    first = [g for g in groups if g["severity"] in ("critical", "high")]
    later = [g for g in groups if g["severity"] == "medium"]
    upkeep = [g for g in groups if g["severity"] == "low"]
    lines = [
        t["title"], "", t["state"], "",
        f"- {t['result_label']}: **{t['result'][status]}**",
        f"- {t['files']}: **{summary['assigned_files']}** {t['of']} {summary['eligible_files']} {t['eligible']}",
        f"- {t['coverage']}: **{t['complete'] if effective == 'BOUNDED_COMPLETE' else t['incomplete']}** (`{effective}`)",
        f"- {t['counts']}: " + ", ".join(f"{counts[name]} {t['severity'][name]}" for name in SEVERITY_ORDER),
        f"- {t['tests']}", f"- {t['changes']}", "", t["first"], "",
    ]
    if first:
        _section(lines, first, t, lang, compact=False)
    else:
        lines.extend([t["none_first"], ""])
    if later:
        lines.extend([t["later"], ""])
        _section(lines, later, t, lang, compact=False)
    if upkeep:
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
    lines.extend([t["limits"], ""])
    lines.extend("- " + item for item in t["limit_items"])
    lines.extend(["", t["next"], "", t["next_text"] if first or later else t["next_clean"]])
    return "\n".join(lines) + "\n"
