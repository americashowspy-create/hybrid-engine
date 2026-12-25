"""Public CLI: no dependency on Codex, a particular LLM, or a cloud provider."""
from __future__ import annotations

import argparse
import difflib
import json
import re
import subprocess
import sys
from pathlib import Path

from . import __version__
from .audit import scan
from .db_guard import scan_database
from .assessment import assess_project, assessment_markdown
from .project_audit import project_audit
from .summary import TEXT as SUMMARY_TEXT, evidence_summary_markdown, health_markdown, project_audit_markdown
from .archmap import map_brief, map_markdown
from .health import record_history
from .scaffold import MODES as NEW_MODES, STACKS as NEW_STACKS, new_project
from .advisor import advise, advice_markdown, load_assessment
from .advice_handoff import export_advice_package
from .evidence_bridge import import_evidence
from .auto_executor import run_auto
from .agent_bridge import prepare, submit
from .github_adapter import GitHubClient, GitHubError, propose_changes, remote_audit
from .core import make_plan, route
from .runner import run_tests
from .store import hybrid_dir, initialize, read_state, write_json
from .taskboard import list_tasks, note_task, start_task, task_status
from .verification import verify_pr
from .universal import run_universal
from .evidence import save_report
from .chat_package import export_chat_package, work_order_from_bundle


# Order and grouping of the main help; `hybrid COMMAND --help` keeps the details.
COMMAND_GROUPS = (
    ("Dia a dia (everyday)", (
        ("check", "COMECE AQUI (START HERE): nota de saúde e o que corrigir primeiro"),
        ("map", "Mapa do projeto: módulos, dependências e acesso a dados"),
        ("health", "Só a nota de saúde, com histórico opcional"),
        ("new", "Prepara a base de um projeto novo"),
        ("guardian", "Instala e usa o Guardian + Checkpoint em um repositório Git"),
    )),
    ("Relatórios para agentes e CI (reports)", (
        ("project-audit", "Auditoria completa em JSON, com lotes para projetos grandes"),
        ("assess", "Avaliação única de até 250 arquivos"),
        ("db-audit", "Indícios de problemas de banco, sem conectar a ele"),
        ("inspect", "Busca rápida por credenciais e código arriscado"),
        ("advise", "Ordens de revisão a partir de uma avaliação"),
        ("evidence-import", "Importa relatórios JSON ou SARIF de outras ferramentas"),
    )),
    ("GitHub", (
        ("gh-audit", "Audita um repositório remoto, só leitura"),
        ("gh-verify", "Confere o CI real de um PR"),
        ("gh-task", "Diário de tarefas em Issues"),
        ("gh-auto", "Escolhe o fluxo e, com --apply, abre PR em rascunho"),
        ("gh-propose", "Valida um conjunto de mudanças"),
        ("gh-workorder", "Prepara uma ordem de trabalho para um agente"),
        ("gh-execute", "Prévia ou PR em rascunho a partir de uma ordem"),
        ("gh-agent", "Executa um agente local confiável"),
        ("gh-chat-package", "Pacote de código para um agente de chat"),
        ("gh-advice-package", "Pacote de código a partir de uma ordem de revisão"),
    )),
    ("Registro local em .hybrid (local state)", (
        ("init", "Cria a pasta .hybrid no projeto"),
        ("run", "Registra um pedido, com plano e relatório"),
        ("status", "Mostra o último registro"),
    )),
)
WELCOME = """Hybrid Engine: auditoria de projetos, somente leitura.

Comece por aqui:
  hybrid check PASTA     nota de saúde e o que corrigir primeiro
  hybrid check .         o mesmo, na pasta atual

Todos os comandos: hybrid --help
English: hybrid check PATH --lang en"""


def help_text() -> str:
    lines = ["Comece com:  hybrid check PASTA   (somente leitura)",
             "English:     hybrid check --target PATH --lang en"]
    for title, commands in COMMAND_GROUPS:
        lines += ["", title + ":"] + [f"  {name:<18} {text}" for name, text in commands]
    return "\n".join(lines + ["", "Detalhes de um comando: hybrid COMANDO --help"])


def unknown_command(name: str, known: list[str]) -> str:
    if Path(name).is_dir():
        return f"faltou o comando. Para analisar essa pasta: hybrid check {name}"
    close = difflib.get_close_matches(name, known, n=1)
    hint = f"Você quis dizer: hybrid {close[0]}?" if close else "Para começar: hybrid check PASTA."
    return f"o comando '{name}' não existe. {hint} Lista completa: hybrid --help"


def target_problem(target: Path, lang: str) -> str | None:
    """Explain an unusable target in plain words, or return None when it is a folder."""
    text = str(target)
    # Path() collapsed the double slash of a URL, and on Windows it also turned the slashes around.
    address = text.replace("\\", "/")
    remote = re.match(r"(?i)(https?):/+(.+)", address) or re.match(r"(git@[^:]+:.+)", address)
    if remote:
        url = f"{remote.group(1)}://{remote.group(2)}" if remote.lastindex == 2 else address
        return (f"isto é um endereço, e este comando lê uma pasta do computador. Baixe o projeto com "
                f"'git clone {url}' e informe a pasta criada." if lang == "pt" else
                f"this is an address, and this command reads a local folder. Download the project with "
                f"'git clone {url}' and give the folder it creates.")
    path = target.expanduser()
    if not path.exists():
        return (f"a pasta '{text}' não existe. Confira o caminho, ou entre na pasta do projeto e use '.'."
                if lang == "pt" else
                f"the folder '{text}' does not exist. Check the path, or enter the project folder and use '.'.")
    if not path.is_dir():
        return (f"'{text}' é um arquivo. Informe a pasta do projeto." if lang == "pt" else
                f"'{text}' is a file. Give the project folder.")
    return None


def new_project_text(result: dict, lang: str) -> str:
    pt = lang == "pt"
    created = result["status"] == "CREATED"
    if created:
        lines = [f"Projeto preparado em {result['target']}" if pt else f"Project prepared in {result['target']}"]
    else:
        lines = [f"Prévia: nada foi criado ainda em {result['target']}" if pt else
                 f"Preview: nothing was created yet in {result['target']}"]
    for key, label in (("files_to_create", ("Arquivos criados" if created else "Arquivos que serão criados") if pt
                        else ("Files created" if created else "Files to create")),
                       ("existing_files_kept", "Já existiam e foram mantidos" if pt else "Already there, kept"),
                       ("guardian_conflicts", "Conflitos do Guardian (nada foi sobrescrito)" if pt
                        else "Guardian conflicts (nothing was overwritten)")):
        if result.get(key):
            lines += ["", label + ":"] + [f"  {item}" for item in result[key]]
    lines += ["", f"Guardian: {result['guardian']}", f"Git: {result['git']}", ""]
    if created:
        lines += ["Próximos passos:" if pt else "Next steps:"]
        lines += [f"  {n}. {step}" for n, step in enumerate(result["next"], 1)]
    else:
        lines += ["Para criar, repita o comando com --apply." if pt else "To create them, repeat with --apply."]
    return "\n".join(lines)


def _add_target(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("path", type=Path, nargs="?", metavar="PASTA", help="Project folder (default: current folder)")
    parser.add_argument("--target", type=Path, help="Same as PASTA")


def markdown_report(report: dict, test: dict) -> str:
    lines = [
        "# Hybrid Engine — Execution report",
        "", f"- Flow: **{report['flow']}**",
        f"- Target: `{report['target']}`",
        f"- Files scanned: {report['audit']['files_scanned']}",
        f"- Stack signals: {', '.join(report['audit']['stack']) or 'none'}",
        f"- Findings: {len(report['audit']['findings'])}",
        f"- Tests: **{test['status']}**",
        "", "## Findings", "",
    ]
    for issue in report["audit"]["findings"]:
        lines.append(f"- **{issue['severity']}** {issue['rule']} — `{issue['path']}:{issue['line']}` (suspected; validation required)")
    if not report["audit"]["findings"]:
        lines.append("No findings from the built-in rules (not proof of safety).")
    if "db_guard" in report:
        db = report["db_guard"]
        lines += ["", "## DB Guard — offline static signals", "",
                  f"- Status: **{db['status']}**",
                  f"- Database signals: {', '.join(db['database_signals']) or 'none'}",
                  f"- Findings: {len(db['findings'])}", ""]
        for issue in db["findings"]:
            lines.append(f"- **{issue['severity']}** {issue['rule']} — {issue['path']}:{issue['line']} (suspected)")
        lines += ["", "### Not verified against a real database", ""]
        for category, item in db["verification"].items():
            lines.append(f"- {category}: **{item['status']}** — {item['reason']}")
        lines.append("")
    lines += ["", "## Limits", ""]
    lines += ["- " + value for value in report["audit"]["limitations"]]
    lines += ["- Code fixes, PR creation, deployment and complete verification require an authorized execution adapter."]
    return "\n".join(lines) + "\n"


def tolerant_output() -> None:
    """A pipe on Windows uses a legacy code page: replace what it cannot show instead of crashing.

    Files written with --output or --summary are always UTF-8 and are not affected.
    """
    for stream in (sys.stdout, sys.stderr):
        encoding = (getattr(stream, "encoding", None) or "").lower().replace("-", "")
        if encoding not in ("", "utf8") and hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")


def main(argv: list[str] | None = None) -> int:
    tolerant_output()
    parser = argparse.ArgumentParser(
        prog="hybrid", usage="hybrid COMANDO [opções]", description=help_text(),
        formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="command", required=True, prog="hybrid", metavar="COMANDO", help=argparse.SUPPRESS)
    check_parser = sub.add_parser(
        "check", description="START HERE: read-only health score, what to fix first and a short map, in plain language")
    _add_target(check_parser)
    check_parser.add_argument("--lang", choices=("pt", "en"), default="pt")
    check_parser.add_argument("--full", action="store_true", help="List low-priority items instead of counting them")
    check_parser.add_argument("--history", type=Path,
                              help="Append the health score to this history file (outside the target) and show the change")
    basic_help = {
        "init": "Create the local .hybrid state folder in a project",
        "inspect": "Quick read-only scan for credentials and risky code patterns",
        "run": "Route a request, save a plan and a report under .hybrid",
        "status": "Show the last saved run for a project",
    }
    for command in ("init", "inspect", "run", "status"):
        p = sub.add_parser(command, description=basic_help[command])
        _add_target(p)
        if command == "run":
            p.add_argument("--intent", required=True, help="Request in natural language; e.g. HYBRID AUDIT-FIX")
            p.add_argument("--tests", action="store_true", help="Explicitly run recognized project test scripts")
    db_audit_parser = sub.add_parser("db-audit", description="Offline read-only database heuristics (no DB access)")
    _add_target(db_audit_parser)
    db_audit_parser.add_argument("--output", type=Path, help="Optional JSON report path")

    assess_parser = sub.add_parser("assess", description="Offline unified project assessment (no code execution)")
    _add_target(assess_parser)
    assess_parser.add_argument("--output", type=Path, help="Optional explicit report output path")
    assess_parser.add_argument("--format", choices=("json", "markdown"), default="json")

    project_parser = sub.add_parser("project-audit", description="Read-only assessment and prioritized advice for an AI reviewer")
    _add_target(project_parser)
    project_parser.add_argument("--output", type=Path, help="Optional JSON report path")
    project_parser.add_argument("--no-auto-scope", action="store_true",
                                help="Disable automatic bounded file batches when the single scan truncates")
    project_parser.add_argument("--strict-coverage", action="store_true",
                                help="Exit 1 if the effective static coverage is incomplete; still emit the report")
    project_parser.add_argument("--format", choices=("json", "markdown"), default="json",
                                help="markdown prints a readable summary grouped by priority")
    project_parser.add_argument("--lang", choices=("pt", "en"), default="pt",
                                help="Language of the readable summary (default: pt)")
    project_parser.add_argument("--summary", type=Path,
                                help="Also write the readable summary to this path (outside the target)")
    project_parser.add_argument("--full", action="store_true",
                                help="With --format markdown, list low-priority items instead of counting them")
    project_parser.add_argument("--history", type=Path,
                                help="Append the health score to this history file (outside the target) and show the change")
    project_parser.add_argument("--include-file-manifest", action="store_true",
                                help="Opt in to private relative path lists (requires --output)")

    new_parser = sub.add_parser("new", description="Prepare a new project: ignore rules, env example, docs, CI and Guardian")
    new_parser.add_argument("--target", type=Path, required=True, help="Folder to create or prepare")
    new_parser.add_argument("--name", required=True, help="Project name for the generated documents")
    new_parser.add_argument("--stack", choices=NEW_STACKS, default="web")
    new_parser.add_argument("--guardian", choices=NEW_MODES, default="protected", dest="guardian_mode")
    new_parser.add_argument("--owner", help="GitHub user or team for CODEOWNERS (strict mode)")
    new_parser.add_argument("--lang", choices=("pt", "en"), default="pt")
    new_parser.add_argument("--apply", action="store_true", help="Create the files; without it, only preview")
    new_parser.add_argument("--format", choices=("text", "json"),
                            help="Default: text in a terminal, JSON when the output is piped or captured")
    map_parser = sub.add_parser("map", description="Read-only architecture map: modules, dependencies, data access")
    _add_target(map_parser)
    map_parser.add_argument("--format", choices=("markdown", "json"), default="markdown")
    map_parser.add_argument("--lang", choices=("pt", "en"), default="pt")
    map_parser.add_argument("--output", type=Path, help="Write the map to this path (outside the target)")
    health_parser = sub.add_parser("health", description="Read-only health score per area, with optional history")
    _add_target(health_parser)
    health_parser.add_argument("--format", choices=("markdown", "json"), default="markdown")
    health_parser.add_argument("--lang", choices=("pt", "en"), default="pt")
    health_parser.add_argument("--history", type=Path,
                               help="Append the score to this history file (outside the target) and show the change")
    guardian_parser = sub.add_parser(
        "guardian", description="Opt-in Guardian + Checkpoint for an authorized Git repository")
    guardian_parser.add_argument(
        "guardian_args", nargs=argparse.REMAINDER,
        help="Guardian command and flags: init/onboard/checkpoint/verify/finish/history/restore/merge/upgrade/status")

    advisor = sub.add_parser("advise", description="Offline implementation review orders from an assessment")
    advisor.add_argument("--report", type=Path, required=True)
    advisor.add_argument("--output", type=Path)
    advisor.add_argument("--format", choices=("json", "markdown"), default="json")

    bridge = sub.add_parser("evidence-import", description="Import bounded security evidence offline; never run tools")
    bridge.add_argument("--report", type=Path, action="append", required=True)
    bridge.add_argument("--expected-sha")
    bridge.add_argument("--output", type=Path)
    bridge.add_argument("--format", choices=("json", "markdown"), default="json")
    bridge.add_argument("--lang", choices=("pt", "en"), default="pt", help="Language of the Markdown summary")

    gh_audit = sub.add_parser("gh-audit", description="Read-only audit of an accessible GitHub repository")
    gh_audit.add_argument("--repo", required=True, help="owner/name")
    gh_audit.add_argument("--ref", help="Source branch or commit (default: default branch)")
    gh_audit.add_argument("--output", type=Path, help="Optional JSON report path")
    gh_audit.add_argument("--path", action="append", dest="scope_paths",
                          help="Exact file path; repeat to limit audit scope")

    gh_pr = sub.add_parser("gh-propose", description="Validate a change-set; optionally create a draft PR")
    gh_pr.add_argument("--manifest", required=True, type=Path, help="Reviewed JSON change-set")
    gh_pr.add_argument("--apply", action="store_true", help="Write an isolated branch and draft PR")

    gh_verify = sub.add_parser("gh-verify", description="Verify real PR-head CI evidence")
    gh_verify.add_argument("--repo", required=True, help="owner/name")
    gh_verify.add_argument("--pr", required=True, type=int, help="PR number")
    gh_verify.add_argument("--require-check", action="append", default=[],
                           help="Expected CI job or status context; repeat for required jobs")
    gh_verify.add_argument("--output", type=Path, help="Write JSON evidence and adjacent Markdown report")
    gh_verify.add_argument("--strict", action="store_true", help="Exit nonzero unless every required check passes")

    gh_task = sub.add_parser("gh-task", description="Durable task journal in GitHub Issues")
    gh_task.add_argument("action", choices=("start", "list", "status", "note"))
    gh_task.add_argument("--repo", required=True, help="owner/name")
    gh_task.add_argument("--goal", help="Task objective for start")
    gh_task.add_argument("--issue", type=int, help="Task issue number for status or note")
    gh_task.add_argument("--state", choices=("in_progress", "blocked", "review_ready", "completed_reported"))
    gh_task.add_argument("--summary", help="Progress summary for note")
    gh_task.add_argument("--pr", type=int, help="Optional PR associated with note")
    gh_task.add_argument("--apply", action="store_true", help="Explicitly allow start or note writes")

    gh_auto = sub.add_parser("gh-auto", description="Read-only workflow routing with optional guarded draft PR")
    gh_auto.add_argument("--repo", required=True, help="owner/name")
    gh_auto.add_argument("--intent", required=True, help="Natural language: HYBRID AUDIT-FIX ...")
    gh_auto.add_argument("--ref", help="Branch to audit (defaults to repo default)")
    gh_auto.add_argument("--apply", action="store_true", help="Opt in to a limited safe fix via draft PR")
    gh_auto.add_argument("--path", action="append", dest="scope_paths",
                         help="Exact audited file; include .gitignore for guarded remediation")

    gh_order = sub.add_parser("gh-workorder", description="Prepare a SHA-pinned AI-agent work order")
    gh_order.add_argument("--repo", required=True, help="owner/name")
    gh_order.add_argument("--goal", required=True, help="Task description")
    gh_order.add_argument("--ref", help="Base branch (defaults to repo default)")
    gh_order.add_argument("--output", type=Path, help="Optional JSON file output")
    gh_order.add_argument("--path", action="append", dest="scope_paths",
                          help="Exact file to audit; repeat for scoped work order")

    gh_exec = sub.add_parser("gh-execute", description="Preview an agent patch or create a draft PR")
    gh_exec_source = gh_exec.add_mutually_exclusive_group(required=True)
    gh_exec_source.add_argument("--order", type=Path, help="JSON work-order")
    gh_exec_source.add_argument("--bundle", type=Path, help="SHA-pinned chat package JSON")
    gh_exec.add_argument("--manifest", required=True, type=Path, help="Reviewed JSON change-set")
    gh_exec.add_argument("--apply", action="store_true", help="Opt in to draft PR creation")

    gh_agent = sub.add_parser("gh-agent", description="Opt-in agent-neutral stdio executor (draft PR only)")
    gh_agent.add_argument("--repo", required=True, help="owner/name")
    gh_agent.add_argument("--goal", required=True, help="HYBRID DEBUG, BUILD or AUDIT-FIX")
    gh_agent.add_argument("--ref", help="Existing base branch")
    gh_agent.add_argument("--path", action="append", dest="scope_paths", required=True,
                          help="Audited exact file; repeat for each source file")
    gh_agent.add_argument("--agent-bin", required=True, help="Trusted local executable; never a shell string")
    gh_agent.add_argument("--agent-arg", action="append", default=[], help="Additional argument; repeat")
    gh_agent.add_argument("--agent-env", action="append", default=[],
                          help="Explicit environment variable passed to agent, never GitHub tokens")
    gh_agent.add_argument("--timeout", type=int, default=180)
    gh_agent.add_argument("--apply", action="store_true", help="Opt-in isolated branch and draft PR")

    gh_chat = sub.add_parser("gh-chat-package", description="Write scoped SHA-pinned code bundle for a connected chat agent")
    gh_chat.add_argument("--repo", required=True, help="owner/name")
    gh_chat.add_argument("--goal", required=True, help="HYBRID DEBUG / AUDIT-FIX / BUILD goal")
    gh_chat.add_argument("--ref", help="Target branch (default: default branch)")
    gh_chat.add_argument("--path", action="append", dest="scope_paths", required=True,
                         help="Audited exact file path (repeat, max 20)")
    gh_chat.add_argument("--output", required=True, type=Path,
                         help="New private local JSON filename; no source code printed")

    advice_package = sub.add_parser("gh-advice-package", description="Read-only Advisor -> private SHA-pinned source bundle")
    advice_package.add_argument("--report", required=True, type=Path, help="Existing assessment v1 JSON")
    advice_package.add_argument("--order-id", required=True, help="One Advisor review order ID")
    advice_package.add_argument("--repo", required=True, help="owner/name (the code to independently verify)")
    advice_package.add_argument("--ref", help="Source branch (default: repository default)")
    advice_package.add_argument("--output", required=True, type=Path, help="New private JSON bundle file")

    argv = sys.argv[1:] if argv is None else argv
    if not argv:
        print(WELCOME)
        return 0
    if not argv[0].startswith("-") and argv[0] not in sub.choices:
        parser.exit(2, f"hybrid: {unknown_command(argv[0], list(sub.choices))}\n")
    args = parser.parse_args(argv)
    if hasattr(args, "path"):
        if args.path is not None and args.target is not None:
            sub.choices[args.command].error("informe a pasta uma vez só / give the folder only once")
        args.target = args.path or args.target or Path(".")
        problem = target_problem(args.target, getattr(args, "lang", "en"))
        if problem:
            parser.exit(2, f"hybrid: {problem}\n")

    if args.command == "new":
        try:
            output = new_project(args.target, args.name, stack=args.stack, mode=args.guardian_mode,
                                 owner=args.owner, lang=args.lang, apply=args.apply)
        except (ValueError, OSError, subprocess.SubprocessError) as exc:
            parser.exit(2, f"hybrid: {exc}\n")
        style = args.format or ("text" if sys.stdout.isatty() else "json")
        print(new_project_text(output, args.lang) if style == "text"
              else json.dumps(output, indent=2, ensure_ascii=False))
        return 0
    if args.command == "guardian":
        from .guardian import main as guardian_main
        return guardian_main(args.guardian_args)

    if args.command in ("gh-audit", "gh-propose", "gh-task", "gh-verify", "gh-auto", "gh-workorder", "gh-execute", "gh-agent", "gh-chat-package", "gh-advice-package"):
        try:
            client = GitHubClient()
            if args.command == "gh-audit":
                output = (remote_audit(client, args.repo, args.ref, scope_paths=args.scope_paths)
                          if args.scope_paths else remote_audit(client, args.repo, args.ref))
                if args.output:
                    write_json(args.output.expanduser(), output)
            elif args.command == "gh-propose":
                document = json.loads(args.manifest.read_text(encoding="utf-8"))
                output = propose_changes(client, document, apply=args.apply)
            elif args.command == "gh-verify":
                output = (verify_pr(client, args.repo, args.pr, required_checks=args.require_check)
                          if args.require_check else verify_pr(client, args.repo, args.pr))
                if args.output:
                    save_report(output, args.output.expanduser())
            elif args.command == "gh-auto":
                output = (run_auto(client, args.repo, args.intent, ref=args.ref,
                                   apply=args.apply, scope_paths=args.scope_paths)
                          if args.scope_paths else
                          run_auto(client, args.repo, args.intent, ref=args.ref, apply=args.apply))
            elif args.command == "gh-workorder":
                output = (prepare(client, args.repo, args.goal, ref=args.ref,
                                  scope_paths=args.scope_paths)
                          if args.scope_paths else prepare(client, args.repo, args.goal, ref=args.ref))
                if args.output:
                    write_json(args.output.expanduser(), output)
            elif args.command == "gh-advice-package":
                output = export_advice_package(
                    client, args.report, args.order_id, args.repo, args.output,
                    ref=args.ref,
                )
            elif args.command == "gh-chat-package":
                output = export_chat_package(
                    client, args.repo, args.goal, args.scope_paths, args.output,
                    ref=args.ref,
                )
            elif args.command == "gh-agent":
                output = run_universal(
                    client, args.repo, args.goal, args.scope_paths,
                    [args.agent_bin, *args.agent_arg],
                    ref=args.ref, apply=args.apply, timeout=args.timeout,
                    allow_env=args.agent_env,
                )
            elif args.command == "gh-execute":
                if args.bundle is not None:
                    bundle = json.loads(args.bundle.read_text(encoding="utf-8"))
                    order = work_order_from_bundle(bundle)
                else:
                    order = json.loads(args.order.read_text(encoding="utf-8"))
                manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
                output = submit(client, order, manifest, apply=args.apply)
            elif args.action == "start":
                if not args.goal:
                    raise ValueError("gh-task start requires --goal")
                output = start_task(client, args.repo, args.goal, apply=args.apply)
            elif args.action == "list":
                output = list_tasks(client, args.repo)
            elif args.action == "status":
                if args.issue is None:
                    raise ValueError("gh-task status requires --issue")
                output = task_status(client, args.repo, args.issue)
            else:
                if args.issue is None or not args.state or not args.summary:
                    raise ValueError("gh-task note requires --issue, --state and --summary")
                output = note_task(client, args.repo, args.issue, args.state,
                                   args.summary, pr_number=args.pr, apply=args.apply)
            print(json.dumps(output, ensure_ascii=False, indent=2))
            if args.command == "gh-verify" and args.strict and output.get("ci") != "PASSED":
                return 1
            return 0
        except (OSError, ValueError, GitHubError, KeyError, TypeError, json.JSONDecodeError) as exc:
            parser.exit(2, f"hybrid: {exc}\n")
    if args.command in {"advise", "evidence-import"}:
        try:
            output = (advise(load_assessment(args.report)) if args.command == "advise" else
                      import_evidence(args.report, args.expected_sha))
            rendered = ((advice_markdown(output) if args.command == "advise" else
                         evidence_summary_markdown(output, args.lang)) if args.format == "markdown" else
                        json.dumps(output, ensure_ascii=False, indent=2) + "\n")
            if args.output:
                destination = args.output.expanduser()
                if destination.resolve() in {p.expanduser().resolve() for p in ([args.report] if args.command == "advise" else args.report)}:
                    raise ValueError("Advice output must not overwrite its input report")
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_text(rendered, encoding="utf-8")
            print(rendered, end="")
            return 0
        except (OSError, ValueError) as exc:
            parser.exit(2, f"hybrid: {exc}\n")
    strict_coverage_failed = False
    try:
        root = args.target.expanduser().resolve(strict=True)
        if args.command == "project-audit":
            if args.include_file_manifest and not args.output:
                raise ValueError("--include-file-manifest requires --output outside the target")
            if args.output:
                destination = args.output.expanduser().resolve()
                if destination.is_relative_to(root):
                    raise ValueError("Project audit output must be outside the target directory")
            if args.summary:
                summary_path = args.summary.expanduser().resolve()
                if summary_path.is_relative_to(root):
                    raise ValueError("Project audit summary must be outside the target directory")
            if args.history:
                history_path = args.history.expanduser().resolve()
                if history_path.is_relative_to(root):
                    raise ValueError("Health history must be outside the target directory")
            result = project_audit(
                root, auto_scope=not args.no_auto_scope,
                include_manifest=args.include_file_manifest)
            summary = result["coverage_summary"]
            strict_coverage_failed = (
                args.strict_coverage and summary["effective_status"] == "INCOMPLETE")
            trend = record_history(history_path, root, result["health"]) if args.history else None
            if trend:
                result["health"]["history"] = trend
            readable = project_audit_markdown(result, args.lang, trend["change"] if trend else None)
            if args.summary:  # A file is a reference document: always complete.
                summary_path.parent.mkdir(parents=True, exist_ok=True)
                summary_path.write_text(readable, encoding="utf-8")
            if args.format == "markdown":
                if args.output:
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    destination.write_text(readable, encoding="utf-8")
                print(project_audit_markdown(result, args.lang, trend["change"] if trend else None,
                                             full=args.full), end="")
                return 1 if strict_coverage_failed else 0
            if args.output:
                path = write_json(destination, result)
                output = {
                    "schema_version": 1,
                    "kind": result["kind"],
                    "status": result["status"],
                    "target": result["target"],
                    "coverage": result["coverage"]["status"],
                    "findings": len(result["assessment"].get("findings", [])),
                    "orders": len(result["advisor"].get("work_orders", [])),
                    "tests": "NOT_RUN",
                    "output": str(path),
                    "effective_coverage": summary["effective_status"],
                    "enumerated_files": summary["enumerated_regular_files"],
                    "eligible_files": summary["eligible_files"],
                    "assigned_files": summary["assigned_files"],
                    "pending_files": summary["unassigned_files"],
                    "general_files_scanned": summary["general_files_scanned"],
                    "unreadable_or_oversized_files": summary["unreadable_or_oversized_files"],
                    "manifest_included": "file_manifest" in result,
                    "suppressed": len(result["assessment"].get("suppressed", [])),
                    "health": {"overall": result["health"]["overall"], "grade": result["health"]["grade"]},
                }
                if args.summary:
                    output["summary"] = str(summary_path)
                if "workspace" in result:
                    workspace = result["workspace"]
                    output["workspace_status"] = workspace["status"]
                    output["workspace_coverage"] = workspace["coverage"]["status"]
                    output["partitions"] = workspace["coverage"]["partitions"]
                    output["eligible_files"] = workspace["coverage"]["eligible_files"]
                    output["workspace_findings"] = len(workspace["findings"])
            else:
                output = result
        elif args.command == "check":
            if args.history:
                history_path = args.history.expanduser().resolve()
                if history_path.is_relative_to(root):
                    raise ValueError("Health history must be outside the target directory")
            result = project_audit(root)
            trend = record_history(history_path, root, result["health"]) if args.history else None
            print(project_audit_markdown(result, args.lang, trend["change"] if trend else None, full=args.full))
            if "architecture_map" in result:
                print(map_brief(result["architecture_map"], args.lang), end="")
            return 0
        elif args.command in ("map", "health"):
            if args.command == "health" and args.history:
                history_path = args.history.expanduser().resolve()
                if history_path.is_relative_to(root):
                    raise ValueError("Health history must be outside the target directory")
            if args.command == "map" and args.output:
                destination = args.output.expanduser().resolve()
                if destination.is_relative_to(root):
                    raise ValueError("Map output must be outside the target directory")
            result = project_audit(root)
            if args.command == "map":
                output = result["architecture_map"]
                rendered = map_markdown(output, args.lang)
            else:
                output = result["health"]
                trend = record_history(history_path, root, output) if args.history else None
                if trend:
                    output["history"] = trend
                labels = SUMMARY_TEXT[args.lang]
                rendered = "\n".join(health_markdown(output, labels, trend["change"] if trend else None)) + "\n"
            if args.command == "map" and args.output:
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_text(rendered if args.format == "markdown"
                                       else json.dumps(output, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            if args.format == "markdown":
                print(rendered, end="")
                return 0
        elif args.command == "db-audit":
            output = scan_database(root)
            if args.output:
                write_json(args.output.expanduser(), output)
        elif args.command == "assess":
            output = assess_project(root)
            if args.format == "markdown":
                rendered = assessment_markdown(output)
                if args.output:
                    destination = args.output.expanduser()
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    destination.write_text(rendered, encoding="utf-8")
                print(rendered, end="")
                return 0
            if args.output:
                write_json(args.output.expanduser(), output)
        elif args.command == "init":
            output = initialize(root)
        elif args.command == "inspect":
            output = scan(root)
        elif args.command == "status":
            output = read_state(root)
        else:
            initialize(root)
            plan = make_plan(args.intent, str(root))
            paths = hybrid_dir(root)
            plan_path = write_json(paths / "plans" / (plan["id"] + ".json"), plan)
            audit = scan(root)
            db_guard = scan_database(root)
            tests = run_tests(root) if args.tests else {"status": "NOT_RUN", "reason": "Requires --tests"}
            report = {
                "schema_version": 1,
                "id": plan["id"], "target": str(root),
                "flow": route(args.intent), "plan": str(plan_path),
                "audit": audit, "tests": tests,
                "status": "needs_agent_execution" if plan["flow"] in ("build", "audit-fix", "debug", "review") else "reported",
            }
            if db_guard["database_signals"] or db_guard["findings"] or plan["flow"] == "db-audit":
                report["db_guard"] = db_guard
            report_path = write_json(paths / "reports" / (plan["id"] + ".json"), report)
            markdown_path = paths / "reports" / (plan["id"] + ".md")
            markdown_path.write_text(markdown_report(report, tests), encoding="utf-8")
            state = {
                "schema_version": 1, "status": report["status"], "last_run": plan["id"],
                "flow": plan["flow"], "plan": str(plan_path),
                "report": str(report_path), "report_markdown": str(markdown_path),
                "tests_status": tests["status"], "findings": len(audit["findings"]),
            }
            if "db_guard" in report:
                state["db_guard_status"] = db_guard["status"]
                state["db_guard_findings"] = len(db_guard["findings"])
            write_json(paths / "state.json", state)
            output = state
        print(json.dumps(output, ensure_ascii=False, indent=2))
        return 1 if strict_coverage_failed else 0
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        parser.exit(2, f"hybrid: {exc}\n")


if __name__ == "__main__":
    raise SystemExit(main())
