from __future__ import annotations

import json
import sys
from typing import TYPE_CHECKING

import pytest
from taller_gates.claims import ClaimError, check_all, load_claim, reproduce
from taller_gates.cli import main

if TYPE_CHECKING:
    from pathlib import Path

PRINT = "import json; print('log line'); print(json.dumps({'value': 2.0, 'baseline_value': 1.0}))"


def write(root: Path, *, limits: str = "No claim about scale.", **changes: object) -> Path:
    package = root / "packages" / "ledger"
    package.mkdir(parents=True, exist_ok=True)
    (root / "items.toml").write_text('[[item]]\nnumber = 14\npackage = "ledger"\n', "utf-8")
    (package / "pyproject.toml").write_text("", "utf-8")
    (package / "NOT_CLAIMED.md").write_text(limits, "utf-8")
    values: dict[str, object] = {
        "item": 14,
        "status": "done",
        "claim": "Twice as fast.",
        "metric": "speed ratio",
        "baseline": "DVC",
        "baseline_version": "3.68.0",
        "command": [sys.executable, "-c", PRINT],
        "value": 2.0,
        "baseline_value": 1.0,
        "tolerance": 0.05,
    }
    values |= changes
    lines = [f"{key} = {json.dumps(value)}" for key, value in values.items() if value is not None]
    (package / "claim.toml").write_text("\n".join(lines), "utf-8")
    return package


def test_a_complete_claim_passes_and_reproduces(tmp_path: Path) -> None:
    write(tmp_path)
    assert check_all(tmp_path) == []
    assert reproduce(tmp_path, "ledger") == {"value": 2.0, "baseline_value": 1.0}
    assert main(["--root", str(tmp_path), "claims"]) == 0
    assert main(["--root", str(tmp_path), "reproduce", "ledger"]) == 0


def test_a_planned_claim_may_be_blank_but_not_reproduced(tmp_path: Path) -> None:
    write(tmp_path, status="planned", claim="", metric="", baseline_version="", command=[])
    assert check_all(tmp_path) == []
    with pytest.raises(ClaimError, match="nothing to reproduce"):
        reproduce(tmp_path, "ledger")


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"claim": ""}, "claim is empty"),
        ({"metric": ""}, "metric is empty"),
        ({"baseline": ""}, "baseline is empty"),
        ({"baseline_version": ""}, "baseline_version is empty"),
        ({"command": []}, "command is empty"),
        ({"item": 3}, "item 3 does not name this package"),
        ({"status": "nearly"}, "status must be one of"),
        ({"tolerance": 1.5}, "tolerance must be"),
        ({"metric": None}, "missing or unknown keys: metric"),
        ({"extra": 1}, "missing or unknown keys: extra"),
        ({"value": "fast"}, "could not convert"),
        ({"claim": 5}, "must be text: claim"),
        ({"limits": " "}, "NOT_CLAIMED.md is missing or empty"),
        ({"limits": "TODO"}, "still holds a placeholder"),
    ],
)
def test_an_incomplete_claim_is_rejected(
    tmp_path: Path, changes: dict[str, object], message: str
) -> None:
    write(tmp_path, **changes)  # type: ignore[arg-type]
    assert any(message in problem for problem in check_all(tmp_path))
    assert main(["--root", str(tmp_path), "claims"]) == 1


def test_infinite_numbers_are_rejected(tmp_path: Path) -> None:
    path = write(tmp_path) / "claim.toml"
    path.write_text(path.read_text("utf-8").replace("\nvalue = 2.0", "\nvalue = inf"), "utf-8")
    assert any("finite" in problem for problem in check_all(tmp_path))


def test_a_missing_claim_file_is_rejected(tmp_path: Path) -> None:
    package = write(tmp_path)
    (package / "claim.toml").unlink()
    with pytest.raises(ClaimError, match=r"claim\.toml is missing"):
        load_claim(package)


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"value": 3.0}, "stated as 3.0 but measured as 2.0"),
        ({"command": [sys.executable, "-c", "raise SystemExit('broken')"]}, "broken"),
        ({"command": [sys.executable, "-c", "print('no json')"]}, "not the expected JSON"),
        ({"command": [sys.executable, "-c", "pass"]}, "not the expected JSON"),
        ({"command": ["no-such-program"]}, "cannot be found"),
    ],
)
def test_a_claim_that_does_not_reproduce_fails(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    changes: dict[str, object],
    message: str,
) -> None:
    write(tmp_path, **changes)  # type: ignore[arg-type]
    assert main(["--root", str(tmp_path), "reproduce", "ledger"]) == 1
    assert message in capsys.readouterr().err
