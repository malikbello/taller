from __future__ import annotations

import hashlib
from dataclasses import asdict, replace
from typing import TYPE_CHECKING, Any

import pytest
import rfc8785
from taller_ledger import (
    Artifact,
    Content,
    Digest,
    ObjectStore,
    Problem,
    Record,
    RecordStore,
    audit,
    record_id,
)

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    Make = Callable[..., Any]


class Ledger:
    """A small healthy ledger on disk that a test can damage."""

    def __init__(self, root: Path, artifact: Make) -> None:
        self.root, self.artifact = root, artifact
        self.records, self.objects = root / "records", ObjectStore(root / "store")
        self.store = RecordStore(self.records)

    def add(self, name: str) -> Digest:
        source = self.root / "source"
        source.write_text(name)
        content = Content(digest=self.objects.put(source), size=len(name), media_type="text/plain")
        return self.store.add(replace(self.artifact(name), content=content))

    def path(self, key: Digest) -> Path:
        return self.records / key[7:9] / f"{key[9:]}.json"

    def content(self, name: str) -> Path:
        key = hashlib.sha256(name.encode()).hexdigest()
        return self.root / "store" / "objects" / key[:2] / key[2:]

    def force(self, record: Record) -> Digest:
        """Write a record without checking what it refers to."""
        kind = type(record).__name__.lower()
        data = rfc8785.dumps({"schema": 1, "kind": kind, **asdict(record)})
        key = record_id(record)
        assert key == "sha256:" + hashlib.sha256(data).hexdigest()
        self.path(key).parent.mkdir(parents=True, exist_ok=True)
        self.path(key).write_bytes(data)
        return key

    def kinds(self) -> list[tuple[str, str]]:
        return [(p.kind, p.subject) for p in audit(self.records, self.objects)]


@pytest.fixture
def ledger(tmp_path: Path, artifact: Make) -> Ledger:
    return Ledger(tmp_path, artifact)


def test_a_healthy_empty_or_absent_ledger_has_no_problems(
    ledger: Ledger, run: Make, decision: Make
) -> None:
    assert ledger.kinds() == []
    assert not ledger.records.exists()
    a, r = ledger.add("a"), ledger.add("r")
    ledger.store.add(run([a], [r]))
    ledger.store.add(replace(decision(a), checks=(replace(decision(a).checks[0], report=r),)))
    assert ledger.kinds() == []


def test_a_corrupt_record_is_the_only_problem_it_causes(ledger: Ledger, run: Make) -> None:
    a = ledger.add("a")
    ledger.store.add(run([a]))
    ledger.path(a).write_bytes(ledger.path(a).read_bytes() + b" ")
    ledger.content("a").unlink()
    assert ledger.kinds() == [("corrupt-record", a)]


def test_a_file_that_matches_its_name_must_still_be_a_record(ledger: Ledger) -> None:
    for data in (b"{}", b"\xff", b"[]", b'{"schema":2,"kind":"artifact"}'):
        key = Digest("sha256:" + hashlib.sha256(data).hexdigest())
        ledger.path(key).parent.mkdir(parents=True, exist_ok=True)
        ledger.path(key).write_bytes(data)
        assert ("corrupt-record", key) in ledger.kinds()


def test_every_missing_reference_is_named_once(ledger: Ledger, run: Make, decision: Make) -> None:
    a = ledger.add("a")
    gone = [record_id(ledger.artifact(n)) for n in ("x", "y")]
    made = ledger.force(run([gone[0], a, gone[0]], [gone[1]]))
    judged = ledger.force(decision(gone[0]))
    found = audit(ledger.records, ledger.objects)
    assert {p.kind for p in found} == {"missing-reference"}
    details = {(p.subject, g) for p in found for g in gone if g in p.detail}
    assert {(made, gone[0]), (made, gone[1]), (judged, gone[0])} <= details
    assert sorted(p.subject for p in found) == sorted([made, made, judged, judged])
    replaced = ledger.force(ledger.artifact("a", "2", [gone[0]]))
    assert ("missing-reference", replaced) in ledger.kinds()


def test_content_is_checked_for_every_artifact(ledger: Ledger) -> None:
    lost, bent, sized, twin = (ledger.add(n) for n in ("lost", "bent", "sized", "twin"))
    ledger.content("lost").unlink()
    ledger.content("bent").write_text("tneb")
    for key in (sized, twin):
        good = ledger.store.load(key)
        assert isinstance(good, Artifact)
        ledger.store.add(replace(good, version="2", content=replace(good.content, size=99)))
    kinds = ledger.kinds()
    assert ("missing-content", lost) in kinds
    assert ("corrupt-content", bent) in kinds
    assert [k for k, _ in kinds].count("wrong-size") == 2
    assert len(kinds) == 4
    assert kinds == sorted(kinds)


def test_damaged_content_of_another_length_is_only_corrupt(ledger: Ledger) -> None:
    a = ledger.add("a")
    ledger.content("a").write_text("much longer")
    assert ledger.kinds() == [("corrupt-content", a)]


def test_other_files_are_strays_and_folders_are_not(ledger: Ledger) -> None:
    a = ledger.add("a")
    (ledger.records / "empty").mkdir()
    names = ["notes.txt", "ab/short.json", f"{a[7:9]}/{a[9:]}.txt", f"deep/{a[7:9]}/{a[9:]}.json"]
    for name in names:
        (ledger.records / name).parent.mkdir(parents=True, exist_ok=True)
        (ledger.records / name).write_text("x")
    assert ledger.kinds() == [("stray-file", name) for name in sorted(names)]


def test_an_audit_changes_nothing_and_names_no_absolute_path(ledger: Ledger, run: Make) -> None:
    a, b = ledger.add("a"), ledger.add("b")
    ledger.force(run([record_id(ledger.artifact("x"))]))
    ledger.path(a).write_bytes(b"x")
    ledger.content("b").write_text("x")
    (ledger.records / "stray").write_text("x")
    before = {p: p.read_bytes() for p in ledger.root.rglob("*") if p.is_file()}
    found = audit(ledger.records, ledger.objects)
    assert before == {p: p.read_bytes() for p in ledger.root.rglob("*") if p.is_file()}
    assert len(found) == 4
    assert b in {p.subject for p in found}
    assert not any(ledger.root.name in p.subject + p.detail for p in found)
    assert found == sorted(found, key=lambda p: (p.kind, p.subject))
    with pytest.raises(AttributeError):
        found[0].kind = "other"  # type: ignore[misc]
    assert isinstance(found[0], Problem)


def test_the_object_store_tells_the_size_of_an_object(ledger: Ledger) -> None:
    ledger.add("four")
    key = Digest("sha256:" + hashlib.sha256(b"four").hexdigest())
    assert ledger.objects.size(key) == 4
    with pytest.raises(KeyError):
        ledger.objects.size(Digest("sha256:" + "0" * 64))
