"""Command line for the gates."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import TYPE_CHECKING

from taller_gates.claims import ClaimError, check_all, reproduce

if TYPE_CHECKING:
    from collections.abc import Sequence


def main(argv: Sequence[str] | None = None) -> int:
    """Run one gate and return a process exit code."""
    parser = argparse.ArgumentParser(prog="taller-gates", description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("claims", help="check every claim file")
    one = commands.add_parser("reproduce", help="re-run the command behind one claim")
    one.add_argument("package")
    args = parser.parse_args(argv)
    if args.command == "claims":
        found = check_all(args.root)
        sys.stdout.write("\n".join(found) + "\n" if found else "All claims are in order.\n")
        return 1 if found else 0
    try:
        measured = reproduce(args.root, args.package)
    except ClaimError as error:
        sys.stderr.write(f"{error}\n")
        return 1
    sys.stdout.write(f"{args.package}: reproduced {measured}\n")
    return 0
