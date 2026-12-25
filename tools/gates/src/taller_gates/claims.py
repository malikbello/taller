"""Load, validate and reproduce the claim that each subsystem makes."""

from __future__ import annotations

import json
import math
import shutil
import subprocess
import tomllib
from dataclasses import dataclass, fields
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from pathlib import Path

STATUSES = ("planned", "done")
PLACEHOLDER = "TODO"
TEXT_KEYS = ("status", "claim", "metric", "baseline", "baseline_version")


class ClaimError(ValueError):
    """A claim is missing, malformed or not reproducible."""


@dataclass(frozen=True, slots=True)
class Claim:
    """One measured statement about one subsystem."""

    item: int
    status: str
    claim: str
    metric: str
    baseline: str
    baseline_version: str
    command: tuple[str, ...]
    value: float
    baseline_value: float
    tolerance: float


def load_items(root: Path) -> dict[int, str]:
    """Return item number to package name from items.toml."""
    data = tomllib.loads((root / "items.toml").read_text(encoding="utf-8"))
    return {int(item["number"]): str(item["package"]) for item in data["item"]}


def load_claim(package: Path) -> Claim:
    """Read one claim.toml, refusing missing, unknown or wrongly typed keys."""
    path = package / "claim.toml"
    if not path.is_file():
        raise ClaimError(f"{package.name}: claim.toml is missing")
    data: dict[str, Any] = tomllib.loads(path.read_text(encoding="utf-8"))
    expected = {field.name for field in fields(Claim)}
    if data.keys() != expected:
        different = ", ".join(sorted(data.keys() ^ expected))
        raise ClaimError(f"{package.name}: missing or unknown keys: {different}")
    wrong = [key for key in TEXT_KEYS if not isinstance(data[key], str)]
    if wrong:
        raise ClaimError(f"{package.name}: must be text: {', '.join(wrong)}")
    try:
        return Claim(
            item=int(data["item"]),
            status=data["status"],
            claim=data["claim"],
            metric=data["metric"],
            baseline=data["baseline"],
            baseline_version=data["baseline_version"],
            command=tuple(str(part) for part in data["command"]),
            value=float(data["value"]),
            baseline_value=float(data["baseline_value"]),
            tolerance=float(data["tolerance"]),
        )
    except (TypeError, ValueError) as error:
        raise ClaimError(f"{package.name}: {error}") from error


def problems(package: Path, items: dict[int, str]) -> list[str]:
    """List everything that stops one subsystem from passing the gate."""
    try:
        claim = load_claim(package)
    except ClaimError as error:
        return [str(error)]
    found = []
    if items.get(claim.item) != package.name:
        found.append(f"item {claim.item} does not name this package in items.toml")
    if claim.status not in STATUSES:
        found.append(f"status must be one of {', '.join(STATUSES)}")
    if not claim.baseline:
        found.append("baseline is empty")
    limits = package / "NOT_CLAIMED.md"
    text = limits.read_text(encoding="utf-8").strip() if limits.is_file() else ""
    if not text:
        found.append("NOT_CLAIMED.md is missing or empty")
    if claim.status == "done":
        found += [
            f"{name} is empty"
            for name in ("claim", "metric", "baseline_version", "command")
            if not getattr(claim, name)
        ]
        if PLACEHOLDER in text:
            found.append("NOT_CLAIMED.md still holds a placeholder")
        if not all(math.isfinite(n) for n in (claim.value, claim.baseline_value)):
            found.append("value and baseline_value must be finite numbers")
        if not 0 <= claim.tolerance < 1:
            found.append("tolerance must be at least 0 and below 1")
    return [f"{package.name}: {problem}" for problem in found]


def check_all(root: Path) -> list[str]:
    """Check every package that exists."""
    items = load_items(root)
    packages = sorted(p.parent for p in (root / "packages").glob("*/pyproject.toml"))
    return [problem for package in packages for problem in problems(package, items)]


def reproduce(root: Path, name: str) -> dict[str, float]:
    """Run a claim's command and compare the numbers it prints with the stated ones."""
    claim = load_claim(root / "packages" / name)
    if claim.status != "done":
        raise ClaimError(f"{name}: status is {claim.status}, so there is nothing to reproduce")
    executable = shutil.which(claim.command[0]) if claim.command else None
    if executable is None:
        raise ClaimError(f"{name}: the command cannot be found")
    result = subprocess.run(  # noqa: S603 - the command comes from a reviewed file in this repo
        [executable, *claim.command[1:]], cwd=root, capture_output=True, text=True, check=False
    )
    if result.returncode != 0:
        raise ClaimError(f"{name}: the command failed\n{result.stderr[-2000:]}")
    try:
        printed = json.loads(result.stdout.strip().splitlines()[-1])
        measured = {key: float(printed[key]) for key in ("value", "baseline_value")}
    except (IndexError, KeyError, TypeError, ValueError) as error:
        raise ClaimError(f"{name}: the last line printed is not the expected JSON") from error
    for key, number in measured.items():
        stated = getattr(claim, key)
        if not math.isclose(number, stated, rel_tol=claim.tolerance, abs_tol=1e-12):
            raise ClaimError(f"{name}: {key} is stated as {stated} but measured as {number}")
    return measured
