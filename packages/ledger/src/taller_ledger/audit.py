"""Find damaged records, missing references and damaged content in a ledger."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from taller_ledger.records import Artifact, RecordStore, Run

if TYPE_CHECKING:
    from pathlib import Path

    from taller_ledger.records import Record
    from taller_ledger.store import Digest, ObjectStore


@dataclass(frozen=True, slots=True, order=True)
class Problem:
    """One thing that is wrong with a ledger."""

    kind: str
    subject: str
    detail: str


def _references(record: Record) -> set[Digest]:
    """Return every ID that a sound record refers to."""
    if isinstance(record, Artifact):
        return set(record.supersedes)
    if isinstance(record, Run):
        return {link.id for link in (*record.inputs, *record.outputs)}
    return {record.artifact, *(check.report for check in record.checks)}


def _stray_files(records: Path, known: set[str]) -> list[Problem]:
    """Return a stray-file problem for every file that is not a record."""
    problems: list[Problem] = []
    for path in records.rglob("*"):
        relative = path.relative_to(records).as_posix()
        if path.is_file() and relative not in known:
            detail = "The file is not a record, so it does not belong here."
            problems.append(Problem("stray-file", relative, detail))
    return problems


def _load_all(store: RecordStore, ids: list[Digest]) -> tuple[dict[Digest, Record], list[Problem]]:
    """Load every record, returning the sound ones and a problem for each damaged one."""
    sound: dict[Digest, Record] = {}
    problems: list[Problem] = []
    for digest in ids:
        try:
            sound[digest] = store.load(digest)
        except (ValueError, OSError):
            detail = "The record does not load, so it was not checked further."
            problems.append(Problem("corrupt-record", digest, detail))
    return sound, problems


def _missing_references(sound: dict[Digest, Record], known: set[Digest]) -> list[Problem]:
    """Return one missing-reference problem for each distinct absent ID a record refers to."""
    problems: list[Problem] = []
    for digest, record in sound.items():
        for missing in sorted(_references(record) - known):
            detail = f"Refers to a record that is not in the store: {missing}"
            problems.append(Problem("missing-reference", digest, detail))
    return problems


def _content_problems(sound: dict[Digest, Record], objects: ObjectStore) -> list[Problem]:
    """Check the stored content of every sound artifact."""
    corrupt = set(objects.verify())
    problems: list[Problem] = []
    for digest, record in sound.items():
        if not isinstance(record, Artifact):
            continue
        content = record.content
        if not objects.has(content.digest):
            detail = "The content of this artifact is not in the store."
            problems.append(Problem("missing-content", digest, detail))
        elif content.digest in corrupt:
            detail = "The stored content no longer matches its digest."
            problems.append(Problem("corrupt-content", digest, detail))
        elif objects.size(content.digest) != content.size:
            detail = "The stored content has a different size from the record."
            problems.append(Problem("wrong-size", digest, detail))
    return problems


def audit(records: Path, objects: ObjectStore) -> list[Problem]:
    """Return every problem in the record store and object store, sorted.

    A records folder that does not exist has no problems. Nothing is written.
    """
    if not records.is_dir():
        return []
    store = RecordStore(records)
    ids = store.ids()
    paths = {f"{digest[7:9]}/{digest[9:]}.json" for digest in ids}
    sound, problems = _load_all(store, ids)
    problems += _stray_files(records, paths)
    problems += _missing_references(sound, set(ids))
    problems += _content_problems(sound, objects)
    return sorted(problems)
