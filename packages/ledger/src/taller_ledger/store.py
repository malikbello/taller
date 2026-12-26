"""Content hashing and a content-addressed object store."""

from __future__ import annotations

import hashlib
import os
import re
import stat
import unicodedata
import uuid
from contextlib import contextmanager
from typing import TYPE_CHECKING, NewType

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

Digest = NewType("Digest", str)

_DIGEST = re.compile(r"sha256:[0-9a-f]{64}")
_CHUNK = 1024 * 1024


class CorruptObjectError(ValueError):
    """A stored object no longer matches its digest."""


class MissingObjectError(KeyError):
    """The store holds no object with this digest."""


def hash_file(path: Path) -> Digest:
    """Return the SHA-256 digest of a file, reading it in chunks."""
    with path.open("rb") as stream:
        return Digest("sha256:" + hashlib.file_digest(stream, "sha256").hexdigest())


def hash_tree(directory: Path) -> Digest:
    """Return one digest covering the names, sizes and content of all files.

    Raise NotADirectoryError if the path is not a directory, and ValueError if
    there is a symbolic link or junction anywhere inside it, or a name that
    contains a line feed or carriage return or is not valid Unicode.
    """
    if not directory.is_dir():
        msg = f"not a directory: {directory}"
        raise NotADirectoryError(msg)
    rows: list[tuple[bytes, bytes]] = []
    for path in _files(directory):
        relative = path.relative_to(directory).as_posix()
        name = unicodedata.normalize("NFC", relative).encode()
        prefix = f"{hash_file(path)} {path.stat().st_size} ".encode()
        rows.append((name, prefix + name + b"\n"))
    manifest = b"".join(line for _, line in sorted(rows))
    return Digest("sha256:" + hashlib.sha256(manifest).hexdigest())


def _is_junction(entry: Path) -> bool:
    """Tell whether the entry is a Windows directory junction."""
    # Names missing on other platforms get defaults that never match a tag.
    tag = getattr(entry.lstat(), "st_reparse_tag", -1)
    return bool(tag == getattr(stat, "IO_REPARSE_TAG_MOUNT_POINT", -2))


def _files(directory: Path) -> Iterator[Path]:
    for entry in directory.iterdir():
        if "\n" in entry.name or "\r" in entry.name:
            msg = f"name could forge a manifest line: {entry!r}"
            raise ValueError(msg)
        if entry.is_symlink() or _is_junction(entry):
            msg = f"symbolic link in tree: {entry}"
            raise ValueError(msg)
        if entry.is_dir():
            yield from _files(entry)
        else:
            yield entry


@contextmanager
def _temporary(directory: Path) -> Iterator[Path]:
    """Yield an unused path in the directory and remove whatever is left there."""
    path = directory / f".{uuid.uuid4().hex}.tmp"
    try:
        yield path
    finally:
        path.unlink(missing_ok=True)


def _copy(source: Path, copy: Path) -> Digest:
    """Copy a file to a new path, flush it to disk and return its digest."""
    hasher = hashlib.sha256()
    with source.open("rb") as reader, copy.open("xb") as writer:
        while chunk := reader.read(_CHUNK):
            hasher.update(chunk)
            writer.write(chunk)
        writer.flush()
        os.fsync(writer.fileno())
    return Digest("sha256:" + hasher.hexdigest())


class ObjectStore:
    """Files stored under the digest of their content."""

    def __init__(self, root: Path) -> None:
        """Use the store at this root, which is created on the first put."""
        self._objects = root / "objects"
        self._tmp = root / "tmp"

    def _path(self, digest: Digest) -> Path:
        if not _DIGEST.fullmatch(digest):
            msg = f"malformed digest: {digest!r}"
            raise ValueError(msg)
        name = digest.removeprefix("sha256:")
        return self._objects / name[:2] / name[2:]

    def put(self, path: Path, *, expected: Digest | None = None) -> Digest:
        """Store a copy of the file and return its digest.

        Raise ValueError, and store nothing, if the content does not have the
        expected digest.
        """
        self._tmp.mkdir(parents=True, exist_ok=True)
        with _temporary(self._tmp) as copy:
            digest = _copy(path, copy)
            if expected not in (None, digest):
                msg = f"file changed while it was being stored: {path}"
                raise ValueError(msg)
            target = self._path(digest)
            if not target.is_file():
                target.parent.mkdir(parents=True, exist_ok=True)
                try:
                    copy.replace(target)
                except PermissionError:
                    # Windows: another caller published it and it is now open.
                    if not target.is_file():
                        raise
        return digest

    def has(self, digest: Digest) -> bool:
        """Tell whether the store holds this object."""
        return self._path(digest).is_file()

    def get(self, digest: Digest, target: Path) -> None:
        """Write the object to the target path after checking its content.

        Raise MissingObjectError for an unknown digest and CorruptObjectError,
        leaving the target untouched, if the stored content has changed.
        """
        source = self._path(digest)
        if not source.is_file():
            raise MissingObjectError(digest)
        with _temporary(target.parent) as copy:
            if _copy(source, copy) != digest:
                msg = f"corrupt object: {digest}"
                raise CorruptObjectError(msg)
            copy.replace(target)

    def check(self, digest: Digest) -> int:
        """Check the object's content where it is and return its size in bytes.

        Raise MissingObjectError for an unknown digest and CorruptObjectError if
        the stored content has changed.
        """
        source = self._path(digest)
        if not source.is_file():
            raise MissingObjectError(digest)
        if hash_file(source) != digest:
            msg = f"corrupt object: {digest}"
            raise CorruptObjectError(msg)
        return source.stat().st_size

    def verify(self) -> list[Digest]:
        """Re-hash every object and return the corrupt ones in sorted order."""
        corrupt: list[Digest] = []
        for path in self._objects.glob("??/*"):
            digest = Digest(f"sha256:{path.parent.name}{path.name}")
            is_object = _DIGEST.fullmatch(digest) and path.is_file()
            if is_object and hash_file(path) != digest:
                corrupt.append(digest)
        return sorted(corrupt)
