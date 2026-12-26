"""Small records and an in-memory record store for the tests."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from taller_ledger import (
    Artifact,
    Check,
    Code,
    Content,
    Decision,
    Digest,
    Environment,
    Link,
    MissingObjectError,
    Record,
    RecordStore,
    Run,
    record_id,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable


def sha(text: str) -> Digest:
    return Digest("sha256:" + hashlib.sha256(text.encode()).hexdigest())


class Memory(RecordStore):
    """Records held in memory, for sets that would be slow to write to disk."""

    def __init__(self, records: Iterable[Record]) -> None:
        super().__init__(Path("unused"))
        self.held = {record_id(record): record for record in records}

    def ids(self) -> list[Digest]:
        return sorted(self.held)

    def load(self, digest: Digest) -> Record:
        if digest not in self.held:
            raise MissingObjectError(digest)
        return self.held[digest]


@pytest.fixture
def memory() -> Callable[[Iterable[Record]], RecordStore]:
    return Memory


@pytest.fixture
def artifact() -> Callable[..., Artifact]:
    def make(
        name: str = "a",
        version: str = "1",
        supersedes: Iterable[Digest] = (),
        kind: str = "dataset",
    ) -> Artifact:
        content = Content(digest=sha(f"{name} {version}"), size=1, media_type="text/plain")
        return Artifact(
            type=kind,
            name=name,
            version=version,
            content=content,
            licence="MIT",
            supersedes=tuple(supersedes),
        )

    return make


@pytest.fixture
def run() -> Callable[..., Run]:
    def make(
        inputs: Iterable[Digest] = (),
        outputs: Iterable[Digest] = (),
        status: str = "succeeded",
        seed: int = 0,
    ) -> Run:
        return Run(
            inputs=tuple(Link(role="in", id=i) for i in inputs),
            outputs=tuple(Link(role="out", id=i) for i in outputs),
            command=("build",),
            code=Code(repository="https://example.org/code", commit="0" * 40, dirty=False),
            settings={},
            seed=seed,
            environment=Environment(lock=sha("lock"), python="3", platform="any", hardware="cpu"),
            sources=(),
            started="2026-12-25T10:00:00Z",
            ended="2026-12-25T10:00:00Z",
            status=status,
        )

    return make


@pytest.fixture
def decision() -> Callable[..., Decision]:
    def make(
        artifact: Digest, outcome: str = "passed", hour: int = 10, report: str = "r"
    ) -> Decision:
        check = Check(name="drift", report=sha(report), passed=outcome == "passed")
        return Decision(
            artifact=artifact,
            checks=(check,),
            outcome=outcome,
            reason="Test.",
            decided=f"2026-12-25T{hour:02}:00:00Z",
        )

    return make
