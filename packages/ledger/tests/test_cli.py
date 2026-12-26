from __future__ import annotations

import hashlib
import os
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest
from taller_ledger import (
    Artifact,
    Code,
    Content,
    Digest,
    Environment,
    Link,
    RecordStore,
    Run,
    hash_file,
)
from taller_ledger.cli import main

ABSENT = "sha256:" + "0" * 64
START = "import sys; from taller_ledger.cli import main; sys.exit(main())"


class Ledger:
    """A ledger in a temporary folder, used only through the command line."""

    def __init__(self, folder: Path, capsys: pytest.CaptureFixture[str]) -> None:
        self.folder = folder
        self.root = folder / "ledger"
        self._capsys = capsys

    def run(self, *words: str | Path) -> tuple[int, str, str]:
        code = main(["--ledger", str(self.root), *map(str, words)])
        out, err = self._capsys.readouterr()
        return code, out, err

    def good(self, *words: str | Path) -> str:
        code, out, err = self.run(*words)
        assert (code, err) == (0, "")
        return out

    def refused(self, *words: str | Path) -> str:
        code, out, err = self.run(*words)
        assert (code, out) == (1, "")
        assert err.startswith("error: ")
        assert len(err.splitlines()) == 1
        return err

    def words(self, data: bytes = b"text", **changes: str) -> list[str]:
        source = self.folder / "source"
        source.write_bytes(data)
        options = {
            "type": "document",
            "name": "eu-ai-act",
            "version": "1",
            "licence": "CC-BY-4.0",
            "media-type": "text/plain",
        } | changes
        return ["add", str(source), *(w for k, v in options.items() for w in (f"--{k}", v))]

    def add(self, data: bytes = b"text", **changes: str) -> Digest:
        return Digest(self.good(*self.words(data, **changes)).removesuffix("\n"))

    def files(self, part: str = "") -> list[Path]:
        return [p for p in (self.root / part).rglob("*") if p.is_file()]

    def record(self, key: str) -> Path:
        return self.root / "records" / key[7:9] / f"{key[9:]}.json"


@pytest.fixture
def ledger(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> Ledger:
    return Ledger(tmp_path, capsys)


def add_run(ledger: Ledger, output: Digest) -> Digest:
    run = Run(
        inputs=(),
        outputs=(Link(role="document", id=output),),
        command=("fetch",),
        code=Code(repository="https://example.org/x", commit="0" * 40, dirty=False),
        settings={},
        seed=None,
        environment=Environment(
            lock=Digest(ABSENT), python="3.13.6", platform="linux", hardware="cpu"
        ),
        sources=(),
        started="2026-12-25T10:00:00Z",
        ended="2026-12-25T10:00:05Z",
        status="succeeded",
    )
    return RecordStore(ledger.root / "records").add(run)


def test_added_content_comes_back(ledger: Ledger) -> None:
    data = b"\x00\r\n\xff"
    key = ledger.add(data)
    assert RecordStore(ledger.root / "records").load(key) == Artifact(
        type="document",
        name="eu-ai-act",
        version="1",
        content=Content(
            digest=Digest("sha256:" + hashlib.sha256(data).hexdigest()),
            size=4,
            media_type="text/plain",
        ),
        licence="CC-BY-4.0",
    )
    assert ledger.good("get", key, ledger.folder / "out") == ""
    assert (ledger.folder / "out").read_bytes() == data
    assert ledger.add(data) == key


def test_show_prints_the_stored_bytes_of_any_record(ledger: Ledger) -> None:
    key = ledger.add(version="caf\u00e9 \u65e5\u672c")
    for shown in (key, add_run(ledger, key)):
        assert ledger.good("show", shown).encode() == ledger.record(shown).read_bytes() + b"\n"


def test_supersedes_can_be_given_several_times(ledger: Ledger) -> None:
    old = sorted([ledger.add(version="1"), ledger.add(version="2")])
    words = [*ledger.words(version="3"), "--supersedes", old[1], "--supersedes", old[0]]
    loaded = RecordStore(ledger.root / "records").load(Digest(ledger.good(*words).strip()))
    assert isinstance(loaded, Artifact)
    assert list(loaded.supersedes) == old


def test_list_is_sorted_and_holds_only_artifacts(ledger: Ledger) -> None:
    b2 = ledger.add(name="b", version="2")
    twins = sorted([ledger.add(b"x", name="b"), ledger.add(b"y", name="b")])
    a9 = ledger.add(name="a", version="9", type="model")
    add_run(ledger, a9)
    rows = [f"{key}\tdocument\tb\t{v}\n" for key, v in ((twins[0], 1), (twins[1], 1), (b2, 2))]
    assert ledger.good("list") == "".join([f"{a9}\tmodel\ta\t9\n", *rows])
    assert ledger.good("list", "--name", "b") == "".join(rows)
    assert ledger.good("list", "--name", "c") == ""


def test_a_version_cannot_forge_a_line_or_a_column(ledger: Ledger) -> None:
    key = ledger.add(version="1\t2\r\n3\x1b[2J\x85\u2028\u00e9")
    shown = "1\\t2\\r\\n3\\x1b[2J\\x85\\u2028\u00e9"
    assert ledger.good("list") == f"{key}\tdocument\teu-ai-act\t{shown}\n"


@pytest.mark.parametrize(
    ("changes", "field"),
    [
        ({"type": "film"}, "type"),
        ({"name": "EU AI Act\nerror: forged"}, "name"),
        ({"version": "/etc/x"}, "version"),
        ({"licence": " "}, "licence"),
        ({"media-type": ""}, "media_type"),
        ({"supersedes": ABSENT}, "supersedes"),
        ({"supersedes": "../x"}, "supersedes"),
    ],
)
def test_a_refused_record_leaves_nothing_behind(
    ledger: Ledger, changes: dict[str, str], field: str
) -> None:
    assert field in ledger.refused(*ledger.words(b"text", **changes))
    assert not ledger.root.exists()


def test_a_refused_record_never_removes_content_in_use(ledger: Ledger) -> None:
    key = ledger.add()
    before = ledger.files()
    ledger.refused(*ledger.words(name="other", supersedes=key))
    assert ledger.files() == before


def test_a_record_that_cannot_be_written_leaves_no_content(ledger: Ledger) -> None:
    ledger.root.mkdir()
    (ledger.root / "records").write_bytes(b"in the way")
    ledger.refused(*ledger.words())
    assert ledger.files() == [ledger.root / "records"]


def test_a_file_that_changes_during_add_is_refused(
    ledger: Ledger, monkeypatch: pytest.MonkeyPatch
) -> None:
    def hash_then_change(path: Path) -> Digest:
        digest = hash_file(path)
        path.write_bytes(b"changed")
        return digest

    monkeypatch.setattr("taller_ledger.cli.hash_file", hash_then_change)
    assert "changed" in ledger.refused(*ledger.words())
    assert ledger.files() == []


def test_files_that_cannot_be_used_are_refused(ledger: Ledger) -> None:
    key = ledger.add()
    before = ledger.files()
    options = ledger.words()[2:]
    ledger.refused("add", ledger.folder / "absent", *options)
    ledger.refused("add", ledger.folder, *options)
    ledger.refused("get", key, ledger.folder / "absent" / "out")
    (ledger.folder / "folder").mkdir()
    ledger.refused("get", key, ledger.folder / "folder")
    assert ledger.files() == before


def test_unknown_and_unsuitable_ids_are_refused(ledger: Ledger) -> None:
    run = add_run(ledger, ledger.add())
    out = ledger.folder / "out"
    for bad in (ABSENT, "sha256:../x", "x\ny"):
        ledger.refused("show", bad)
        ledger.refused("get", bad, out)
    assert ledger.refused("show", ABSENT) == f"error: not in the ledger: {ABSENT}\n"
    assert "not an artifact" in ledger.refused("get", run, out)
    assert not out.exists()


def test_damage_is_refused(ledger: Ledger) -> None:
    key = ledger.add()
    ledger.add(name="another")
    out = ledger.folder / "out"
    out.write_bytes(b"keep me")
    (content,) = ledger.files("objects")
    content.write_bytes(b"damaged")
    assert "corrupt" in ledger.refused("get", key, out)
    content.unlink()
    assert "not in the ledger" in ledger.refused("get", key, out)
    assert out.read_bytes() == b"keep me"
    ledger.record(key).write_bytes(b"{}")
    assert "corrupt" in ledger.refused("show", key)
    assert "corrupt" in ledger.refused("list")


def test_reading_an_absent_ledger_creates_nothing(ledger: Ledger) -> None:
    assert ledger.good("list") == ""
    ledger.refused("show", ABSENT)
    ledger.refused("get", ABSENT, ledger.folder / "out")
    assert list(ledger.folder.iterdir()) == []


@pytest.mark.parametrize(
    "words",
    [[], ["film"], ["show"], ["add", "x"], ["list", "--ledger", "x"], ["list", "--nam", "a"]],
)
def test_wrong_usage_exits_with_2(words: list[str]) -> None:
    with pytest.raises(SystemExit) as caught:
        main(words)
    assert caught.value.code == 2


def test_the_command_is_declared_and_uses_the_default_folder(
    ledger: Ledger, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = Path(__file__).parent.parent / "pyproject.toml"
    scripts = tomllib.loads(project.read_text(encoding="utf-8"))["project"]["scripts"]
    assert scripts == {"taller-ledger": "taller_ledger.cli:main"}
    monkeypatch.chdir(ledger.folder)
    assert main(ledger.words()) == 0
    assert (ledger.folder / ".ledger" / "objects").is_dir()


def test_a_file_in_place_of_the_records_is_not_called_empty(ledger: Ledger) -> None:
    ledger.root.mkdir()
    (ledger.root / "records").write_bytes(b"in the way")
    ledger.refused("list")


def test_streams_that_do_not_exist_are_no_error(
    ledger: Ledger, monkeypatch: pytest.MonkeyPatch
) -> None:
    key = ledger.add()
    out = ledger.folder / "out"
    monkeypatch.setattr(sys, "stdout", None)
    monkeypatch.setattr(sys, "stderr", None)
    assert main(["--ledger", str(ledger.root), "get", key, str(out)]) == 0
    assert out.read_bytes() == b"text"
    assert main(["--ledger", str(ledger.root), "show", ABSENT]) == 1


@pytest.mark.parametrize("encoding", ["cp1252", "ascii", "utf-16"])
def test_output_is_utf_8_whatever_the_console_uses(ledger: Ledger, encoding: str) -> None:
    key = ledger.add(version="caf\u00e9 \u65e5\u672c")
    command = [sys.executable, "-c", START, "--ledger", str(ledger.root)]
    env = os.environ | {"PYTHONIOENCODING": encoding, "PYTHONUTF8": "0"}
    listed = subprocess.run([*command, "list"], env=env, capture_output=True, check=True)
    assert listed.stdout == f"{key}\tdocument\teu-ai-act\tcaf\u00e9 \u65e5\u672c\n".encode()
    absent = [*command, "get", key, str(ledger.folder / "\u65e5" / "out")]
    failed = subprocess.run(absent, env=env, capture_output=True, check=False)
    assert failed.returncode == 1
    assert failed.stderr.decode().startswith("error: ")
    assert "\u65e5" in failed.stderr.decode()


def test_a_closed_output_is_one_error_line(ledger: Ledger) -> None:
    ledger.add()
    reader, writer = os.pipe()
    os.close(reader)
    command = [sys.executable, "-c", START, "--ledger", str(ledger.root), "list"]
    try:
        done = subprocess.run(command, stdout=writer, stderr=subprocess.PIPE, check=False)
    finally:
        os.close(writer)
    assert done.returncode == 1
    assert done.stderr.startswith(b"error: ")
    assert len(done.stderr.splitlines()) == 1
