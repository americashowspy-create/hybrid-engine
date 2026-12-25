"""Offline check for private environment files exposed to version control.

A private ``.env`` file that Git does not track is never opened: only its name,
the project's ``.gitignore`` rules and the paths recorded in the Git index are
read. A ``.env`` file that Git **does** track is already part of the repository,
so its variable *names* are read to grade the alert. Values are dropped as each
line is split: they are never stored, compared, counted or reported.
No ``git`` process is executed.
"""
from __future__ import annotations

import fnmatch
from pathlib import Path, PurePosixPath
import re

from .source_io import read_source

TEMPLATE_SUFFIXES = (".example", ".sample", ".template", ".dist", ".defaults")
MAX_INDEX_BYTES = 64 * 1024 * 1024
MAX_IGNORE_BYTES = 256 * 1024
MAX_ENV_FILES = 200
MAX_ENV_BYTES = 64 * 1024
# Frameworks copy variables with these prefixes into the browser bundle: public by design.
PUBLIC_PREFIXES = ("VITE_", "NEXT_PUBLIC_", "PUBLIC_", "REACT_APP_", "EXPO_PUBLIC_",
                   "NUXT_PUBLIC_", "GATSBY_", "VUE_APP_")
# A public prefix on a name like these is a problem of its own, never a reason to relax.
PRIVILEGED_NAME = re.compile(r"SERVICE_ROLE|SECRET|PRIVATE|PASSWORD|PASSWD|DATABASE_URL|DB_URL")
ENV_NAME = re.compile(rb"[A-Za-z_][A-Za-z0-9_]{0,127}")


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


def tracked_env_names(root: Path, relative: str) -> list[str] | None:
    """Variable names of an env file that Git tracks, or None when its shape is unknown.

    Only the text before each ``=`` is kept. An unreadable file, or any line that is
    not a plain ``NAME=value`` assignment, gives None: the caller then stays strict.
    """
    try:
        raw = read_source(root, relative, MAX_ENV_BYTES)
    except (OSError, ValueError):
        return None
    names = []
    for line in raw.split(b"\n"):
        line = line.strip()
        if not line or line.startswith(b"#"):
            continue
        if line.startswith(b"export "):
            line = line[7:].lstrip()
        name, separator, _ = line.partition(b"=")
        name = name.strip()
        if not separator or not ENV_NAME.fullmatch(name):
            return None
        names.append(name.decode("ascii"))
    return names


def only_public_names(names: list[str] | None) -> bool:
    """True when every variable is one a framework sends to the browser anyway."""
    return names is not None and all(
        name.upper().startswith(PUBLIC_PREFIXES) and not PRIVILEGED_NAME.search(name.upper())
        for name in names)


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
    tracked_files = public_only_files = 0
    for rel in candidates[:MAX_ENV_FILES]:
        directory = PurePosixPath(rel).parent.as_posix()
        if tracked is not None and tracked(rel):
            tracked_files += 1
            if only_public_names(tracked_env_names(root, rel)):
                public_only_files += 1
                located[("ENV_FILE_TRACKED_PUBLIC", directory)] = None
            else:
                located[("ENV_FILE_TRACKED", directory)] = None
        elif not _ignored(root, rel, cache):
            located[("ENV_FILE_NOT_IGNORED", directory)] = None
    findings = []
    for rule, directory in sorted(located):
        if rule == "ENV_FILE_TRACKED_PUBLIC" and ("ENV_FILE_TRACKED", directory) in located:
            continue  # One alert per directory: the stricter one.
        if rule == "ENV_FILE_TRACKED":
            findings.append({
                "rule": rule, "severity": "critical", "path": directory, "line": 1,
                "message": ("A private environment file in this directory is recorded in the Git index and holds "
                            "at least one variable without a public browser prefix, or could not be parsed. "
                            "Its values may be in the repository history; only variable names were read."),
            })
        elif rule == "ENV_FILE_TRACKED_PUBLIC":
            findings.append({
                "rule": rule, "severity": "medium", "path": directory, "line": 1,
                "message": ("An environment file in this directory is recorded in the Git index and holds only "
                            "variables with a public browser prefix. Those values reach every visitor anyway; "
                            "confirm none is secret. Only variable names were read, never values."),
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
        "tracked_files": tracked_files,
        "tracked_files_with_public_names_only": public_only_files,
        "values_read": False,
        "truncated": truncated,
        "findings": findings,
    }
