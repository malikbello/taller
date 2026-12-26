"""Lineage queries over the succeeded runs in a record store."""

from __future__ import annotations

from typing import TYPE_CHECKING

from taller_ledger.records import Artifact, Run
from taller_ledger.store import MissingObjectError

if TYPE_CHECKING:
    from collections.abc import Mapping

    from taller_ledger.records import RecordStore
    from taller_ledger.store import Digest


def _reach(start: Digest, edges: Mapping[Digest, set[Digest]]) -> tuple[Digest, ...]:
    """Return every artifact reached from start along edges, without start itself.

    The walk is iterative and remembers what it has visited, so loops end.
    """
    seen = {start}
    pending = [start]
    while pending:
        for nxt in edges.get(pending.pop(), ()):
            if nxt not in seen:
                seen.add(nxt)
                pending.append(nxt)
    seen.discard(start)
    return tuple(sorted(seen))


class Lineage:
    """Which runs made each artifact, and what it was made from or used for."""

    def __init__(self, store: RecordStore) -> None:
        """Read every record in the store once and index the succeeded runs."""
        self._artifacts: set[Digest] = set()
        self._made_by: dict[Digest, set[Digest]] = {}
        self._parents: dict[Digest, set[Digest]] = {}
        self._children: dict[Digest, set[Digest]] = {}
        for digest in store.ids():
            record = store.load(digest)
            if isinstance(record, Artifact):
                self._artifacts.add(digest)
            elif isinstance(record, Run) and record.status == "succeeded":
                self._index(digest, record)

    def _index(self, run_id: Digest, run: Run) -> None:
        """Record the links between the inputs and outputs of one succeeded run."""
        inputs = {link.id for link in run.inputs}
        outputs = {link.id for link in run.outputs}
        for out in outputs:
            self._made_by.setdefault(out, set()).add(run_id)
            self._parents.setdefault(out, set()).update(inputs)
        for inp in inputs:
            self._children.setdefault(inp, set()).update(outputs)

    def _check(self, artifact: Digest) -> None:
        """Refuse an ID that is not a stored artifact."""
        if artifact not in self._artifacts:
            raise MissingObjectError(artifact)

    def runs(self, artifact: Digest) -> tuple[Digest, ...]:
        """Return the sorted IDs of succeeded runs that output the artifact."""
        self._check(artifact)
        return tuple(sorted(self._made_by.get(artifact, set())))

    def parents(self, artifact: Digest) -> tuple[Digest, ...]:
        """Return the sorted inputs of the succeeded runs that output the artifact."""
        self._check(artifact)
        return tuple(sorted(self._parents.get(artifact, set()) - {artifact}))

    def ancestors(self, artifact: Digest) -> tuple[Digest, ...]:
        """Return the sorted artifacts from which the artifact was made, directly or not."""
        self._check(artifact)
        return _reach(artifact, self._parents)

    def descendants(self, artifact: Digest) -> tuple[Digest, ...]:
        """Return the sorted artifacts made from the artifact, directly or not."""
        self._check(artifact)
        return _reach(artifact, self._children)
