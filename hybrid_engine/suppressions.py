"""Project-owned, justified exceptions for reviewed false positives.

A target may keep ``.hybrid-ignore.json`` at its root:

    {"schema_version": 1, "ignore": [
        {"rule": "SUPABASE_SECRET", "path": "tests/**",
         "reason": "Synthetic fixtures; no real credential."}]}

Matching findings are moved to a separate ``suppressed`` list and stay counted
in every report. A suppression never deletes evidence, and an entry without a
written reason is rejected and reported instead of applied.
"""
from __future__ import annotations

import fnmatch
import json
import re
from pathlib import Path

from .source_io import read_source

IGNORE_FILE = ".hybrid-ignore.json"
MAX_IGNORE_BYTES = 64 * 1024
MAX_ENTRIES = 200
MIN_REASON_CHARS = 10
MAX_REASON_CHARS = 300
RULE = re.compile(r"[A-Z][A-Z0-9_]{0,79}|\*")


def _path_matches(pattern: str, path: str) -> bool:
    if pattern.endswith("/**"):
        return path.startswith(pattern[:-2])
    return fnmatch.fnmatchcase(path, pattern)


def load_suppressions(root: Path, *, reader=None) -> dict:
    """Read and validate the ignore file; invalid entries are counted, not applied."""
    reader = reader or read_source
    state = {"file": IGNORE_FILE, "status": "NOT_PRESENT", "entries": [], "invalid_entries": 0}
    try:
        raw = reader(root, IGNORE_FILE, MAX_IGNORE_BYTES)
    except FileNotFoundError:
        return state
    except (OSError, ValueError):
        state["status"] = "UNREADABLE"
        return state
    try:
        document = json.loads(raw.decode("utf-8"))
        entries = document["ignore"]
        if document.get("schema_version") != 1 or not isinstance(entries, list):
            raise ValueError("unsupported ignore file")
    except (ValueError, KeyError, TypeError, UnicodeDecodeError):
        state["status"] = "INVALID"
        return state
    state["status"] = "LOADED"
    for entry in entries[:MAX_ENTRIES]:
        rule = entry.get("rule") if isinstance(entry, dict) else None
        path = entry.get("path") if isinstance(entry, dict) else None
        reason = entry.get("reason") if isinstance(entry, dict) else None
        line = entry.get("line") if isinstance(entry, dict) else None
        valid = (isinstance(rule, str) and RULE.fullmatch(rule)
                 and isinstance(path, str) and 0 < len(path) <= 1024
                 and not path.startswith("/") and ".." not in path.split("/")
                 and isinstance(reason, str)
                 and MIN_REASON_CHARS <= len(reason.strip()) <= MAX_REASON_CHARS
                 and (line is None or (type(line) is int and line >= 1)))
        # A blanket "every rule, every file" entry would silence the whole audit.
        if valid and rule == "*" and path.strip("*/") == "":
            valid = False
        if not valid:
            state["invalid_entries"] += 1
            continue
        state["entries"].append({"rule": rule, "path": path, "line": line,
                                 "reason": " ".join(reason.split())})
    state["invalid_entries"] += max(0, len(entries) - MAX_ENTRIES)
    return state


def apply_suppressions(findings: list[dict], state: dict) -> tuple[list[dict], list[dict]]:
    """Split findings into kept and suppressed; the ignore file itself is never hidden."""
    kept, suppressed = [], []
    for item in findings:
        entry = next((e for e in state["entries"]
                      if e["rule"] in ("*", item["rule"])
                      and _path_matches(e["path"], item["path"])
                      and (e["line"] is None or e["line"] == item["line"])), None)
        if entry is None:
            kept.append(item)
        else:
            suppressed.append({
                "id": item["id"], "rule": item["rule"], "severity": item["severity"],
                "path": item["path"], "line": item["line"], "reason": entry["reason"],
            })
    return kept, suppressed
