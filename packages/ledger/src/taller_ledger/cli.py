"""Command line for the ledger."""

from __future__ import annotations

import argparse
import io
import re
import sys
from contextlib import suppress
from pathlib import Path
from typing import TYPE_CHECKING

from taller_ledger.records import Artifact, Content, RecordError, RecordStore, _canonical
from taller_ledger.store import MissingObjectError, ObjectStore, hash_file

if TYPE_CHECKING:
    from collections.abc import Sequence

# Characters that would break a line or a column of the list, or steer the console.
_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]")


def _parser() -> argparse.ArgumentParser:
    # Shortened options could change meaning when a new option is added.
    parser = argparse.ArgumentParser(prog="taller-ledger", description=__doc__, allow_abbrev=False)
    parser.add_argument(
        "--ledger",
        type=Path,
        default=Path(".ledger"),
        metavar="DIR",
        help="folder of the ledger (default: .ledger)",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    add = commands.add_parser(
        "add", help="store a file and its artifact record", allow_abbrev=False
    )
    add.add_argument("file", type=Path, metavar="FILE")
    for option in ("--type", "--name", "--version", "--licence", "--media-type"):
        add.add_argument(option, required=True)
    add.add_argument(
        "--supersedes",
        action="append",
        default=[],
        metavar="ID",
        help="artifact that this one replaces; can be given several times",
    )
    show = commands.add_parser("show", help="print a record as JSON", allow_abbrev=False)
    show.add_argument("id", metavar="ID")
    listing = commands.add_parser(
        "list", help="print one line for each artifact", allow_abbrev=False
    )
    listing.add_argument("--name", help="only artifacts with this name")
    get = commands.add_parser(
        "get", help="write the content of an artifact to a file", allow_abbrev=False
    )
    get.add_argument("id", metavar="ID")
    get.add_argument("file", type=Path, metavar="FILE")
    return parser


def _add(args: argparse.Namespace, objects: ObjectStore, records: RecordStore) -> str:
    digest = hash_file(args.file)
    size = args.file.stat().st_size
    artifact = Artifact(
        type=args.type,
        name=args.name,
        version=args.version,
        content=Content(digest=digest, size=size, media_type=args.media_type),
        licence=args.licence,
        supersedes=tuple(args.supersedes),
    )
    # Removing content after a refusal could take it from another caller, so the record is
    # checked first and the content is stored only once nothing is left to refuse.
    with records.adding(artifact) as key:
        objects.put(args.file, expected=digest)
    return f"{key}\n"


def _list(records: RecordStore, wanted: str | None) -> str:
    found = []
    for key in records.ids():
        record = records.load(key)
        if isinstance(record, Artifact) and wanted in (None, record.name):
            found.append((record.name, record.version, key, record.type))
    return "".join(
        f"{key}\t{kind}\t{name}\t{_CONTROL.sub(_escape, version)}\n"
        for name, version, key, kind in sorted(found)
    )


def _escape(match: re.Match[str]) -> str:
    return match[0].encode("unicode_escape").decode()


def _get(args: argparse.Namespace, objects: ObjectStore, records: RecordStore) -> str:
    record = records.load(args.id)
    if not isinstance(record, Artifact):
        raise RecordError(f"not an artifact: {args.id}")
    objects.get(record.content.digest, args.file)
    return ""


def _run(args: argparse.Namespace) -> str:
    """Run one command and return what it prints."""
    objects, records = ObjectStore(args.ledger), RecordStore(args.ledger / "records")
    if args.command == "add":
        return _add(args, objects, records)
    if args.command == "show":
        # A loaded record has the ID of its canonical form, so these are the stored bytes.
        return _canonical(records.load(args.id)).decode() + "\n"
    if args.command == "list":
        return _list(records, args.name)
    return _get(args, objects, records)


def _print(text: str) -> None:
    if sys.stdout is None:  # The caller closed it, as in "command >&-".
        return
    try:
        sys.stdout.write(text)
        sys.stdout.flush()
    except OSError:
        # Drop what is left, or Python reports the same failure again when it exits.
        with suppress(OSError):
            sys.stdout.close()
        raise


def main(argv: Sequence[str] | None = None) -> int:
    """Run one command and return a process exit code."""
    for stream, errors in ((sys.stdout, "strict"), (sys.stderr, "backslashreplace")):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(encoding="utf-8", errors=errors, newline="\n")
    args = _parser().parse_args(argv)
    try:
        _print(_run(args))
    except MissingObjectError as error:
        message = f"not in the ledger: {error.args[0]}"
    except (OSError, ValueError) as error:
        message = str(error)
    else:
        return 0
    if sys.stderr is not None:
        sys.stderr.write(f"error: {' '.join(message.splitlines())}\n")
    return 1
