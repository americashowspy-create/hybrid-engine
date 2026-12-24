"""A transparent health score per dimension, with an optional history file.

The score only restates the static findings of one audit in a comparable form.
It is not a certification, not a measure of test coverage and not a ranking
against other projects. Its use is to see whether one project moved between
two audits made with the same rules.
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

from .source_io import read_source

WEIGHTS = {"critical": 30, "high": 15, "medium": 6, "low": 2}
REPEAT_CAP = 5  # One rule firing many times stops lowering the score after this many.
DIMENSIONS = ("security", "database", "architecture", "hygiene", "performance", "tests")
SHARE = {"security": 30, "database": 15, "architecture": 15, "hygiene": 10, "performance": 15, "tests": 15}
GRADES = ((90, "A"), (75, "B"), (60, "C"), (40, "D"), (0, "E"))
MAX_HISTORY_ENTRIES = 500
MAX_HISTORY_BYTES = 2 * 1024 * 1024


def dimension_of(finding: dict) -> str:
    if finding["rule"] == "NO_TESTS_DETECTED":
        return "tests"
    category = finding["category"]
    if category == "performance":
        return "performance"
    if category == "security":
        return "security"
    if finding["source"] == "db_guard":
        return "database"
    if category == "quality" and finding["source"] == "architecture" and finding["rule"] not in (
            "MISSING_JS_LOCKFILE", "CONFLICTING_JS_LOCKFILES", "PACKAGE_MANAGER_LOCK_MISMATCH"):
        return "hygiene"
    return "hygiene" if category == "quality" else "architecture"


def grade(score: int) -> str:
    return next(letter for floor, letter in GRADES if score >= floor)


def _tests_score(code_files: int, test_files: int) -> int:
    if test_files == 0:
        return 30
    ratio = test_files / max(1, code_files - test_files)
    return 100 if ratio >= 0.20 else 85 if ratio >= 0.10 else 70 if ratio >= 0.05 else 55


def _unscored_reason(languages: dict) -> str | None:
    """A score over code the rules cannot read would look like a clean result."""
    limited = sum(languages["limited"].values())
    if limited > languages["analyzed_files"]:
        return "MOSTLY_UNSUPPORTED_LANGUAGES"
    return None if languages["analyzed_files"] else "NO_CODE_FOUND"


def compute_health(report: dict) -> dict:
    """Score a project-audit report; test-source findings are listed but not scored."""
    findings = {item["id"]: item for item in report["assessment"].get("findings", [])}
    for item in report.get("workspace", {}).get("findings", []):
        findings.setdefault(item["id"], item)
    penalties = {name: 0 for name in DIMENSIONS}
    counted = {name: 0 for name in DIMENSIONS}
    repeats: dict[tuple[str, str], int] = {}
    for item in findings.values():
        if item.get("context") == "test_source":
            continue
        name = dimension_of(item)
        key = (name, item["rule"])
        repeats[key] = repeats.get(key, 0) + 1
        counted[name] += 1
        if repeats[key] <= REPEAT_CAP or item["severity"] in ("critical", "high"):
            penalties[name] += WEIGHTS[item["severity"]]
    quality = report["assessment"]["coverage"].get("quality", {})
    unscored = _unscored_reason(report["assessment"]["coverage"]["languages"])
    has_database = report.get("dimensions", {}).get("database") != "NOT_DETECTED"
    dimensions = {}
    for name in DIMENSIONS:
        applicable = name != "database" or has_database or counted[name] > 0
        if name == "tests":
            applicable = quality.get("code_files", 0) > 0
            score = _tests_score(quality.get("code_files", 0), quality.get("test_files", 0))
        else:
            score = max(0, 100 - penalties[name])
        scored = applicable and not unscored
        dimensions[name] = {"score": score if scored else None,
                            "grade": grade(score) if scored else None,
                            "findings": counted[name], "applicable": applicable}
    weight = sum(SHARE[name] for name in DIMENSIONS if dimensions[name]["applicable"])
    overall = None if unscored else round(
        sum(dimensions[name]["score"] * SHARE[name]
            for name in DIMENSIONS if dimensions[name]["applicable"]) / weight)
    # One unresolved critical item is not averaged away by tidy code elsewhere.
    if overall is not None and any(
            item["severity"] == "critical" and item.get("context") != "test_source" for item in findings.values()):
        overall = min(overall, 59)
    provisional = report["coverage_summary"]["effective_status"] == "INCOMPLETE"
    return {
        "schema_version": 1, "overall": overall, "grade": None if unscored else grade(overall),
        "provisional": provisional, "unscored_reason": unscored,
        "dimensions": dimensions,
        "method": {"weights": WEIGHTS, "repeat_cap": REPEAT_CAP, "share_percent": SHARE,
                   "tests": "Ratio of test files to other source files; coverage is not measured.",
                   "critical_cap": 59},
        "note": "Derived from static indicators of this audit only; comparable across audits of the same "
                "project with the same rules. Not a certification.",
    }


def _head(root: Path) -> str | None:
    try:
        head = read_source(root, ".git/HEAD", 1024).decode("ascii").strip()
        if head.startswith("ref: "):
            head = read_source(root, ".git/" + head[5:].strip(), 1024).decode("ascii").strip()
        return head if len(head) in (40, 64) and all(c in "0123456789abcdef" for c in head) else None
    except (OSError, ValueError, UnicodeDecodeError):
        return None


def record_history(history_path: Path, root: Path, health: dict) -> dict:
    """Append this score to a history file and return the change since the last entry."""
    entries: list = []
    if history_path.exists():
        if history_path.is_symlink() or history_path.stat().st_size > MAX_HISTORY_BYTES:
            raise ValueError("History file is a symlink or too large")
        document = json.loads(history_path.read_text(encoding="utf-8"))
        if (not isinstance(document, dict) or document.get("kind") != "hybrid.health-history.v1"
                or not isinstance(document.get("entries"), list)):
            raise ValueError("Not a Hybrid health history file")
        entries = document["entries"]
    previous = entries[-1] if entries else None
    entry = {
        "recorded_at": dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat(),
        "commit": _head(root), "overall": health["overall"], "grade": health["grade"],
        "provisional": health["provisional"],
        "dimensions": {name: data["score"] for name, data in health["dimensions"].items()},
    }
    entries = (entries + [entry])[-MAX_HISTORY_ENTRIES:]
    history_path.parent.mkdir(parents=True, exist_ok=True)
    temporary = history_path.with_name(history_path.name + ".tmp")
    temporary.write_text(json.dumps({"schema_version": 1, "kind": "hybrid.health-history.v1",
                                     "entries": entries}, indent=2) + "\n", encoding="utf-8")
    temporary.replace(history_path)
    change = None
    if isinstance(previous, dict) and isinstance(previous.get("dimensions"), dict):
        change = {
            "since": previous.get("recorded_at"), "previous_commit": previous.get("commit"),
            "overall": entry["overall"] - previous["overall"]
                       if type(entry["overall"]) is int and type(previous.get("overall")) is int else None,
            "dimensions": {name: (score - previous["dimensions"][name]
                                  if type(score) is int and type(previous["dimensions"].get(name)) is int else None)
                           for name, score in entry["dimensions"].items()},
        }
    return {"entries": len(entries), "change": change}
