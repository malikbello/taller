"""The comparison with DVC must be fair. DVC itself is not needed here."""

from __future__ import annotations

import hashlib
import json
import random
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "benchmarks"))

import compare_dvc


@pytest.fixture
def folders(tmp_path: Path) -> tuple[Path, Path]:
    for name in ("work", "home"):
        (tmp_path / name).mkdir()
    return tmp_path / "work", tmp_path / "home"


def test_commands_never_reach_another_repository(
    tmp_path: Path, folders: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    outside = tmp_path / "outside"
    subprocess.run(["git", "init", "-q", str(outside)], check=True)  # noqa: S607
    before = (outside / ".git/config").read_bytes()
    monkeypatch.setenv("GIT_DIR", str(outside / ".git"))
    compare_dvc.call(*folders, "git", "config", "user.name", "comparison")
    assert (outside / ".git/config").read_bytes() == before


def test_the_ignore_file_of_this_computer_has_no_effect(
    tmp_path: Path, folders: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "user/git").mkdir(parents=True)
    (tmp_path / "user/git/ignore").write_text("params.yaml\n", encoding="utf-8")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "user"))
    compare_dvc.need(*folders, "git", "init", "-q")
    (folders[0] / "params.yaml").write_text("shortest: 3\n", encoding="utf-8")
    assert "params.yaml" in compare_dvc.call(*folders, "git", "status", "--porcelain")[1]


def test_output_in_another_encoding_is_read(folders: tuple[Path, Path]) -> None:
    script = "import sys; sys.stdout.buffer.write(b'Jos\\xe9')"
    code, output = compare_dvc.call(*folders, sys.executable, "-c", script)
    assert code == 0
    assert output.startswith("Jos")


@pytest.mark.parametrize("kind", compare_dvc.KINDS)
def test_damage_changes_the_content_and_nothing_else(tmp_path: Path, kind: str) -> None:
    target, other = tmp_path / "target", tmp_path / "other"
    target.write_bytes(b"stored content")
    other.write_bytes(b"something else")
    target.chmod(0o444)
    before = target.stat()
    compare_dvc.damage(target, kind, other, random.Random(1))  # noqa: S311
    assert other.read_bytes() == b"something else"
    if kind == "delete":
        assert not target.exists()
        return
    after = target.stat()
    assert target.read_bytes() != b"stored content"
    assert (after.st_mtime_ns, after.st_mode) == (before.st_mtime_ns, before.st_mode)


def test_a_check_that_fails_on_a_sound_project_stops_the_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    laws = {}
    for name in ("A", "B"):
        data = f"<html><body><p>Law {name} text</p></body></html>".encode()
        (tmp_path / f"{name}.html").write_bytes(data)
        laws[name] = hashlib.sha256(data).hexdigest()
    (tmp_path / "laws.json").write_text(json.dumps(laws), encoding="utf-8")
    (tmp_path / "temp").mkdir()

    def build(root: Path, _pages: list[Path]) -> None:
        (root / "repo").mkdir(parents=True)
        (root / "home").mkdir()

    def call(_folder: Path, _home: Path, *command: str) -> tuple[int, str]:
        return (255, "ERROR") if command == ("dvc", "status") else (0, "")

    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / "temp"))
    monkeypatch.setattr(compare_dvc, "build_dvc", build)
    monkeypatch.setattr(compare_dvc, "call", call)
    options = ["--laws", str(tmp_path / "laws.json"), "--pages", str(tmp_path), "--repeats", "1"]
    monkeypatch.setattr(sys, "argv", ["compare_dvc", *options])
    with pytest.raises(SystemExit, match="fails on a sound project"):
        compare_dvc.main()
    assert not list((tmp_path / "temp").iterdir())
