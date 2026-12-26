"""Record one run: its settings, times and links, stored when its block ends."""

from __future__ import annotations

from contextlib import suppress
from dataclasses import replace
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Self, cast

from taller_ledger.records import Artifact, Link, RecordError, Run, _plain, record_id
from taller_ledger.store import MissingObjectError

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from types import TracebackType

    from taller_ledger.records import Code, Environment, RecordStore
    from taller_ledger.store import Digest


def _now() -> datetime:
    return datetime.now(UTC)


class Recorder:
    """Notes the links of one run and stores the run when its block ends."""

    def __init__(self, store: RecordStore, draft: Run, clock: Callable[[], datetime]) -> None:
        """Hold the run, which has no links or times yet. Use recording() to make one."""
        self._store, self._draft, self._clock = store, draft, clock
        self._inputs: list[Link] = []
        self._outputs: list[Link] = []
        self._id: Digest | None = None
        self._open = False

    @property
    def id(self) -> Digest | None:
        """The ID of the stored run, or None until it is stored."""
        return self._id

    def input(self, role: str, id: Digest) -> None:  # noqa: A002
        """Note that the artifact with this ID went into the run."""
        self._inputs.append(self._link(role, id))

    def output(self, role: str, id: Digest) -> None:  # noqa: A002
        """Note that the artifact with this ID came out of the run."""
        self._outputs.append(self._link(role, id))

    def _time(self) -> str:
        return self._clock().astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")

    def __enter__(self) -> Self:
        """Check everything the record will hold, before the work starts."""
        started = self._time()
        try:
            # New dictionaries and lists, so that later changes are not recorded.
            settings = cast("Mapping[str, object]", _plain(self._draft.settings))
        except RecursionError:
            message = "settings contain themselves"
            raise RecordError(message) from None
        self._draft = replace(self._draft, settings=settings, started=started, ended=started)
        record_id(self._draft)
        self._open = True
        return self

    def __exit__(
        self,
        _kind: type[BaseException] | None,
        error: BaseException | None,
        _trace: TracebackType | None,
    ) -> None:
        """Store the run as succeeded, or as failed when the block raised."""
        self._open = False
        if error is None:
            self._keep("succeeded")
        else:
            # The error of the block matters more than a run that cannot be stored.
            with suppress(Exception):
                self._keep("failed")

    def _link(self, role: str, digest: Digest) -> Link:
        """Return a link that the record can hold, so that no bad link can lose the run."""
        if not self._open:
            message = "links can be noted only inside the block"
            raise RuntimeError(message)
        link = Link(role=role, id=digest)
        record_id(replace(self._draft, inputs=(link,)))
        try:
            found = self._store.load(digest)
        except MissingObjectError:
            message = f"id refers to a record that is not in the store: {digest}"
            raise RecordError(message) from None
        if not isinstance(found, Artifact):
            message = f"id refers to a record that is not an artifact: {digest}"
            raise RecordError(message)
        return link

    def _keep(self, status: str) -> None:
        # Times in this form sort correctly. A clock can jump backwards.
        ended = max(self._draft.started, self._time())
        inputs, outputs = tuple(self._inputs), tuple(self._outputs)
        run = replace(self._draft, inputs=inputs, outputs=outputs, ended=ended, status=status)
        self._id = self._store.add(run)


def recording(  # noqa: PLR0913
    store: RecordStore,
    *,
    code: Code,
    environment: Environment,
    command: tuple[str, ...],
    settings: Mapping[str, object],
    seed: int | None = None,
    sources: tuple[str, ...] = (),
    clock: Callable[[], datetime] = _now,
) -> Recorder:
    """Return a context manager that records the work done in its block.

    The run is stored as succeeded when the block ends normally and as failed
    when it raises, in which case the exception continues.
    """
    draft = Run(
        inputs=(),
        outputs=(),
        command=command,
        code=code,
        settings=settings,
        seed=seed,
        environment=environment,
        sources=sources,
        started="",
        ended="",
        status="succeeded",
    )
    return Recorder(store, draft, clock)
