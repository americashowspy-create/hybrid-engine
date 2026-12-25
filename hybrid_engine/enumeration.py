"""Resource-bounded, deterministic tree inventory shared by offline scanners."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from .source_io import MAX_RELATIVE_PATH_CHARS, is_link_entry, scan_directory

MAX_ENTRIES = 20000
MAX_DIRECTORIES = 1000
MAX_DEPTH = 64


@dataclass
class Enumeration:
    files: list[str] = field(default_factory=list)
    entries_examined: int = 0
    directories_examined: int = 0
    ignored_directories: int = 0
    symlinks_excluded: int = 0
    special_files_excluded: int = 0
    errors: int = 0
    path_length_excluded: int = 0
    unsafe_names_excluded: int = 0
    discarded_entries: int = 0
    reasons: list[str] = field(default_factory=list)

    @property
    def truncated(self) -> bool:
        return bool(self.reasons)

    def coverage(self) -> dict:
        return {name: value for name, value in vars(self).items() if name != 'files'} | {
            'truncated': self.truncated, 'regular_files_enumerated': len(self.files),
            'limits': {'entries': MAX_ENTRIES, 'directories': MAX_DIRECTORIES, 'depth': MAX_DEPTH,
                       'path_characters': MAX_RELATIVE_PATH_CHARS},
            'unexamined_entries': None if self.truncated or self.errors else 0,
        }


def _unsafe_name(name: str) -> bool:
    """Control characters, a backslash or a colon: valid on some systems, refused in report paths."""
    return '\\' in name or ':' in name or any(ord(character) < 32 or ord(character) == 127 for character in name)


def enumerate_tree(root: Path, skip_dirs: set | frozenset) -> Enumeration:
    """Do not sort an unbounded directory or count the tree after exhaustion.

    A directory that consumes the remaining budget is discarded in its entirety:
    partial directory iteration is not stable across filesystems. Exact-budget
    exhaustion is conservatively incomplete without requesting another entry.
    """
    result = Enumeration()
    pending = [('', 0)]
    while pending:
        if result.directories_examined >= MAX_DIRECTORIES:
            result.reasons.append('directory_budget')
            break
        relative, depth = pending.pop()
        if depth > MAX_DEPTH:
            if 'depth_budget' not in result.reasons:
                result.reasons.append('depth_budget')
            continue
        result.directories_examined += 1
        entries = []
        try:
            with scan_directory(root, relative) as iterator:
                for entry in iterator:
                    result.entries_examined += 1
                    entries.append(entry)
                    if result.entries_examined >= MAX_ENTRIES:
                        result.discarded_entries += len(entries)
                        result.reasons.append('entry_budget')
                        return result
                # Classify before the directory is closed: DirEntry.stat may need it.
                children = []
                for entry in sorted(entries, key=lambda e: e.name):
                    path = f'{relative}/{entry.name}' if relative else entry.name
                    if len(path) > MAX_RELATIVE_PATH_CHARS:
                        result.errors += 1
                        result.path_length_excluded += 1
                        continue
                    if _unsafe_name(entry.name):
                        # A report path may not hold these. Leaving the entry out, and saying so,
                        # is better than one odd file name stopping the whole audit.
                        result.errors += 1
                        result.unsafe_names_excluded += 1
                        continue
                    try:
                        path.encode('utf-8')  # Surrogate-escaped filenames cannot enter UTF-8 reports.
                        if is_link_entry(entry):
                            result.symlinks_excluded += 1
                        elif entry.is_dir(follow_symlinks=False):
                            if entry.name in skip_dirs:
                                result.ignored_directories += 1
                            else:
                                children.append((path, depth + 1))
                        elif entry.is_file(follow_symlinks=False):
                            result.files.append(path)
                        else:
                            result.special_files_excluded += 1
                    except (OSError, UnicodeError):
                        result.errors += 1
                pending.extend(reversed(children))
        except OSError:
            result.errors += 1
    return result
