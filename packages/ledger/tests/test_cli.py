from __future__ import annotations

import os
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest
from taller_ledger import Digest, ObjectStore, RecordStore
from taller_ledger.cli import main

if TYPE_CHECKING:
    from collections.abc import Callable

    Make = Callable[..., Any]

FACTS = ("--type", "document", "--licence", "MIT", "--media-type", "text/plain")


class Cli:
    def __init__(self, folder: Path, capsys: pytest.CaptureFixture[str]) -> None:
        self.folder, self.capsys = folder, capsys
        self.ledger = folder / "ledger"
        self.file = folder / "caf\u00e9.txt"
        self.file.write_text("text")

    def __call__(self, *arguments: str) -> tuple[int, str, str]:
        code = main(["--ledger", str(self.ledger), *arguments])
        out, err = self.capsys.readouterr()
        return code, out, err

    def add(self, name: str = "law", version: str = "1", *more: str) -> tuple[int, str, str]:
        return self("add", str(self.file), *FACTS, "--name", name, "--version", version, *more)

    def refused(self, *arguments: str) -> None:
        code, out, err = self(*arguments)
        assert (code, out) == (1, "")
        assert err.startswith("error:")
        assert err.count("\n") == 1
        assert err.endswith("\n")


@pytest.fixture
def cli(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> Cli:
    return Cli(tmp_path, capsys)


def test_add_stores_content_and_record_and_get_returns_it(cli: Cli) -> None:
    code, out, err = cli.add()
    assert (code, err) == (0, "")
    key = Digest(out.strip())
    record = RecordStore(cli.ledger / "records").load(key)
    assert ObjectStore(cli.ledger).has(record.content.digest)  # type: ignore[union-attr]
    assert record.content.size == 4  # type: ignore[union-attr]
    assert cli.add() == (0, out, "")
    target = cli.folder / "copy.txt"
    assert cli("get", key, str(target)) == (0, "", "")
    assert target.read_text() == "text"


def test_show_prints_the_record_as_it_is_stored(cli: Cli) -> None:
    key = cli.add(version="caf\u00e9")[1].strip()
    stored = (cli.ledger / "records" / key[7:9] / f"{key[9:]}.json").read_text("utf-8")
    assert cli("show", key) == (0, stored + "\n", "")


def test_list_is_sorted_and_filtered(cli: Cli) -> None:
    keys = {(n, v): cli.add(n, v)[1].strip() for n, v in [("b", "1"), ("a", "2"), ("a", "10")]}
    lines = [f"{keys[n, v]}\tdocument\t{n}\t{v}\n" for n, v in sorted(keys)]
    assert cli("list") == (0, "".join(lines), "")
    assert cli("list", "--name", "b") == (0, lines[-1], "")
    assert cli("list", "--name", "c") == (0, "", "")


def test_list_keeps_one_line_for_each_artifact(cli: Cli) -> None:
    cli.add(version="1\t2\n3")
    _, out, _ = cli("list")
    assert out.count("\n") == 1
    assert out.count("\t") == 3


def test_list_of_an_absent_ledger_creates_nothing(cli: Cli) -> None:
    assert cli("list") == (0, "", "")
    assert not cli.ledger.exists()


def test_versions_can_replace_several_others(cli: Cli) -> None:
    old = [cli.add(version=v)[1].strip() for v in ("1", "2")]
    code, out, _ = cli.add("law", "3", "--supersedes", old[0], "--supersedes", old[1])
    assert code == 0
    record = RecordStore(cli.ledger / "records").load(Digest(out.strip()))
    assert record.supersedes == tuple(sorted(old))  # type: ignore[union-attr]


def test_a_refused_record_leaves_no_content(cli: Cli) -> None:
    absent = "sha256:" + "0" * 64
    for arguments in (
        ("Bad Name", "1"),
        ("law", " "),
        ("law", "1", "--supersedes", absent),
        ("law", "1", "--supersedes", "junk"),
        ("law", "1", "--type", "film"),
    ):
        cli.refused(
            "add", str(cli.file), *FACTS, "--name", arguments[0], "--version", *arguments[1:]
        )
        assert not [p for p in cli.ledger.rglob("*") if p.is_file()]


def test_a_refused_record_keeps_content_that_was_already_there(cli: Cli) -> None:
    key = Digest(cli.add()[1].strip())
    cli.refused("add", str(cli.file), *FACTS, "--name", "Bad", "--version", "1")
    assert cli("get", key, str(cli.folder / "copy"))[0] == 0


def test_errors_are_one_line(cli: Cli, run: Make) -> None:
    key = Digest(cli.add()[1].strip())
    made = RecordStore(cli.ledger / "records").add(run([key]))
    copy = str(cli.folder / "copy")
    absent = "sha256:" + "0" * 64
    cli.refused("add", str(cli.folder / "absent"), *FACTS, "--name", "a", "--version", "1")
    cli.refused("add", str(cli.folder), *FACTS, "--name", "a", "--version", "1")
    for bad in (absent, "junk"):
        cli.refused("show", bad)
        cli.refused("get", bad, copy)
    cli.refused("get", made, copy)
    cli.refused("get", key, str(cli.folder / "no" / "folder"))
    for path in (cli.ledger / "objects").rglob("*"):
        if path.is_file():
            path.write_text("bent")
    cli.refused("get", key, copy)
    record = cli.ledger / "records" / key[7:9] / f"{key[9:]}.json"
    record.write_text("bent")
    cli.refused("show", key)
    cli.refused("list")


@pytest.mark.parametrize(
    "arguments", [[], ["bogus"], ["show"], ["add", "x"], ["list", "--nam", "a"]]
)
def test_wrong_usage_returns_two(cli: Cli, arguments: list[str]) -> None:
    code, out, err = cli(*arguments)
    assert (code, out) == (2, "")
    assert err


def test_output_is_utf8_on_any_console(cli: Cli) -> None:
    key = cli.add(version="Ẹ̀rí")[1].strip()
    script = "import sys; from taller_ledger.cli import main; sys.exit(main())"
    for arguments, code in ((["list"], 0), (["show", key], 0), (["show", "Ẹ̀rí"], 1)):
        result = subprocess.run(
            [sys.executable, "-c", script, "--ledger", str(cli.ledger), *arguments],
            capture_output=True,
            check=False,
            env=os.environ | {"PYTHONIOENCODING": "cp1252", "PYTHONUTF8": "0"},
        )
        assert result.returncode == code
        text = (result.stdout + result.stderr).decode("utf-8")
        assert "\r" not in text
        assert "Ẹ̀rí" in text or code


def test_the_package_installs_the_command() -> None:
    project = tomllib.loads((Path(__file__).parents[1] / "pyproject.toml").read_text("utf-8"))
    assert project["project"]["scripts"] == {"taller-ledger": "taller_ledger.cli:main"}
