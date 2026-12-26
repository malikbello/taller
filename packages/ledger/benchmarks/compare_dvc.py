# /// script
# requires-python = ">=3.13,<3.14"
# dependencies = ["dvc==3.68.0", "taller-ledger"]
#
# [tool.uv.sources]
# taller-ledger = { path = "..", editable = true }
# ///
"""Damage stored EU laws and count how much of it the ledger and DVC notice.

PLAN.md holds the rules and was written before the first full run. The last line printed is JSON.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import shutil
import stat
import subprocess
import sys
import tempfile
import urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from extract_text import extract
from taller_ledger.audit import audit
from taller_ledger.records import Artifact, Code, Content, Environment, Link, RecordStore, Run
from taller_ledger.store import Digest, ObjectStore, hash_file

HERE = Path(__file__).resolve().parent
SOURCE = "https://publications.europa.eu/resource/celex/"
SHORTEST = 3
SEED = 14
KINDS = ("flip", "cut", "empty", "delete", "swap")
PLACES = ("content", "metadata")
TOOLS = ("ledger", "dvc_in_place", "dvc_fresh_clone")

Finding = dict[str, str]
Checks = tuple[tuple[str, ...], ...]
Clean = dict[str, tuple[int, str]]


def download(folder: Path, laws: dict[str, str]) -> list[Path]:
    """Fetch every law that is not in the folder yet and check each against its digest."""
    folder.mkdir(parents=True, exist_ok=True)
    pages = []
    for celex, digest in laws.items():
        page = folder / f"{celex}.html"
        if not page.is_file():
            headers = {"Accept": "application/xhtml+xml", "Accept-Language": "eng"}
            request = urllib.request.Request(SOURCE + celex, headers=headers)  # noqa: S310
            with urllib.request.urlopen(request, timeout=60) as reply:  # noqa: S310
                page.write_bytes(reply.read())
        found = hashlib.sha256(page.read_bytes()).hexdigest()
        if found != digest:
            raise SystemExit(f"{celex} is not the text this comparison was made with: {found}")
        pages.append(page)
    return pages


def build_ledger(root: Path, pages: list[Path], work: Path) -> None:
    """Store every law, the text taken from it, and the run that made the text."""
    objects, records = ObjectStore(root), RecordStore(root / "records")
    script = hash_file(HERE / "extract_text.py")

    def add(path: Path, kind: str, media: str) -> Digest:
        content = Content(digest=objects.put(path), size=path.stat().st_size, media_type=media)
        item = Artifact(
            type=kind,
            name=f"celex-{path.stem.lower()}",
            version="1",
            content=content,
            licence="CC-BY-4.0",
        )
        return records.add(item)

    for page in pages:
        text = work / f"{page.stem}.txt"
        extract(page, text, SHORTEST)
        run = Run(
            inputs=(Link(role="page", id=add(page, "dataset", "application/xhtml+xml")),),
            outputs=(Link(role="text", id=add(text, "dataset", "text/plain")),),
            command=("python", "extract_text.py", f"{page.name}", text.name, str(SHORTEST)),
            code=Code(
                repository="https://github.com/malikbello/taller", commit="0" * 40, dirty=False
            ),
            settings={"shortest": SHORTEST},
            seed=None,
            environment=Environment(lock=script, python="3.13", platform="any", hardware="cpu"),
            sources=(SOURCE + page.stem,),
            started="2026-12-26T00:00:00Z",
            ended="2026-12-26T00:00:01Z",
            status="succeeded",
        )
        records.add(run)


def call(folder: Path, home: Path, *command: str) -> tuple[int, str]:
    """Run one command with settings that ignore this computer's own Git and DVC setup."""
    # A Git hook, for one, sets GIT_DIR, which would send these commands to another repository.
    own = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "DVC_", "XDG_"))}
    env = own | {
        "XDG_CONFIG_HOME": str(home / "xdg"),
        "DVC_NO_ANALYTICS": "1",
        "DVC_SITE_CACHE_DIR": str(home / "site"),
        "DVC_GLOBAL_CONFIG_DIR": str(home / "global"),
        "DVC_SYSTEM_CONFIG_DIR": str(home / "system"),
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
    }
    full = [sys.executable, "-m", *command] if command[0] == "dvc" else list(command)
    result = subprocess.run(
        full,
        cwd=folder,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    return result.returncode, result.stdout + result.stderr


def need(folder: Path, home: Path, *command: str) -> None:
    """Run one command that has to work."""
    code, output = call(folder, home, *command)
    if code:
        raise SystemExit(f"{' '.join(command)} failed:\n{output}")


def build_dvc(root: Path, pages: list[Path]) -> None:
    """Do the same with DVC and Git, with a remote that checks what it hands out."""
    repo, home = root / "repo", root / "home"
    (repo / "pages").mkdir(parents=True)
    (repo / "texts").mkdir()
    for page in pages:
        shutil.copy(page, repo / "pages")
    shutil.copy(HERE / "extract_text.py", repo)
    names = "".join(f"      - '{page.stem}'\n" for page in pages)
    (repo / "params.yaml").write_text(f"shortest: {SHORTEST}\n", encoding="utf-8", newline="\n")
    (repo / "dvc.yaml").write_text(
        f"stages:\n  extract:\n    foreach:\n{names}    do:\n"
        "      cmd: python extract_text.py pages/${item}.html texts/${item}.txt ${shortest}\n"
        "      deps: [extract_text.py, 'pages/${item}.html']\n"
        "      params: [shortest]\n"
        "      outs: ['texts/${item}.txt']\n",
        encoding="utf-8",
        newline="\n",
    )
    need(repo, home, "git", "init", "-q", "-b", "main")
    need(repo, home, "git", "config", "user.name", "comparison")
    need(repo, home, "git", "config", "user.email", "comparison@example.com")
    need(repo, home, "git", "config", "gc.auto", "0")
    need(repo, home, "dvc", "init", "-q")
    need(repo, home, "dvc", "remote", "add", "-q", "-d", "store", "../store")
    need(repo, home, "dvc", "remote", "modify", "store", "verify", "true")
    need(repo, home, "dvc", "add", "-q", *(f"pages/{page.name}" for page in pages))
    need(repo, home, "dvc", "repro", "-q")
    need(repo, home, "dvc", "push", "-q")
    need(repo, home, "git", "add", "-A")
    need(repo, home, "git", "commit", "-q", "-m", "Laws and their texts")


def damage(path: Path, kind: str, other: Path, dice: random.Random) -> None:
    """Change a stored file the way a failing disk would: its times and mode stay as they were."""
    before = path.stat()
    path.chmod(stat.S_IWRITE | stat.S_IREAD)
    data = bytearray(path.read_bytes())
    if kind == "delete":
        path.unlink()
        return
    if kind == "flip":
        data[dice.randrange(len(data))] ^= 1 << dice.randrange(8)
    elif kind == "swap":
        data = bytearray(other.read_bytes())
    else:
        del data[len(data) // 2 if kind == "cut" else 0 :]
    path.write_bytes(data)
    os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
    path.chmod(stat.S_IMODE(before.st_mode))


def remove(folder: Path) -> None:
    """Delete a folder of this comparison, which holds read-only files."""
    for path in folder.rglob("*"):
        if path.is_file():
            path.chmod(stat.S_IWRITE | stat.S_IREAD)
    shutil.rmtree(folder)


def pick(files: list[Path], dice: random.Random) -> tuple[Path, Path]:
    """Return the file to damage and another one, for a swap."""
    first, second = dice.sample(sorted(files), 2)
    return first, second


def try_ledger(root: Path, place: str, kind: str, dice: random.Random) -> str:
    """Damage one file of the ledger and return the first problem that the audit reports."""
    objects = ObjectStore(root)
    if kind != "none":
        pattern = "objects/*/*" if place == "content" else "records/*/*.json"
        target, other = pick(list(root.glob(pattern)), dice)
        damage(target, kind, other, dice)
    return next((problem.kind for problem in audit(root / "records", objects)), "")


def git_files(repo: Path, home: Path) -> list[Path]:
    """Return the Git objects that hold what DVC and the user wrote about the data."""
    _, listing = call(repo, home, "git", "ls-tree", "-r", "HEAD")
    names = [line.split() for line in listing.splitlines()]
    kept = [
        blob
        for _, _, blob, name in names
        if name.endswith(".dvc") or name in {"dvc.lock", "dvc.yaml", "params.yaml"}
    ]
    return [repo / ".git/objects" / blob[:2] / blob[2:] for blob in kept]


def damage_dvc(root: Path, place: str, kind: str, dice: random.Random) -> None:
    """Damage one stored file. Content is damaged alike in the cache and in the remote."""
    if place == "metadata":
        target, other = pick(git_files(root / "repo", root / "home"), dice)
        damage(target, kind, other, dice)
        return
    remote, cache = root / "store/files/md5", root / "repo/.dvc/cache/files/md5"
    target, other = pick(list(remote.glob("*/*")), dice)
    damage(target, kind, other, dice)
    twin = cache / target.relative_to(remote)
    if kind == "delete":
        damage(twin, kind, twin, dice)
    else:
        damage(twin, "swap", target, dice)


# Every way these tools have to check a project where it is. The Git checks come first, because
# "dvc data status" can wait for ever when a Git object is damaged.
IN_PLACE = (
    ("git", "status", "--porcelain"),
    ("git", "fsck", "--full"),
    ("dvc", "status"),
    ("dvc", "status", "--cloud"),
    ("dvc", "data", "status", "--granular"),
)
CLONE = ("git", "clone", "-q", "--no-local", "../repo", ".")
FRESH = (CLONE, ("dvc", "pull"), ("dvc", "status"))


def notices(folder: Path, home: Path, checks: Checks, clean: Clean) -> str:
    """Return the first check whose result differs from that of a sound project, or nothing.

    A sound project comes first: its results are kept in clean.
    """
    for command in checks:
        name = " ".join(command[:3])
        result = call(folder, home, *command)
        if clean.setdefault(name, result) != result:
            return name
    return ""


def report(results: list[tuple[str, str, Finding]], repeats: int) -> None:
    """Print the counts, unless a check reported a problem in a sound project."""
    alarms = [found for _, kind, found in results if kind == "none" and any(found.values())]
    if alarms:
        raise SystemExit(f"a check reports a problem in a sound project: {alarms}")
    results = [result for result in results if result[1] != "none"]
    counts = Counter((p, k, tool) for p, k, found in results for tool in TOOLS if found[tool])
    print(f"{'damage':20}" + "".join(f"{tool:>20}" for tool in TOOLS) + f"{'trials':>8}")
    for place in PLACES:
        for kind in KINDS:
            row = "".join(f"{counts[place, kind, tool]:>20}" for tool in TOOLS)
            print(f"{place + ' ' + kind:20}{row}{repeats:>8}")
    first = Counter((tool, found[tool]) for *_, found in results for tool in TOOLS)
    for (tool, check), number in sorted(first.items()):
        print(f"{tool}: {check or 'nothing'} {number}")
    share = {tool: sum(bool(f[tool]) for *_, f in results) / len(results) for tool in TOOLS}
    numbers = {
        "value": share["ledger"],
        "baseline_value": share["dvc_in_place"],
        "dvc_fresh_clone": share["dvc_fresh_clone"],
        "trials": len(results),
    }
    print(json.dumps(numbers))


def main() -> None:
    """Run every trial and print the counts."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--laws", type=Path, default=HERE / "laws.json")
    parser.add_argument("--pages", type=Path, default=HERE / ".pages")
    parser.add_argument("--repeats", type=int, default=10)
    parser.add_argument("--workers", type=int, default=min(8, os.cpu_count() or 1))
    args = parser.parse_args()
    pages = download(args.pages, json.loads(args.laws.read_text(encoding="utf-8")))
    base = Path(tempfile.mkdtemp(prefix="compare-dvc-"))
    try:
        (base / "work").mkdir()
        build_ledger(base / "ledger", pages, base / "work")
        build_dvc(base / "dvc", pages)
        clean: Clean = {}

        def trial(name: str, place: str, kind: str) -> tuple[str, str, Finding]:
            folder = base / name
            shutil.copytree(base / "ledger", folder / "ledger")
            shutil.copytree(base / "dvc", folder / "dvc")
            dice = random.Random(f"{SEED} {name}")  # noqa: S311
            found = {"ledger": try_ledger(folder / "ledger", place, kind, dice)}
            root, home = folder / "dvc", folder / "dvc/home"
            if kind != "none":
                damage_dvc(root, place, kind, dice)
            (root / "fresh").mkdir()
            found["dvc_in_place"] = notices(root / "repo", home, IN_PLACE, clean)
            found["dvc_fresh_clone"] = notices(root / "fresh", home, FRESH, clean)
            remove(folder)
            return place, kind, found

        trial("sound", "content", "none")
        failing = [f"{name}: {output}" for name, (code, output) in clean.items() if code]
        if failing:
            raise SystemExit(f"a check fails on a sound project: {failing}")
        plan = [(f"sound-{number}", "content", "none") for number in range(args.repeats)]
        plan += [
            (f"{place}-{kind}-{number}", place, kind)
            for place in PLACES
            for kind in KINDS
            for number in range(args.repeats)
        ]
        with ThreadPoolExecutor(args.workers) as pool:
            results = list(pool.map(lambda job: trial(*job), plan))
    finally:
        remove(base)
    report(results, args.repeats)


if __name__ == "__main__":
    main()
