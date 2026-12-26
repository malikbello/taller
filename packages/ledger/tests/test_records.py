from __future__ import annotations

import hashlib
import json
import traceback
from dataclasses import replace
from typing import TYPE_CHECKING, Any, cast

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


def test_a_record_appears_only_if_its_block_succeeds(tmp_path: Path) -> None:
    store = RecordStore(tmp_path)
    with pytest.raises(OSError, match="disk full"), store.adding(LAW):
        raise OSError("disk full")
    assert [p for p in tmp_path.rglob("*") if p.is_file()] == []
    with store.adding(LAW) as key:
        assert store.ids() == []
    assert store.ids() == [key] == [record_id(LAW)]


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


@pytest.mark.parametrize(
    "text",
    [
        "--out=/etc/x",
        "--in=~/x",
        "--in=~ada/x",
        "\\\\server\\share\\x",
        "--in=\\\\server\\share",
        "file:///etc/x",
        "see '/srv/x'",
        "a:/srv/x",
        "a,/srv/x",
        "copied from /srv/x",
        "-I/opt/x",
        "2>/srv/x",
        "</srv/x",
        "@/srv/x",
        "copied from //server/share/x",
        "--in=//server/share",
    ],
)
def test_a_path_inside_other_text_is_refused(text: str) -> None:
    with pytest.raises(RecordError, match="command"):
        record_id(replace(FETCH, command=("train", text)))
    with pytest.raises(RecordError, match="reason"):
        record_id(replace(PASSED, reason=text))


@pytest.mark.parametrize(
    "text",
    [
        "https://example.org/a/b",
        "1/2 of 90 km/h",
        "about ~5 rows",
        "data/raw/a.csv",
        "a / b",
        "n/a",
        "y ~ x",
        "a // b",
        "C++/CLI at 5%/day",
        "well-known and/or non-/a",
    ],
)
def test_ordinary_text_with_slashes_is_allowed(text: str) -> None:
    assert record_id(replace(FETCH, command=(text,)))
    assert record_id(replace(PASSED, reason=text))


@pytest.mark.parametrize(
    "address",
    [
        "http://example.org/x",
        "../taller",
        "https://",
        "https://ada:pw@example.org/x",
        "https://ada@example.org/x",
        "https://example.org/x?api_key=abc",
        "https://example.org/x?a=1&X-Amz-Signature=abc",
        "https://example.org/x?access_token=abc",
        "https://example.org/x?client_secret=abc",
        "https://example.org/x?Password=abc",
        "https://example.org/x#token=abc",
        " https://example.org/x",
        "https://example.org/x ",
        "https://exa\nmple.org/x",
        "https://example.org/a\tb",
        "HTTPS://example.org/x",
    ],
)
def test_a_web_address_must_be_safe_to_publish(address: str) -> None:
    with pytest.raises(RecordError, match="sources"):
        record_id(replace(FETCH, sources=(address,)))
    with pytest.raises(RecordError, match="repository"):
        record_id(replace(FETCH, code=replace(FETCH.code, repository=address)))


def test_ordinary_web_addresses_are_allowed() -> None:
    sources = (
        "https://example.org/home/x?page=2&format=csv",
        "https://example.org/Users/",
        "https://example.org/facts#key-facts",
    )
    assert record_id(replace(FETCH, sources=sources))
    code = replace(FETCH.code, repository="https://example.org/home/x")
    assert record_id(replace(FETCH, code=code))


@pytest.mark.parametrize("commit", ["", "main", "0" * 39, "A" * 40, "0" * 40 + "\n"])
def test_a_commit_must_be_a_full_hash(commit: str) -> None:
    with pytest.raises(RecordError, match="commit"):
        record_id(replace(FETCH, code=replace(FETCH.code, commit=commit)))
    assert record_id(replace(FETCH, code=replace(FETCH.code, commit="0" * 64)))


WRONG: Any = "no"
ONE: Any = 1


@pytest.mark.parametrize(
    ("record", "field"),
    [
        (replace(PASSED, checks=(replace(PASSED.checks[0], passed=WRONG),)), "passed"),
        (replace(PASSED, checks=(replace(PASSED.checks[0], passed=ONE),)), "passed"),
        (replace(PASSED, checks=WRONG), "checks"),
        (replace(PASSED, checks=(WRONG,)), "checks"),
        (replace(PASSED, artifact=ONE), "artifact"),
        (replace(LAW, version=ONE), "version"),
        (replace(LAW, content=WRONG), "content"),
        (replace(LAW, content=replace(LAW.content, size=True)), "size"),
        (replace(LAW, content=replace(LAW.content, size=cast("int", 1.5))), "size"),
        (replace(FETCH, seed=WRONG), "seed"),
        (replace(FETCH, seed=True), "seed"),
        (replace(FETCH, code=replace(FETCH.code, dirty=WRONG)), "dirty"),
        (replace(FETCH, command=WRONG), "command"),
        (replace(FETCH, command=(ONE,)), "command"),
        (replace(FETCH, settings=WRONG), "settings"),
        (replace(FETCH, settings={ONE: 1}), "settings"),
        (replace(FETCH, sources=WRONG), "sources"),
    ],
)
def test_a_value_of_the_wrong_type_is_refused(record: Record, field: str) -> None:
    with pytest.raises(RecordError, match=field):
        record_id(record)


def test_a_stored_record_with_a_loose_value_is_refused(tmp_path: Path) -> None:
    store = RecordStore(tmp_path)
    key = store.add(LAW)
    data = (tmp_path / key[7:9] / f"{key[9:]}.json").read_bytes().replace(b":10}", b":true}")
    forged = Digest("sha256:" + hashlib.sha256(data).hexdigest())
    path = tmp_path / forged[7:9] / f"{forged[9:]}.json"
    path.parent.mkdir(exist_ok=True)
    path.write_bytes(data)
    with pytest.raises(RecordError):
        store.load(forged)


@pytest.mark.parametrize("depth", [2_000, 100_000])
def test_nesting_too_deep_to_read_is_refused(tmp_path: Path, depth: int) -> None:
    settings: dict[str, object] = {}
    for _ in range(depth):
        settings = {"a": settings}
    with pytest.raises(RecordError, match="settings"):
        record_id(replace(FETCH, settings=settings))
    store = RecordStore(tmp_path)
    store.add(LAW)
    plain = store.add(replace(FETCH, settings={}))
    text = (tmp_path / plain[7:9] / f"{plain[9:]}.json").read_text("utf-8")
    deep = text.replace('"settings":{}', '"settings":' + '{"a":' * depth + "{}" + "}" * depth)
    key = digest(deep)
    path = tmp_path / key[7:9] / f"{key[9:]}.json"
    path.parent.mkdir(exist_ok=True)
    path.write_bytes(deep.encode())
    with pytest.raises(RecordError):
        store.load(key)


def test_an_unreadable_address_never_reaches_the_error_trace() -> None:
    address = "https://ada:hunter2@exa\u2100mple.org/x"
    with pytest.raises(RecordError, match="sources") as caught:
        record_id(replace(FETCH, sources=(address,)))
    assert "hunter2" not in "".join(traceback.format_exception(caught.value))
