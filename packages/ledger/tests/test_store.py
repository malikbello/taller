from __future__ import annotations

import hashlib
import os
import sys
import tracemalloc
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from taller_ledger import (
    CorruptObjectError,
    Digest,
    MissingObjectError,
    ObjectStore,
    hash_file,
    hash_tree,
)

ABSENT = Digest("sha256:" + "0" * 64)


def sha(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def write(path: Path, data: bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def stored(store: Path) -> list[Path]:
    return [p for p in store.rglob("*") if p.is_file()]


def damage(store: Path, digest: Digest) -> None:
    path = store / "objects" / digest[7:9] / digest[9:]
    path.chmod(0o600)
    path.write_bytes(b"damaged")


@settings(max_examples=40, deadline=None)
@given(st.binary(max_size=4096))
def test_any_content_survives_a_round_trip(data: bytes) -> None:
    with TemporaryDirectory() as name:
        root = Path(name)
        source = write(root / "in", data)
        store = ObjectStore(root / "store")
        digest = store.put(source)
        store.get(digest, root / "out")
        assert digest == hash_file(source) == sha(data)
        assert (root / "out").read_bytes() == data
        assert store.has(digest)


def test_large_files_are_not_held_in_memory(tmp_path: Path) -> None:
    source = write(tmp_path / "big", b"x" * 32_000_000)
    store = ObjectStore(tmp_path / "store")
    tracemalloc.start()
    digest = store.put(source)
    store.get(digest, tmp_path / "out")
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    assert peak < 8_000_000


def test_objects_are_stored_once_at_the_documented_path(tmp_path: Path) -> None:
    store = ObjectStore(tmp_path / "store")
    first = store.put(write(tmp_path / "a", b"same"))
    assert store.put(write(tmp_path / "b", b"same")) == first
    assert stored(tmp_path / "store") == [tmp_path / "store/objects" / first[7:9] / first[9:]]


def test_tree_hash_matches_its_written_definition(tmp_path: Path) -> None:
    accented = unicodedata.normalize("NFD", "\u00e9.txt")
    names = {"b.txt": b"2", "a/z.txt": b"1", "a.txt": b"", accented: b"3"}
    for name, data in names.items():
        write(tmp_path / "tree" / name, data)
    (tmp_path / "tree/empty").mkdir()
    rows = {unicodedata.normalize("NFC", n).encode(): d for n, d in names.items()}
    text = b"".join(f"{sha(d)} {len(d)} ".encode() + n + b"\n" for n, d in sorted(rows.items()))
    assert hash_tree(tmp_path / "tree") == sha(text)


def test_tree_hash_ignores_times_but_not_names_or_content(tmp_path: Path) -> None:
    one = write(tmp_path / "tree/one", b"1")
    before = hash_tree(tmp_path / "tree")
    os.utime(one, (1, 1))
    assert hash_tree(tmp_path / "tree") == before
    renamed = one.rename(tmp_path / "tree/two")
    after = hash_tree(tmp_path / "tree")
    renamed.write_bytes(b"2")
    assert len({before, after, hash_tree(tmp_path / "tree")}) == 3


def test_tree_hash_refuses_links_and_files(tmp_path: Path) -> None:
    source = write(tmp_path / "tree/a", b"a")
    with pytest.raises(NotADirectoryError):
        hash_tree(source)
    try:
        (tmp_path / "tree/link").symlink_to(source)
    except OSError:
        pytest.skip("this account cannot create symbolic links")
    with pytest.raises(ValueError, match="link"):
        hash_tree(tmp_path / "tree")


@pytest.mark.skipif(sys.platform != "win32", reason="junctions exist only on Windows")
def test_tree_hash_refuses_junctions(tmp_path: Path) -> None:
    write(tmp_path / "outside/a", b"a")
    (tmp_path / "tree").mkdir()
    winapi = pytest.importorskip("_winapi")
    winapi.CreateJunction(str(tmp_path / "outside"), str(tmp_path / "tree/link"))
    with pytest.raises(ValueError, match="link"):
        hash_tree(tmp_path / "tree")


@pytest.mark.skipif(sys.platform == "win32", reason="Windows does not allow such names")
def test_tree_hash_refuses_a_name_that_could_forge_a_line(tmp_path: Path) -> None:
    write(tmp_path / "tree" / "a\nb", b"x")
    with pytest.raises(ValueError, match="name"):
        hash_tree(tmp_path / "tree")


def test_callers_storing_the_same_content_all_succeed(tmp_path: Path) -> None:
    source = write(tmp_path / "in", b"y" * 300_000)
    store = ObjectStore(tmp_path / "store")
    with ThreadPoolExecutor(8) as pool:
        digests = set(pool.map(lambda _: store.put(source), range(64)))
    assert digests == {hash_file(source)}
    assert len(stored(tmp_path / "store")) == 1
    assert store.verify() == []


def test_a_failed_put_leaves_nothing_behind(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = write(tmp_path / "in", b"data")
    store = ObjectStore(tmp_path / "store")

    def fail(*_: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", fail)
    with pytest.raises(OSError, match="disk full"):
        store.put(source)
    assert stored(tmp_path / "store") == []
    assert not store.has(hash_file(source))


def test_put_refuses_content_with_another_digest(tmp_path: Path) -> None:
    source = write(tmp_path / "in", b"data")
    store = ObjectStore(tmp_path / "store")
    with pytest.raises(ValueError, match="changed"):
        store.put(source, expected=ABSENT)
    assert stored(tmp_path / "store") == []
    assert store.put(source, expected=hash_file(source)) == hash_file(source)


def test_damage_is_found_and_never_handed_out(tmp_path: Path) -> None:
    store = ObjectStore(tmp_path / "store")
    good = store.put(write(tmp_path / "good", b"good"))
    bad = [store.put(write(tmp_path / str(n), bytes([n]))) for n in range(3)]
    for digest in bad:
        damage(tmp_path / "store", digest)
    assert store.verify() == sorted(bad)
    assert store.check(good) == 4
    with pytest.raises(CorruptObjectError):
        store.check(bad[0])
    target = write(tmp_path / "out/file", b"keep me")
    with pytest.raises(CorruptObjectError):
        store.get(bad[0], target)
    assert target.read_bytes() == b"keep me"
    assert stored(tmp_path / "out") == [target]
    store.get(good, target)
    assert target.read_bytes() == b"good"


def test_verify_lists_only_objects(tmp_path: Path) -> None:
    store = ObjectStore(tmp_path / "store")
    good = store.put(write(tmp_path / "good", b"good"))
    folder = tmp_path / "store/objects" / good[7:9]
    write(folder / ".DS_Store", b"x")
    write(tmp_path / "store/objects/abc" / ("0" * 61), b"x")
    (folder / ("0" * 62)).mkdir()
    assert store.verify() == []


def test_a_name_that_is_not_unicode_is_refused(tmp_path: Path) -> None:
    try:
        write(tmp_path / "tree/a\udc80", b"x")
    except (OSError, UnicodeError):
        pytest.skip("this system cannot hold the name")
    with pytest.raises(ValueError, match="surrogates"):
        hash_tree(tmp_path / "tree")


def test_an_unknown_digest_is_reported(tmp_path: Path) -> None:
    store = ObjectStore(tmp_path / "store")
    assert not store.has(ABSENT)
    assert store.verify() == []
    with pytest.raises(MissingObjectError):
        store.check(ABSENT)
    with pytest.raises(MissingObjectError):
        store.get(ABSENT, tmp_path / "out")


@pytest.mark.parametrize(
    "text",
    [
        "",
        "0" * 64,
        "md5:" + "0" * 64,
        "sha256:" + "A" * 64,
        "sha256:../../secret",
        str(ABSENT) + "\n",
    ],
)
def test_a_malformed_digest_never_reaches_the_disk(tmp_path: Path, text: str) -> None:
    store = ObjectStore(tmp_path / "store")
    with pytest.raises(ValueError, match="digest"):
        store.has(Digest(text))
    with pytest.raises(ValueError, match="digest"):
        store.get(Digest(text), tmp_path / "out")
