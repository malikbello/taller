"""Command line for the ledger: add, show, list and get."""

from __future__ import annotations

import argparse
import io
import sys
from pathlib import Path
from typing import TYPE_CHECKING

from taller_ledger.records import Artifact, Content, RecordStore
from taller_ledger.store import Digest, MissingObjectError, ObjectStore, hash_file

if TYPE_CHECKING:
    from collections.abc import Sequence


def _parser() -> argparse.ArgumentParser:
    """Build the parser for every command."""
    parser = argparse.ArgumentParser(prog="taller-ledger", allow_abbrev=False)
    parser.add_argument("--ledger", type=Path, default=Path(".ledger"), metavar="DIR")
    commands = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")

    add = commands.add_parser("add", help="store a file as an artifact", allow_abbrev=False)
    add.add_argument("file", type=Path)
    add.add_argument("--type", required=True)
    add.add_argument("--name", required=True)
    add.add_argument("--version", required=True)
    add.add_argument("--licence", required=True)
    add.add_argument("--media-type", required=True)
    add.add_argument("--supersedes", action="append", default=[], metavar="ID")

    show = commands.add_parser("show", help="print a record", allow_abbrev=False)
    show.add_argument("id")

    listing = commands.add_parser("list", help="list artifacts", allow_abbrev=False)
    listing.add_argument("--name")

    get = commands.add_parser("get", help="write the content of an artifact", allow_abbrev=False)
    get.add_argument("id")
    get.add_argument("file", type=Path)
    return parser


def _utf8_streams() -> None:
    """Write UTF-8 with line feeds on any console."""
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(encoding="utf-8", newline="\n")


def _one_line(message: str) -> str:
    """Join the lines of a message so that it fits on one line."""
    return " ".join(message.splitlines()) or "unknown error"


def _describe(error: Exception) -> str:
    """Return a readable one-line message for an error."""
    if isinstance(error, MissingObjectError):
        digest = str(error.args[0]) if error.args else "unknown"
        return f"no record or content is stored under {digest}"
    return _one_line(str(error) or type(error).__name__)


def _plain_text(text: str) -> str:
    """Write each character that is not printable as an escape."""
    return "".join(
        char if char.isprintable() else char.encode("unicode_escape").decode("ascii")
        for char in text
    )


def _add(ledger: Path, args: argparse.Namespace) -> Digest:
    """Store the content and the record of a new artifact and return the record ID."""
    path: Path = args.file
    digest = hash_file(path)
    record = Artifact(
        type=args.type,
        name=args.name,
        version=args.version,
        content=Content(digest=digest, size=path.stat().st_size, media_type=args.media_type),
        licence=args.licence,
        supersedes=tuple(args.supersedes),
    )
    records = RecordStore(ledger / "records")
    records.check(record)
    if ObjectStore(ledger).put(path) != digest:
        msg = "the file changed while it was being added"
        raise ValueError(msg)
    return records.add(record)


def _show(ledger: Path, digest: Digest) -> str:
    """Check a record and return its stored text."""
    RecordStore(ledger / "records").load(digest)
    name = digest.removeprefix("sha256:")
    stored = ledger / "records" / name[:2] / f"{name[2:]}.json"
    return stored.read_bytes().decode("utf-8")


def _list(ledger: Path, wanted: str | None) -> str:
    """Return one line for each artifact, sorted by name, version and ID."""
    records = RecordStore(ledger / "records")
    rows: list[tuple[str, str, str, str]] = []
    for digest in records.ids():
        record = records.load(digest)
        if isinstance(record, Artifact) and wanted in (None, record.name):
            rows.append((record.name, record.version, digest, record.type))
    return "".join(
        f"{digest}\t{kind}\t{name}\t{_plain_text(version)}\n"
        for name, version, digest, kind in sorted(rows)
    )


def _get(ledger: Path, digest: Digest, target: Path) -> None:
    """Write the content of an artifact to the target path."""
    record = RecordStore(ledger / "records").load(digest)
    content = record.content.digest if isinstance(record, Artifact) else None
    if content is None:
        msg = f"{digest} is not an artifact"
        raise ValueError(msg)
    ObjectStore(ledger).get(content, target)


def _run(args: argparse.Namespace) -> str:
    """Run the chosen command and return the text to print."""
    ledger: Path = args.ledger
    if args.command == "add":
        return f"{_add(ledger, args)}\n"
    if args.command == "show":
        return f"{_show(ledger, Digest(args.id))}\n"
    if args.command == "list":
        return _list(ledger, args.name)
    _get(ledger, Digest(args.id), args.file)
    return ""


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command line and return the exit code."""
    _utf8_streams()
    try:
        args = _parser().parse_args(argv)
    except SystemExit as stop:
        return stop.code if isinstance(stop.code, int) else 2
    try:
        output = _run(args)
    except (OSError, ValueError, MissingObjectError) as error:
        sys.stderr.write(f"error: {_describe(error)}\n")
        return 1
    sys.stdout.write(output)
    return 0
