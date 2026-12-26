from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone
from types import MappingProxyType
from typing import TYPE_CHECKING, Any

import pytest
from taller_ledger import Digest, Link, RecordError, RecordStore, Run, record_id, recording

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    Make = Callable[..., Any]

START = datetime(2026, 12, 25, 10, 0, 0, 900000, tzinfo=UTC)


@pytest.fixture
def store(tmp_path: Path) -> RecordStore:
    return RecordStore(tmp_path)


@pytest.fixture
def options(run: Make) -> dict[str, Any]:
    times = iter(START + timedelta(seconds=5 * n) for n in range(100))
    base = run()
    return {
        "code": base.code,
        "environment": base.environment,
        "command": ("train",),
        "settings": {"rate": 0.1},
        "clock": lambda: next(times),
    }


def only_run(store: RecordStore) -> Run:
    (found,) = [r for r in map(store.load, store.ids()) if isinstance(r, Run)]
    return found


def test_a_finished_block_is_stored_as_succeeded(
    store: RecordStore, options: dict[str, Any], artifact: Make
) -> None:
    a, b, c = (store.add(artifact(n)) for n in "abc")
    sources = ("https://example.org/data",)
    with recording(store, **options, seed=7, sources=sources) as run:
        run.input("second", b)
        run.input("first", a)
        run.output("model", c)
        early = run.id
    assert early is None
    assert run.id is not None
    kept = store.load(run.id)
    assert isinstance(kept, Run)
    assert kept.inputs == (Link(role="second", id=b), Link(role="first", id=a))
    assert kept.outputs == (Link(role="model", id=c),)
    assert (kept.status, kept.seed, kept.sources) == ("succeeded", 7, sources)
    assert (kept.command, kept.settings) == (("train",), {"rate": 0.1})
    assert (kept.started, kept.ended) == ("2026-12-25T10:00:00Z", "2026-12-25T10:00:05Z")


@pytest.mark.parametrize(
    "error", [ValueError("no"), KeyboardInterrupt(), StopIteration(), SystemExit(3)]
)
def test_any_exception_is_recorded_and_continues_unchanged(
    store: RecordStore, options: dict[str, Any], artifact: Make, error: BaseException
) -> None:
    a = store.add(artifact())
    seen = []

    def work() -> None:
        with recording(store, **options) as run:
            seen.append(run)
            run.input("data", a)
            raise error

    with pytest.raises(type(error)) as caught:
        work()
    assert caught.value is error
    kept = only_run(store)
    assert (kept.status, kept.inputs) == ("failed", (Link(role="data", id=a),))
    assert seen[0].id == record_id(kept)


def test_a_store_that_fails_never_hides_the_original_error(
    store: RecordStore, options: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    def full(_: object) -> Digest:
        message = "disk full"
        raise OSError(message)

    monkeypatch.setattr(store, "add", full)
    error = ValueError("the real one")
    with pytest.raises(ValueError, match="the real one") as caught, recording(store, **options):
        raise error
    assert caught.value is error
    with pytest.raises(OSError, match="disk full"), recording(store, **options) as run:
        pass
    assert run.id is None


def test_a_bad_link_is_refused_at_the_call(
    store: RecordStore, options: dict[str, Any], artifact: Make, run: Make
) -> None:
    a = store.add(artifact())
    other = store.add(run(seed=9))
    with recording(store, **options) as recorder:
        for note in (recorder.input, recorder.output):
            for role, key in (
                ("data", record_id(artifact("absent"))),
                ("data", other),
                ("data", Digest("junk")),
                (" ", a),
                ("/home/ada/x", a),
            ):
                with pytest.raises(RecordError):
                    note(role, key)
        recorder.input("data", a)
    assert recorder.id is not None
    kept = store.load(recorder.id)
    assert isinstance(kept, Run)
    assert (kept.inputs, kept.outputs) == ((Link(role="data", id=a),), ())


def test_settings_are_kept_as_they_were_at_the_start(
    store: RecordStore, options: dict[str, Any]
) -> None:
    inner = {"layers": [1, 2]}
    options["settings"] = settings = {"model": inner}
    with recording(store, **options):
        inner["layers"].append(3)
        settings["extra"] = {}
    assert only_run(store).settings == {"model": {"layers": [1, 2]}}


@pytest.mark.parametrize(
    "bad",
    [
        {"settings": {"x": float("nan")}},
        {"settings": {"x": {1, 2}}},
        {"settings": {"x": lambda: None}},
        {"settings": {"path": "/home/ada/x"}},
        {"command": ("train", "~/x")},
        {"sources": ("http://example.org",)},
    ],
)
def test_what_a_record_cannot_hold_is_refused_before_the_work(
    store: RecordStore, options: dict[str, Any], bad: dict[str, Any]
) -> None:
    worked = False
    with pytest.raises(RecordError), recording(store, **(options | bad)):
        worked = True
    assert not worked
    assert store.ids() == []


def test_times_are_utc_and_a_clock_that_jumps_back_loses_nothing(
    store: RecordStore, options: dict[str, Any]
) -> None:
    lagos = timezone(timedelta(hours=1))
    times = iter(
        [datetime(2026, 12, 25, 11, tzinfo=lagos), datetime(2026, 12, 25, 9, tzinfo=lagos)]
    )
    options["clock"] = lambda: next(times)
    with recording(store, **options):
        pass
    kept = only_run(store)
    assert kept.started == kept.ended == "2026-12-25T10:00:00Z"


def test_the_default_clock_is_now(store: RecordStore, options: dict[str, Any]) -> None:
    del options["clock"]
    before = datetime.now(UTC).replace(microsecond=0)
    with recording(store, **options):
        pass
    kept = only_run(store)
    assert before <= datetime.fromisoformat(kept.started) <= datetime.fromisoformat(kept.ended)
    assert datetime.fromisoformat(kept.ended) <= datetime.now(UTC)


def test_a_closed_recorder_takes_no_links(
    store: RecordStore, options: dict[str, Any], artifact: Make
) -> None:
    a = store.add(artifact())
    with recording(store, **options) as run:
        pass
    for note in (run.input, run.output):
        with pytest.raises(RuntimeError):
            note("data", a)


def test_read_only_settings_are_accepted_and_circular_ones_refused(
    store: RecordStore, options: dict[str, Any]
) -> None:
    options["settings"] = MappingProxyType({"inner": MappingProxyType({"a": 1})})
    with recording(store, **options):
        pass
    assert only_run(store).settings == {"inner": {"a": 1}}
    loop: dict[str, Any] = {}
    loop["loop"] = loop
    options["settings"] = loop
    with pytest.raises(RecordError, match="settings"), recording(store, **options):
        pass
