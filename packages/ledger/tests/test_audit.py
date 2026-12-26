from __future__ import annotations

import hashlib
import sys
from dataclasses import replace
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
    ObjectStore,
    Problem,
    RecordStore,
    Run,
    audit,
    record_id,
)

if TYPE_CHECKING:
    from pathlib import Path


def sha(data: bytes) -> Digest:
    return Digest("sha256:" + hashlib.sha256(data).hexdigest())


def artifact(name: str, data: bytes) -> Artifact:
    content = Content(digest=sha(data), size=len(data), media_type="text/plain")
    return Artifact(type="document", name=name, version="1", content=content, licence="CC-BY-4.0")


LAW = artifact("law", b"law")
NEWER = replace(LAW, version="2", supersedes=(record_id(LAW),))
REPORT = artifact("report", b"report")
FETCH = Run(
    inputs=(Link(role="source", id=record_id(LAW)),),
    outputs=(Link(role="copy", id=record_id(LAW)), Link(role="report", id=record_id(REPORT))),
    command=("fetch",),
    code=Code(repository="https://example.org/code", commit="0" * 40, dirty=False),
    settings={},
    seed=None,
    environment=Environment(lock=sha(b"lock"), python="3.13", platform="linux", hardware="cpu"),
    sources=(),
    started="2026-12-25T10:00:00Z",
    ended="2026-12-25T10:00:05Z",
    status="succeeded",
)
PASSED = Decision(
    artifact=record_id(LAW),
    checks=(Check(name="drift", report=record_id(REPORT), passed=True),),
    outcome="passed",
    reason="No change.",
    decided="2026-12-25T11:00:00Z",
)


class Ledger:
    """A healthy ledger on disk, and the ways to break it."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.records = root / "records"
        self.objects = ObjectStore(root / "store")
        for data in (b"law", b"report"):
            self.put(data)
        store = RecordStore(self.records)
        for record in (LAW, NEWER, REPORT, FETCH, PASSED):
            store.add(record)

    def put(self, data: bytes) -> None:
        source = self.root / "source"
        source.write_bytes(data)
        self.objects.put(source)

    def record(self, key: Digest) -> Path:
        return self.records / key[7:9] / f"{key[9:]}.json"

    def object(self, data: bytes) -> Path:
        key = sha(data)
        return self.root / "store/objects" / key[7:9] / key[9:]

    def forge(self, data: bytes) -> Digest:
        """Store any bytes as a record whose ID matches them."""
        key = sha(data)
        self.record(key).parent.mkdir(exist_ok=True)
        self.record(key).write_bytes(data)
        return key

    def audit(self) -> list[Problem]:
        return audit(self.records, self.objects)

    def found(self) -> list[tuple[str, str]]:
        return [(problem.kind, problem.subject) for problem in self.audit()]


@pytest.fixture
def ledger(tmp_path: Path) -> Ledger:
    return Ledger(tmp_path)


def test_a_healthy_ledger_has_no_problems(ledger: Ledger) -> None:
    assert ledger.audit() == []


def test_an_empty_or_absent_ledger_has_no_problems(tmp_path: Path) -> None:
    objects = ObjectStore(tmp_path / "store")
    assert audit(tmp_path / "absent", objects) == []
    assert list(tmp_path.iterdir()) == []
    (tmp_path / "records/ab").mkdir(parents=True)
    assert audit(tmp_path / "records", objects) == []


def test_a_file_in_place_of_the_records_folder_is_not_called_healthy(tmp_path: Path) -> None:
    (tmp_path / "records").write_text("x")
    with pytest.raises(NotADirectoryError):
        audit(tmp_path / "records", ObjectStore(tmp_path / "store"))


def test_everything_is_found_in_one_pass_and_nothing_is_changed(ledger: Ledger) -> None:
    store = RecordStore(ledger.records)
    ledger.put(b"longer")
    lost = store.add(artifact("lost", b"lost"))
    sized = replace(LAW, name="sized", content=replace(LAW.content, digest=sha(b"longer")))
    wrong = store.add(sized)
    ledger.record(record_id(LAW)).unlink()
    ledger.record(record_id(NEWER)).write_bytes(b"{}")
    ledger.object(b"report").write_bytes(b"damage")
    (ledger.records / "notes.txt").write_text("x")

    def state() -> dict[Path, tuple[bytes, int] | None]:
        return {
            path: (path.read_bytes(), path.stat().st_mtime_ns) if path.is_file() else None
            for path in ledger.root.rglob("*")
        }

    before = state()
    problems = ledger.audit()
    assert state() == before
    absent = f"refers to a record that is not in the store: {record_id(LAW)}"
    assert problems == [
        Problem("corrupt-content", record_id(REPORT), problems[0].detail),
        Problem("corrupt-record", record_id(NEWER), "the file does not match its ID"),
        Problem("missing-content", lost, f"the object store does not hold {sha(b'lost')}"),
        *(
            Problem("missing-reference", key, absent)
            for key in sorted([record_id(FETCH), record_id(PASSED)])
        ),
        Problem("stray-file", "notes.txt", "not a record of this ledger"),
        Problem("wrong-size", wrong, "the record says 3 bytes, but the content has 6"),
    ]
    assert not any(str(ledger.root) in repr(problem) for problem in problems)
    assert not any(ledger.root.as_posix() in repr(problem) for problem in problems)


def test_each_missing_id_is_one_problem_for_each_record_that_refers(ledger: Ledger) -> None:
    gone = [record_id(LAW), record_id(REPORT)]
    for key in gone:
        ledger.record(key).unlink()
    # The run names the law twice, as an input and as an output.
    expected = [(record_id(NEWER), gone[0])]
    expected += [(record_id(record), key) for record in (FETCH, PASSED) for key in gone]
    problems = ledger.audit()
    assert {problem.kind for problem in problems} == {"missing-reference"}
    assert [(p.subject, p.detail.split(": ")[1]) for p in problems] == sorted(expected)


def test_a_corrupt_record_gives_one_problem_and_still_counts_as_present(ledger: Ledger) -> None:
    ledger.object(b"law").unlink()
    ledger.record(record_id(NEWER)).unlink()
    ledger.record(record_id(LAW)).write_bytes(b"")
    assert ledger.found() == [("corrupt-record", record_id(LAW))]


@pytest.mark.parametrize(
    "data",
    [
        pytest.param(b"", id="empty"),
        pytest.param(b"\xff\x00", id="not text"),
        pytest.param(b"[]", id="not an object"),
        pytest.param(b'{"schema":1,"kind":"/home/ada/x"}', id="path as kind"),
        pytest.param(b'{"schema":1,"kind":"C:\\\\Users\\\\ada"}', id="Windows path as kind"),
        pytest.param(b"[" * 100_000 + b"]" * 100_000, id="nested too deeply"),
    ],
)
def test_a_file_that_matches_its_id_must_be_a_valid_record(ledger: Ledger, data: bytes) -> None:
    key = ledger.forge(data)
    detail = "the file matches its ID but is not a valid record"
    assert ledger.audit() == [Problem("corrupt-record", key, detail)]


def test_every_artifact_with_the_same_bad_content_is_named(ledger: Ledger) -> None:
    owners = sorted([record_id(LAW), record_id(NEWER)])
    for damage in (b"LAW", b"longer than before"):
        ledger.object(b"law").write_bytes(damage)
        assert ledger.found() == [("corrupt-content", key) for key in owners]
    ledger.object(b"law").unlink()
    assert ledger.found() == [("missing-content", key) for key in owners]
    # A folder where the object belongs is not the object.
    ledger.object(b"law").mkdir()
    assert ledger.found() == [("missing-content", key) for key in owners]


def test_every_other_file_is_a_stray(ledger: Ledger) -> None:
    key = record_id(LAW)
    folder = f"{key[7:9]}/{key[9:]}"
    names = [
        ".hidden",
        f"{'0' * 62}.json",
        f"zz/{'0' * 62}.json",
        f"0a/{'F' * 62}.json",
        f"0a/{'0' * 62}.JSON.bak",
        f"0a/{'0' * 61}.json",
        f"0a/{'1' * 62}.json/{'1' * 62}.json",
        f"{folder}.tmp",
        "a/b/c/deep.txt",
    ]
    for name in names:
        path = ledger.records / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x")
    assert ledger.found() == [("stray-file", name) for name in sorted(names)]


def test_a_misnamed_record_is_a_stray_on_every_system(ledger: Ledger) -> None:
    path = ledger.record(record_id(PASSED))
    path.rename(path.with_suffix(".JSON"))
    name = f"{path.parent.name}/{path.stem}.JSON"
    assert ledger.found() == [("stray-file", name)]


def test_a_link_is_a_stray_and_is_not_followed(ledger: Ledger) -> None:
    try:
        (ledger.records / "loop").symlink_to(ledger.records, target_is_directory=True)
        (ledger.records / "broken").symlink_to(ledger.root / "absent")
    except OSError:
        pytest.skip("this account cannot create symbolic links")
    assert ledger.found() == [("stray-file", "broken"), ("stray-file", "loop")]


@pytest.mark.skipif(sys.platform != "win32", reason="junctions exist only on Windows")
def test_a_junction_is_a_stray_and_is_not_followed(ledger: Ledger) -> None:
    winapi = pytest.importorskip("_winapi")
    winapi.CreateJunction(str(ledger.records), str(ledger.records / "loop"))
    assert ledger.found() == [("stray-file", "loop")]
