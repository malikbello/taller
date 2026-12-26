from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest
from taller_ledger import Digest, Lineage, MissingObjectError, RecordStore, record_id

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    Make = Callable[..., Any]


def test_answers_follow_the_runs_in_both_directions(
    tmp_path: Path, artifact: Make, run: Make
) -> None:
    store = RecordStore(tmp_path)
    raw, words, clean, model = (store.add(artifact(n)) for n in ("raw", "words", "clean", "model"))
    first = store.add(run([raw, raw], [clean]))
    second = store.add(run([clean, words], [model]))
    lineage = Lineage(store)
    assert lineage.runs(model) == (second,)
    assert lineage.runs(raw) == ()
    assert lineage.parents(clean) == (raw,)
    assert lineage.parents(model) == tuple(sorted([clean, words]))
    assert lineage.ancestors(model) == tuple(sorted([raw, clean, words]))
    assert lineage.descendants(raw) == tuple(sorted([clean, model]))
    assert lineage.descendants(model) == ()
    assert first not in lineage.ancestors(model)


def test_an_artifact_made_twice_has_both_runs(artifact: Make, run: Make, memory: Make) -> None:
    a, b, c = artifact("a"), artifact("b"), artifact("c")
    one, two = run([record_id(a)], [record_id(c)]), run([record_id(b)], [record_id(c)], seed=1)
    lineage = Lineage(memory([a, b, c, one, two]))
    assert lineage.runs(record_id(c)) == tuple(sorted([record_id(one), record_id(two)]))
    assert lineage.parents(record_id(c)) == tuple(sorted([record_id(a), record_id(b)]))


def test_failed_runs_and_replaced_versions_are_not_lineage(
    artifact: Make, run: Make, memory: Make
) -> None:
    old = artifact("a")
    new = artifact("a", "2", [record_id(old)])
    failed = run([record_id(old)], [record_id(new)], status="failed")
    lineage = Lineage(memory([old, new, failed]))
    assert lineage.runs(record_id(new)) == lineage.ancestors(record_id(new)) == ()
    assert lineage.descendants(record_id(old)) == ()


def test_a_loop_of_runs_ends_and_leaves_out_the_artifact_itself(
    artifact: Make, run: Make, memory: Make
) -> None:
    plain, packed = artifact("plain"), artifact("packed")
    p, q = record_id(plain), record_id(packed)
    lineage = Lineage(memory([plain, packed, run([p], [q]), run([q], [p]), run([p], [p], seed=1)]))
    assert lineage.ancestors(p) == lineage.descendants(p) == lineage.parents(p) == (q,)
    assert lineage.ancestors(q) == lineage.descendants(q) == (p,)


def test_a_very_long_history_is_followed_to_its_end(
    artifact: Make, run: Make, memory: Make
) -> None:
    chain = [artifact(version=str(n)) for n in range(3000)]
    ids = [record_id(a) for a in chain]
    runs = [run([ids[n]], [ids[n + 1]]) for n in range(len(ids) - 1)]
    lineage = Lineage(memory([*chain, *runs]))
    assert lineage.ancestors(ids[-1]) == tuple(sorted(ids[:-1]))
    assert lineage.descendants(ids[0]) == tuple(sorted(ids[1:]))


def test_only_stored_artifacts_can_be_asked_about(artifact: Make, run: Make, memory: Make) -> None:
    a = artifact("a")
    made = run([], [record_id(a)])
    lineage = Lineage(memory([a, made]))
    for name in ("runs", "parents", "ancestors", "descendants"):
        for unknown in (record_id(made), record_id(artifact("b")), Digest("junk")):
            with pytest.raises(MissingObjectError):
                getattr(lineage, name)(unknown)
