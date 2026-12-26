"""Run the same checks locally and in CI: python scripts/check.py [step ...]."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REPORTS = ROOT / "reports"


def run(*command: str) -> None:
    """Run one command from the repository root and stop on failure."""
    executable = shutil.which(command[0])
    if executable is None:
        raise SystemExit(f"{command[0]} is not installed")
    print("$", " ".join(command), flush=True)
    result = subprocess.run([executable, *command[1:]], cwd=ROOT, check=False)
    if result.returncode != 0:
        raise SystemExit(result.returncode)


def members() -> list[Path]:
    """Return every workspace member that holds Python code."""
    return sorted(p.parent for g in ("packages", "tools") for p in ROOT.glob(f"{g}/*/src"))


def lint() -> None:
    """Check style and formatting."""
    run("ruff", "check", ".")
    run("ruff", "format", "--check", ".")


def types() -> None:
    """Type-check each member on its own, so test modules can share names."""
    run("mypy", "scripts")
    for member in members():
        targets = [str(member / d) for d in ("src", "tests", "benchmarks") if (member / d).is_dir()]
        run("mypy", *targets)


def test() -> None:
    """Run the tests with the coverage floor from pyproject.toml."""
    run("pytest", "--cov", "--cov-report=term", "--cov-report=xml")


def claims() -> None:
    """Check that every subsystem states its claim, baseline and limits."""
    run("taller-gates", "claims")


def audit() -> None:
    """Check known vulnerabilities and licences, then write the SBOM."""
    REPORTS.mkdir(exist_ok=True)
    locked = REPORTS / "requirements.txt"
    export = ("uv", "export", "--frozen", "--all-packages", "--all-groups", "--no-emit-workspace")
    run(*export, "--quiet", "--format", "requirements-txt", "--output-file", str(locked))
    run("pip-audit", "--requirement", str(locked), "--require-hashes", "--disable-pip")
    lines = (ROOT / "licences-allowed.txt").read_text(encoding="utf-8").splitlines()
    allowed = ";".join(line for line in lines if line)
    own = [member.name for member in members()]
    ignored = [f"taller-{name}" for name in own]
    report = str(REPORTS / "licences.json")
    licences = ("pip-licenses", "--partial-match", "--allow-only", allowed, "--format=json")
    run(*licences, f"--output-file={report}", "--ignore-packages", *ignored)
    run("cyclonedx-py", "environment", "--output-file", str(REPORTS / "sbom.cdx.json"))


STEPS = {"lint": lint, "types": types, "test": test, "claims": claims, "audit": audit}


def main() -> None:
    """Run the named steps, or all of them."""
    chosen = sys.argv[1:] or list(STEPS)
    unknown = [name for name in chosen if name not in STEPS]
    if unknown:
        raise SystemExit(f"unknown step: {', '.join(unknown)}; choose from {', '.join(STEPS)}")
    for name in chosen:
        STEPS[name]()


if __name__ == "__main__":
    main()
