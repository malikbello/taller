"""An audit that finds everything wrong with a ledger in one pass."""

from __future__ import annotations

from dataclasses import dataclass
from functools import cache
from operator import attrgetter
from typing import TYPE_CHECKING

from taller_ledger.records import Artifact, RecordError, RecordStore, Run
from taller_ledger.store import CorruptObjectError, Digest, MissingObjectError, _is_junction

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from pathlib import Path

    from taller_ledger.records import Content, Record
    from taller_ledger.store import ObjectStore


@dataclass(frozen=True, slots=True)
class Problem:
    """One thing that is wrong with a ledger."""

    kind: str
    subject: str
    detail: str


def _files(folder: Path) -> Iterator[Path]:
    """Yield everything below a folder except real folders. Links are not followed."""
    waiting = [folder]
    while waiting:
        for entry in waiting.pop().iterdir():
            if entry.is_dir() and not entry.is_symlink() and not _is_junction(entry):
                waiting.append(entry)
            else:
                yield entry


def _references(record: Record) -> set[Digest]:
    """Return the ID of every record that this one refers to."""
    if isinstance(record, Artifact):
        return set(record.supersedes)
    if isinstance(record, Run):
        return {link.id for link in (*record.inputs, *record.outputs)}
    return {record.artifact, *(check.report for check in record.checks)}


def _content_problems(
    owner: Digest, content: Content, check: Callable[[Digest], int]
) -> Iterator[Problem]:
    """Yield what is wrong with the content of one artifact."""
    try:
        size = check(content.digest)
    except MissingObjectError:
        detail = f"the object store does not hold {content.digest}"
        yield Problem("missing-content", owner, detail)
    except CorruptObjectError:
        yield Problem("corrupt-content", owner, f"the stored object is damaged: {content.digest}")
    else:
        if size != content.size:
            detail = f"the record says {content.size} bytes, but the content has {size}"
            yield Problem("wrong-size", owner, detail)


def audit(records: Path, objects: ObjectStore) -> list[Problem]:
    """Return everything wrong with a ledger, sorted by kind and then subject.

    Nothing is changed. Nothing else should write to the ledger meanwhile. Raise
    NotADirectoryError if records is a file, and OSError if a file cannot be
    read, because the audit cannot tell whether that file is sound.
    """
    if not records.exists():
        return []
    store = RecordStore(records)
    ids = store.ids()
    known = set(ids)
    expected = {f"{key[7:9]}/{key[9:]}.json" for key in ids}
    names = (path.relative_to(records).as_posix() for path in _files(records))
    problems = [
        Problem("stray-file", name, "not a record of this ledger")
        for name in names
        if name not in expected
    ]
    # Artifacts can share content, which may be large, so sound content is hashed once.
    check = cache(objects.check)
    for key in ids:
        try:
            record = store.load(key)
        except CorruptObjectError:
            problems.append(Problem("corrupt-record", key, "the file does not match its ID"))
            continue
        except RecordError:
            # The original message can quote the file, which may hold an absolute path.
            detail = "the file matches its ID but is not a valid record"
            problems.append(Problem("corrupt-record", key, detail))
            continue
        for missing in _references(record) - known:
            detail = f"refers to a record that is not in the store: {missing}"
            problems.append(Problem("missing-reference", key, detail))
        if isinstance(record, Artifact):
            problems.extend(_content_problems(key, record.content, check))
    return sorted(problems, key=attrgetter("kind", "subject", "detail"))
