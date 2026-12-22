"""Offline check for private environment files exposed to version control.

The contents of a private ``.env`` file are never opened. Only its name, the
project's ``.gitignore`` rules and the paths recorded in the Git index are read.
No ``git`` process is executed.
"""
from __future__ import annotations

import fnmatch
from pathlib import Path, PurePosixPath

from .source_io import read_source

TEMPLATE_SUFFIXES = (".example", ".sample", ".template", ".dist", ".defaults")
MAX_INDEX_BYTES = 64 * 1024 * 1024
MAX_IGNORE_BYTES = 256 * 1024
MAX_ENV_FILES = 200


def is_private_env(name: str) -> bool:
    """A real environment file, as opposed to a committed template."""
    return name.startswith(".env") and not name.lower().endswith(TEMPLATE_SUFFIXES)


def _index_paths_lookup(root: Path):
    """Return a membership test for index paths, or None when unknown.

    Index versions 2 and 3 store each path verbatim, preceded by a 16-bit flag
    word whose low 12 bits hold the path length. Version 4 compresses paths and
    is reported as unknown instead of guessed.
    """
    try:
        raw = read_source(root, ".git/index", MAX_INDEX_BYTES)
    except (OSError, ValueError):
        return None
    if len(raw) < 12 or raw[:4] != b"DIRC" or int.from_bytes(raw[4:8], "big") not in (2, 3):
        return None

    def tracked(relative: str) -> bool:
        needle = relative.encode("utf-8", "surrogateescape")
        length = min(len(needle), 0xFFF)
        start = 12
        while True:
            position = raw.find(needle + b"\x00", start)
            if position < 0:
                return False
            for back in (2, 4):  # Version 3 may add a second flag word.
                if position >= back and int.from_bytes(raw[position - back:position - back + 2], "big") & 0xFFF == length:
                    return True
            start = position + 1

    return tracked


def _ignore_rules(root: Path, directory: str) -> list[tuple[bool, str]]:
    relative = f"{directory}/.gitignore" if directory else ".gitignore"
    try:
        text = read_source(root, relative, MAX_IGNORE_BYTES).decode("utf-8")
    except (OSError, ValueError, UnicodeDecodeError):
        return []
    rules = []
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        negated = line.startswith("!")
        rules.append((negated, line[1:] if negated else line))
    return rules


def _matches(pattern: str, relative_to_rule_dir: str) -> bool:
    name = PurePosixPath(relative_to_rule_dir).name
    pattern = pattern.rstrip("/")
    anchored = pattern.startswith("/")
    pattern = pattern.lstrip("/")
    while pattern.startswith("**/"):
        pattern, anchored = pattern[3:], False
    if "/" in pattern or anchored:
        return fnmatch.fnmatchcase(relative_to_rule_dir, pattern)
    return fnmatch.fnmatchcase(name, pattern)


def _ignored(root: Path, relative: str, cache: dict) -> bool:
    """Approximate Git: the last matching rule wins; nearer files override."""
    parts = PurePosixPath(relative).parts
    verdict = False
    for depth in range(len(parts)):
        directory = "/".join(parts[:depth])
        if directory not in cache:
            cache[directory] = _ignore_rules(root, directory)
        local = "/".join(parts[depth:])
        for negated, pattern in cache[directory]:
            if _matches(pattern, local):
                verdict = not negated
    return verdict


def scan_env_exposure(root: Path, files: list[str]) -> dict:
    """Report private env files that Git tracks or that no ignore rule covers."""
    candidates = [rel for rel in files if is_private_env(PurePosixPath(rel).name)]
    truncated = len(candidates) > MAX_ENV_FILES
    tracked = _index_paths_lookup(root)
    cache: dict = {}
    # Report the containing directory, never the file name: private file names
    # stay out of reports unless the user opts in to a path manifest.
    located: dict[tuple[str, str], None] = {}
    for rel in candidates[:MAX_ENV_FILES]:
        directory = PurePosixPath(rel).parent.as_posix()
        if tracked is not None and tracked(rel):
            located[("ENV_FILE_TRACKED", directory)] = None
        elif not _ignored(root, rel, cache):
            located[("ENV_FILE_NOT_IGNORED", directory)] = None
    findings = []
    for rule, directory in sorted(located):
        if rule == "ENV_FILE_TRACKED":
            findings.append({
                "rule": rule, "severity": "critical", "path": directory, "line": 1,
                "message": ("A private environment file in this directory is recorded in the Git index. "
                            "Its values may be in the repository history; the file itself was not opened."),
            })
        else:
            findings.append({
                "rule": rule, "severity": "high", "path": directory, "line": 1,
                "message": ("A private environment file in this directory is not covered by a .gitignore "
                            "rule and could be committed by accident; the file itself was not opened."),
            })
    return {
        "private_env_files": len(candidates),
        "git_index": "READ" if tracked is not None else "NOT_AVAILABLE",
        "truncated": truncated,
        "findings": findings,
    }
