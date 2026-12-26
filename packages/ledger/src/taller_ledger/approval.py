"""Which artifact of a name is approved, judged from its decisions."""

from __future__ import annotations

from typing import TYPE_CHECKING

from taller_ledger.records import Artifact, Decision

if TYPE_CHECKING:
    from taller_ledger.records import Record, RecordStore
    from taller_ledger.store import Digest


class AmbiguousApprovalError(ValueError):
    """Two or more approved artifacts of one name, none of which replaces the others."""


def _fetch(store: RecordStore, held: dict[Digest, Record], digest: Digest) -> Record:
    """Return a record, reading it from the store the first time it is needed."""
    if digest not in held:
        held[digest] = store.load(digest)
    return held[digest]


def _held(store: RecordStore) -> dict[Digest, Record]:
    """Load every record in the store, keyed by its ID."""
    return {digest: store.load(digest) for digest in store.ids()}


def _about(
    store: RecordStore, held: dict[Digest, Record], name: str
) -> list[tuple[Digest, Decision]]:
    """Return the decisions about artifacts with this name, with their IDs."""
    found: list[tuple[Digest, Decision]] = []
    for digest, record in list(held.items()):
        if not isinstance(record, Decision):
            continue
        target = _fetch(store, held, record.artifact)
        if isinstance(target, Artifact) and target.name == name:
            found.append((digest, record))
    return found


def decisions(store: RecordStore, name: str) -> tuple[Digest, ...]:
    """Return the IDs of the decisions about artifacts with this name, oldest first."""
    held = _held(store)
    ordered = sorted((record.decided, digest) for digest, record in _about(store, held, name))
    return tuple(digest for _, digest in ordered)


def approved(store: RecordStore, name: str) -> Digest | None:
    """Return the ID of the one approved artifact with this name, or None if there is none.

    Raise AmbiguousApprovalError when several approved artifacts are not superseded.
    """
    held = _held(store)
    named: dict[Digest, Artifact] = {
        digest: record
        for digest, record in list(held.items())
        if isinstance(record, Artifact) and record.name == name
    }
    verdicts: dict[Digest, list[Decision]] = {digest: [] for digest in named}
    for _, decision in _about(store, held, name):
        verdicts[decision.artifact].append(decision)

    passed: set[Digest] = set()
    for digest, given in verdicts.items():
        if not given:
            continue
        newest = max(decision.decided for decision in given)
        latest = [decision for decision in given if decision.decided == newest]
        if all(decision.outcome == "passed" for decision in latest):
            passed.add(digest)

    # Every artifact that an approved one reaches by following supersedes is replaced.
    replaced: set[Digest] = set()
    pending = [old for digest in passed for old in named[digest].supersedes]
    while pending:
        digest = pending.pop()
        if digest in replaced:
            continue
        replaced.add(digest)
        record = _fetch(store, held, digest)
        if isinstance(record, Artifact):
            pending.extend(record.supersedes)

    current = sorted(passed - replaced)
    if not current:
        return None
    if len(current) > 1:
        listed = ", ".join(current)
        message = f"several approved artifacts named {name!r} are not superseded: {listed}"
        raise AmbiguousApprovalError(message)
    return current[0]
