"""Bounded source reads; reject special files and symlinked path components.

Two ways to read beneath a trusted root:

* **Descriptor-relative** (Linux, macOS, WSL): every directory is opened without
  following links and the next component is opened relative to it, so a link
  swapped in between the inventory and the read is refused by the kernel.
* **Portable** (native Windows, which has neither no-follow opens nor directory
  descriptors): every component is checked with ``lstat`` before the read and
  again after it. That is a check around the use, not a held descriptor: it
  refuses links and junctions that exist, and a swap made while the read is in
  progress unless it is undone before the second check.
"""
from __future__ import annotations

import contextlib
import os
import stat
from pathlib import Path

MAX_RELATIVE_PATH_CHARS = 1024
# Windows reparse tags with this bit stand for another path: symbolic links and junctions.
NAME_SURROGATE = 0x20000000


def safe_reads_available() -> bool:
    """True where no-follow opens and directory descriptors exist (not on native Windows)."""
    return hasattr(os, 'O_NOFOLLOW') and os.open in os.supports_dir_fd


def is_link(metadata: os.stat_result) -> bool:
    """A symbolic link or, on Windows, a junction or other reparse point naming another path."""
    return stat.S_ISLNK(metadata.st_mode) or bool(getattr(metadata, 'st_reparse_tag', 0) & NAME_SURROGATE)


def is_link_entry(entry: os.DirEntry) -> bool:
    """Like DirEntry.is_symlink, but a Windows junction also counts: it is a directory that leads elsewhere."""
    if entry.is_symlink():
        return True
    return os.name == 'nt' and is_link(entry.stat(follow_symlinks=False))


def _portable_path(root: Path, parts: tuple, *, directory: bool) -> tuple[str, os.stat_result]:
    """Walk the components with lstat: none may be a link, all but a file leaf must be directories."""
    current = os.fspath(root)
    metadata = os.lstat(current)
    if is_link(metadata) or not stat.S_ISDIR(metadata.st_mode):
        raise OSError('Root is not a plain directory')
    for index, part in enumerate(parts):
        # A colon would select a drive or an alternate data stream on Windows, and a separator
        # would restart the path at the drive root ("/x" is rooted there, yet not absolute).
        if part in ('', '.', '..') or any(character in part for character in ':/\\'):
            raise OSError('Unsupported path component')
        current = os.path.join(current, part)
        metadata = os.lstat(current)
        if is_link(metadata):
            raise OSError('Path component is a link')
        if (directory or index < len(parts) - 1) and not stat.S_ISDIR(metadata.st_mode):
            raise OSError('Path component is not a directory')
    return current, metadata


def _same_file(first: os.stat_result, second: os.stat_result) -> bool:
    return ((first.st_ino, first.st_dev, first.st_size, first.st_mtime_ns)
            == (second.st_ino, second.st_dev, second.st_size, second.st_mtime_ns))


def _read_portable(root: Path, parts: tuple, limit: int) -> bytes:
    path, before = _portable_path(root, parts, directory=False)
    if not stat.S_ISREG(before.st_mode) or before.st_size > limit:
        raise OSError("Source is not a bounded regular file")
    with open(path, "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise OSError("Source is not a bounded regular file")
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise OSError("Source grew beyond the byte limit")
    # Same lstat-based walk again: what was read must still be the plain file that was checked.
    if not _same_file(before, _portable_path(root, parts, directory=False)[1]):
        raise OSError("Source changed while it was being read")
    return data


def read_source(root: Path, relative: str, limit: int) -> bytes:
    """Open beneath a trusted root with descriptor-relative, no-follow reads.

    Directory descriptors prevent symlink replacement between inventory and read.
    Nonblocking open prevents a substituted FIFO from hanging the scanner.
    """
    parts = Path(relative).parts
    if not parts or Path(relative).is_absolute() or any(p in (".", "..") for p in parts):
        raise ValueError("Expected a relative source file")
    if not safe_reads_available():
        return _read_portable(root, parts, limit)
    directory = open_directory(root, '/'.join(parts[:-1]))
    try:
        descriptor = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                             dir_fd=directory)
        with os.fdopen(descriptor, "rb") as stream:
            metadata = os.fstat(stream.fileno())
            if not stat.S_ISREG(metadata.st_mode) or metadata.st_size > limit:
                raise OSError("Source is not a bounded regular file")
            data = stream.read(limit + 1)
            if len(data) > limit:
                raise OSError("Source grew beyond the byte limit")
            return data
    finally:
        os.close(directory)


def stat_size(root: Path, relative: str) -> int:
    """Size of a regular file beneath the root, without following symlinks or opening it."""
    parts = Path(relative).parts
    if not parts or Path(relative).is_absolute() or any(p in (".", "..") for p in parts):
        raise ValueError("Expected a relative source file")
    if not safe_reads_available():
        metadata = _portable_path(root, parts, directory=False)[1]
        if not stat.S_ISREG(metadata.st_mode):
            raise OSError("Not a regular file")
        return metadata.st_size
    directory = open_directory(root, '/'.join(parts[:-1]))
    try:
        metadata = os.stat(parts[-1], dir_fd=directory, follow_symlinks=False)
        if not stat.S_ISREG(metadata.st_mode):
            raise OSError("Not a regular file")
        return metadata.st_size
    finally:
        os.close(directory)


def open_directory(root: Path, relative: str = '') -> int:
    """Return an owned directory descriptor without following child symlinks."""
    parts = Path(relative).parts
    if Path(relative).is_absolute() or any(part == '..' for part in parts):
        raise ValueError('Expected relative directory')
    if not safe_reads_available():
        raise OSError('Safe descriptor-relative reads are unavailable on this platform')
    descriptor = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        for part in parts:
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=descriptor)
            os.close(descriptor)
            descriptor = child
        return descriptor
    except BaseException:
        os.close(descriptor)
        raise


@contextlib.contextmanager
def scan_directory(root: Path, relative: str = ''):
    """Yield an os.scandir iterator for a directory beneath the root, without following links."""
    if safe_reads_available():
        descriptor = open_directory(root, relative)
        try:
            with os.scandir(descriptor) as iterator:
                yield iterator
        finally:
            os.close(descriptor)
        return
    parts = Path(relative).parts
    if Path(relative).is_absolute() or any(part == '..' for part in parts):
        raise ValueError('Expected relative directory')
    with os.scandir(_portable_path(root, parts, directory=True)[0]) as iterator:
        yield iterator


class SourceReader:
    """Per-assessment bounded byte cache. Never persists source or exposes values."""

    def __init__(self, root: Path, max_cache_bytes: int = 8 * 1024 * 1024):
        self.root = root
        self.max_cache_bytes = max_cache_bytes
        self._cache = {}
        self.cached_bytes = 0
        self.physical_read_attempts = 0
        self.cache_hits = 0

    def __call__(self, root: Path, relative: str, limit: int) -> bytes:
        if root != self.root:
            raise ValueError('Source cache belongs to a different root')
        if relative in self._cache:
            self.cache_hits += 1
            data = self._cache[relative]
            if len(data) > limit:
                raise OSError('Cached source exceeds consumer byte limit')
            return data
        self.physical_read_attempts += 1
        data = read_source(root, relative, limit)
        if self.cached_bytes + len(data) <= self.max_cache_bytes:
            self._cache[relative] = data
            self.cached_bytes += len(data)
        return data

    def metrics(self) -> dict:
        return {'physical_read_attempts': self.physical_read_attempts, 'cache_hits': self.cache_hits,
                'cached_bytes': self.cached_bytes, 'cache_byte_limit': self.max_cache_bytes}
