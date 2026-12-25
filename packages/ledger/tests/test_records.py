from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from typing import TYPE_CHECKING, Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from taller_ledger import (
    Artifact,
    Check,
    Code,
    Content,
    CorruptObjectError,
    Decision,
    Digest,
    Environment,
    Link,
    MissingObjectError,
    Record,
    RecordError,
    RecordStore,
    Run,
    record_id,
)

if TYPE_CHECKING:
    from pathlib import Path


def digest(text: str) -> Digest:
    return Digest("sha256:" + hashlib.sha256(text.encode()).hexdigest())


LAW = Artifact(
    type="document",
    name="eu-ai-act",
    version="2024-07-12",
    content=Content(digest=digest("first text"), size=10, media_type="text/html"),
    licence="CC-BY-4.0",
)
REPORT = replace(LAW, type="report", name="drift-report", version="1")
FETCH = Run(
    inputs=(),
    outputs=(Link(role="document", id=record_id(LAW)),),
    command=("fetch", "eu-ai-act"),
    code=Code(repository="https://github.com/malikbello/taller", commit="0" * 40, dirty=False),
    settings={"timeout": 30, "rate": 1e-05, "nested": {"list": [1, None, True, "caf\u00e9"]}},
    seed=None,
    environment=Environment(lock=digest("lock"), python="3.13.6", platform="linux", hardware="cpu"),
    sources=("https://eur-lex.europa.eu/eli/reg/2024/1689/oj",),
    started="2026-12-25T10:00:00Z",
    ended="2026-12-25T10:00:05Z",
    status="succeeded",
)
PASSED = Decision(
    artifact=record_id(LAW),
    checks=(Check(name="drift", report=record_id(REPORT), passed=True),),
    outcome="passed",
    reason="No change in the source.",
    decided="2026-12-25T11:00:00Z",
)


def test_the_id_follows_the_written_format() -> None:
    text = (
        '{"content":{"digest":"' + digest("first text") + '","media_type":"text/html","size":10},'
        '"kind":"artifact","licence":"CC-BY-4.0","name":"eu-ai-act","schema":1,"supersedes":[],'
        '"type":"document","version":"2024-07-12"}'
    )
    assert record_id(LAW) == digest(text)


def test_every_kind_survives_a_round_trip(tmp_path: Path) -> None:
    store = RecordStore(tmp_path)
    records: list[Record] = [LAW, REPORT, FETCH, PASSED]
    ids = [store.add(record) for record in records]
    assert [store.load(i) for i in ids] == records
    assert ids == [record_id(record) for record in records]
    assert store.ids() == sorted(ids)
    kinds = [json.loads(p.read_bytes())["kind"] for p in tmp_path.rglob("*.json")]
    assert sorted(kinds) == ["artifact", "artifact", "decision", "run"]


def test_adding_twice_changes_nothing(tmp_path: Path) -> None:
    store = RecordStore(tmp_path)
    assert store.add(LAW) == store.add(LAW)
    assert [p.suffix for p in tmp_path.rglob("*") if p.is_file()] == [".json"]


def test_order_matters_for_inputs_but_not_for_supersedes() -> None:
    a, b = digest("a"), digest("b")
    one, two = replace(LAW, supersedes=(a, b)), replace(LAW, supersedes=(b, a))
    assert record_id(one) == record_id(two)
    links = (Link(role="x", id=a), Link(role="y", id=b))
    assert record_id(replace(FETCH, inputs=links)) != record_id(replace(FETCH, inputs=links[::-1]))


@given(st.dictionaries(st.text(), st.integers(-(2**53) + 1, 2**53 - 1) | st.booleans()))
def test_the_order_of_settings_never_changes_the_id(settings: dict[str, Any]) -> None:
    clean = {k: v for k, v in settings.items() if not set(k) & set("/~:\\")}
    turned = dict(reversed(clean.items()))
    first, second = replace(FETCH, settings=clean), replace(FETCH, settings=turned)
    assert record_id(first) == record_id(second)


def test_a_new_version_names_the_one_it_replaces(tmp_path: Path) -> None:
    store = RecordStore(tmp_path)
    old = store.add(LAW)
    new = replace(LAW, version="2026-07-27", supersedes=(old,))
    loaded = store.load(store.add(new))
    assert isinstance(loaded, Artifact)
    assert loaded.supersedes == (old,)
    with pytest.raises(RecordError, match="supersedes"):
        store.add(replace(new, name="another-law"))


@pytest.mark.parametrize(
    ("record", "field"),
    [
        (replace(LAW, supersedes=(digest("absent"),)), "supersedes"),
        (FETCH, "outputs"),
        (replace(FETCH, outputs=(), inputs=FETCH.outputs), "inputs"),
        (PASSED, "artifact"),
    ],
)
def test_a_reference_must_already_exist(tmp_path: Path, record: Record, field: str) -> None:
    store = RecordStore(tmp_path)
    with pytest.raises(RecordError, match=field):
        store.add(record)
    assert store.ids() == []


def test_a_reference_must_be_an_artifact(tmp_path: Path) -> None:
    store = RecordStore(tmp_path)
    store.add(LAW)
    run = store.add(FETCH)
    with pytest.raises(RecordError, match="report"):
        store.add(replace(PASSED, checks=(Check(name="drift", report=run, passed=True),)))


@pytest.mark.parametrize(
    ("record", "field"),
    [
        (replace(LAW, type="film"), "type"),
        (replace(LAW, name="EU AI Act"), "name"),
        (replace(LAW, name="eu-ai-act\n"), "name"),
        (replace(LAW, version=" "), "version"),
        (replace(LAW, licence=""), "licence"),
        (replace(LAW, supersedes=(digest("a"), digest("a"))), "supersedes"),
        (replace(LAW, content=replace(LAW.content, size=-1)), "size"),
        (replace(LAW, content=replace(LAW.content, digest=Digest("md5:1"))), "digest"),
        (replace(FETCH, status="maybe"), "status"),
        (replace(FETCH, started="2026-12-25 10:00:00"), "started"),
        (replace(FETCH, started="2026-02-30T10:00:00Z"), "started"),
        (replace(FETCH, ended="2026-12-25T09:59:59Z"), "ended"),
        (replace(FETCH, settings={"x": float("nan")}), "settings"),
        (replace(FETCH, settings={"x": {1, 2}}), "settings"),
        (replace(FETCH, sources=("http://example.org",)), "sources"),
        (replace(PASSED, checks=()), "checks"),
        (replace(PASSED, outcome="approved"), "outcome"),
        (replace(PASSED, reason=""), "reason"),
        (replace(PASSED, checks=(replace(PASSED.checks[0], passed=False),)), "outcome"),
    ],
)
def test_a_record_that_breaks_a_rule_is_refused(record: Record, field: str) -> None:
    with pytest.raises(RecordError, match=field):
        record_id(record)


@pytest.mark.parametrize(
    "text",
    [
        "/etc/data.csv",
        "~/data.csv",
        "C:\\data.csv",
        "--in=D:/data.csv",
        "--in=/home/ada/x",
        "a\\Users\\ada",
    ],
)
def test_personal_paths_are_refused_at_any_depth(text: str) -> None:
    with pytest.raises(RecordError, match="command"):
        record_id(replace(FETCH, command=("train", text)))
    with pytest.raises(RecordError, match="settings"):
        record_id(replace(FETCH, settings={"a": [{"b": text}]}))
    with pytest.raises(RecordError, match="settings"):
        record_id(replace(FETCH, settings={text: 1}))


def test_a_changed_or_missing_record_is_noticed(tmp_path: Path) -> None:
    store = RecordStore(tmp_path)
    key = store.add(LAW)
    path = tmp_path / key[7:9] / f"{key[9:]}.json"
    path.write_bytes(path.read_bytes().replace(b"2024-07-12", b"2024-07-13"))
    with pytest.raises(CorruptObjectError):
        store.load(key)
    with pytest.raises(MissingObjectError):
        store.load(digest("absent"))
    (tmp_path / "notes.txt").write_text("not a record")
    assert store.ids() == [key]
