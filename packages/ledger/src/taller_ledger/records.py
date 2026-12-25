"""Ledger records and the store that keeps them (decision record 0001)."""

from __future__ import annotations

import hashlib
import json
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, fields
from datetime import datetime
from typing import TYPE_CHECKING, Any

import rfc8785

from taller_ledger.store import (
    _DIGEST,
    CorruptObjectError,
    Digest,
    MissingObjectError,
    _temporary,
)

if TYPE_CHECKING:
    from pathlib import Path

_TYPES = frozenset(
    {"dataset", "document", "feature", "tokenizer", "checkpoint", "model", "index", "report"}
)
_NAME = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")
_TIME = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", re.ASCII)
# A drive letter stands alone, which keeps the "s:/" of a web address out.
_PERSONAL = re.compile(r"^[/~]|(?<![A-Za-z])[A-Za-z]:[\\/]|/home/|/Users/|\\Users\\")
_SAFE_INTEGER = 2**53 - 1


class RecordError(ValueError):
    """A record breaks a rule of the ledger format."""


@dataclass(frozen=True, slots=True, kw_only=True)
class Content:
    """The bytes that an artifact stands for."""

    digest: Digest
    size: int
    media_type: str


@dataclass(frozen=True, slots=True, kw_only=True)
class Artifact:
    """What something is."""

    type: str
    name: str
    version: str
    content: Content
    licence: str
    supersedes: tuple[Digest, ...] = ()

    def __post_init__(self) -> None:
        """Sort supersedes, so that its order never changes the ID."""
        object.__setattr__(self, "supersedes", tuple(sorted(self.supersedes)))


@dataclass(frozen=True, slots=True, kw_only=True)
class Link:
    """An artifact and the part it played in a run."""

    role: str
    id: Digest


@dataclass(frozen=True, slots=True, kw_only=True)
class Code:
    """The source code that a run used."""

    repository: str
    commit: str
    dirty: bool


@dataclass(frozen=True, slots=True, kw_only=True)
class Environment:
    """Where a run took place."""

    lock: Digest
    python: str
    platform: str
    hardware: str


@dataclass(frozen=True, slots=True, kw_only=True)
class Run:
    """How artifacts were made."""

    inputs: tuple[Link, ...]
    outputs: tuple[Link, ...]
    command: tuple[str, ...]
    code: Code
    settings: Mapping[str, object]
    seed: int | None
    environment: Environment
    sources: tuple[str, ...]
    started: str
    ended: str
    status: str


@dataclass(frozen=True, slots=True, kw_only=True)
class Check:
    """One test of an artifact and the report it produced."""

    name: str
    report: Digest
    passed: bool


@dataclass(frozen=True, slots=True, kw_only=True)
class Decision:
    """Why an artifact was or was not allowed into use."""

    artifact: Digest
    checks: tuple[Check, ...]
    outcome: str
    reason: str
    decided: str


Record = Artifact | Run | Decision

_PARTS = (Artifact, Run, Decision, Content, Link, Code, Environment, Check)


def _plain(value: object) -> object:
    """Turn records, mappings and tuples into dictionaries and lists."""
    if isinstance(value, _PARTS):
        return {field.name: _plain(getattr(value, field.name)) for field in fields(value)}
    if isinstance(value, Mapping):
        return {key: _plain(item) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [_plain(item) for item in value]
    return value


def _texts(value: object) -> list[str]:
    """Return every string in a plain value, including dictionary keys."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        value = [*value.keys(), *value.values()]
    if isinstance(value, list):
        return [text for item in value for text in _texts(item)]
    return []


def _require(*, met: bool, message: str) -> None:
    if not met:
        raise RecordError(message)


def _digest(value: str, field: str) -> None:
    _require(met=bool(_DIGEST.fullmatch(value)), message=f"{field}: malformed digest {value!r}")


def _filled(value: str, field: str) -> None:
    _require(met=bool(value.strip()), message=f"{field} is blank")


def _time(value: str, field: str) -> datetime:
    message = f"{field} is not a time like 2026-01-31T23:59:59Z: {value!r}"
    _require(met=bool(_TIME.fullmatch(value)), message=message)
    try:
        return datetime.fromisoformat(value)
    except ValueError as error:
        raise RecordError(message) from error


def _check_artifact(record: Artifact) -> None:
    _require(met=record.type in _TYPES, message=f"type is unknown: {record.type!r}")
    _require(met=bool(_NAME.fullmatch(record.name)), message=f"name is invalid: {record.name!r}")
    _filled(record.version, "version")
    _filled(record.licence, "licence")
    _filled(record.content.media_type, "media_type")
    _require(met=record.content.size >= 0, message="size is negative")
    _digest(record.content.digest, "content digest")
    repeated = len(set(record.supersedes)) != len(record.supersedes)
    _require(met=not repeated, message="supersedes has repeats")
    for old in record.supersedes:
        _digest(old, "supersedes digest")


def _check_run(record: Run) -> None:
    for field, links in (("inputs", record.inputs), ("outputs", record.outputs)):
        for link in links:
            _filled(link.role, f"{field} role")
            _digest(link.id, f"{field} digest")
    _digest(record.environment.lock, "environment lock digest")
    secure = all(source.startswith("https://") for source in record.sources)
    _require(met=secure, message="sources must start with https://")
    started = _time(record.started, "started")
    _require(met=_time(record.ended, "ended") >= started, message="ended is before started")
    known = record.status in {"succeeded", "failed"}
    _require(met=known, message=f"status is unknown: {record.status!r}")


def _check_decision(record: Decision) -> None:
    _digest(record.artifact, "artifact digest")
    _require(met=bool(record.checks), message="checks is empty")
    for check in record.checks:
        _filled(check.name, "checks name")
        _digest(check.report, "checks report digest")
    known = record.outcome in {"passed", "refused"}
    _require(met=known, message=f"outcome is unknown: {record.outcome!r}")
    earned = record.outcome != "passed" or all(check.passed for check in record.checks)
    _require(met=earned, message="outcome cannot be passed when a check failed")
    _filled(record.reason, "reason")
    _time(record.decided, "decided")


def _canonical(record: Record) -> bytes:
    """Validate a record and return its canonical bytes."""
    body: dict[str, object] = {"schema": 1, "kind": type(record).__name__.lower()}
    for field in fields(record):
        # One field at a time, so that an error can name it.
        try:
            value = _plain(getattr(record, field.name))
            rfc8785.dumps(value)  # type: ignore[arg-type]
        except (ValueError, TypeError, RecursionError) as error:
            message = f"{field.name} cannot be written as canonical JSON: {error}"
            raise RecordError(message) from error
        # Sources are web addresses, which have their own rule.
        if field.name != "sources":
            personal = any(_PERSONAL.search(text) for text in _texts(value))
            _require(met=not personal, message=f"{field.name} holds an absolute or home path")
        body[field.name] = value
    if isinstance(record, Artifact):
        _check_artifact(record)
    elif isinstance(record, Run):
        _check_run(record)
    else:
        _check_decision(record)
    return rfc8785.dumps(body)  # type: ignore[arg-type]


def _id(data: bytes) -> Digest:
    return Digest("sha256:" + hashlib.sha256(data).hexdigest())


def record_id(record: Record) -> Digest:
    """Validate a record and return the digest of its canonical form."""
    return _id(_canonical(record))


def _integer(text: str) -> int | float:
    """Read a large whole number as the float that it was written from."""
    number = int(text)
    return number if abs(number) <= _SAFE_INTEGER else float(text)


def _rebuild(data: dict[str, Any]) -> Record:
    """Turn parsed JSON back into its record class."""
    del data["schema"]
    kind = data.pop("kind")
    if kind == "artifact":
        data["content"] = Content(**data["content"])
        data["supersedes"] = tuple(data["supersedes"])
        return Artifact(**data)
    if kind == "run":
        for field in ("inputs", "outputs"):
            data[field] = tuple(Link(**link) for link in data[field])
        data["command"] = tuple(data["command"])
        data["sources"] = tuple(data["sources"])
        data["code"] = Code(**data["code"])
        data["environment"] = Environment(**data["environment"])
        return Run(**data)
    if kind == "decision":
        data["checks"] = tuple(Check(**check) for check in data["checks"])
        return Decision(**data)
    message = f"kind is unknown: {kind!r}"
    raise RecordError(message)


class RecordStore:
    """Records kept as one file each, named by their ID."""

    def __init__(self, root: Path) -> None:
        """Use the store at this root, which is created on the first add."""
        self._root = root

    def _path(self, digest: Digest) -> Path:
        _digest(digest, "id")
        name = digest.removeprefix("sha256:")
        return self._root / name[:2] / f"{name[2:]}.json"

    def add(self, record: Record) -> Digest:
        """Check a record and its references, store it and return its ID."""
        data = _canonical(record)
        self._check_references(record)
        digest = _id(data)
        target = self._path(digest)
        target.parent.mkdir(parents=True, exist_ok=True)
        with _temporary(target.parent) as copy:
            with copy.open("xb") as writer:
                writer.write(data)
                writer.flush()
                os.fsync(writer.fileno())
            try:
                copy.replace(target)
            except PermissionError:
                # Windows: another caller published it and it is now open.
                if not target.is_file():
                    raise
        return digest

    def _artifact(self, digest: Digest, field: str) -> Artifact:
        """Return the stored artifact that a field refers to."""
        try:
            found = self.load(digest)
        except MissingObjectError as error:
            message = f"{field} refers to a record that is not in the store: {digest}"
            raise RecordError(message) from error
        if not isinstance(found, Artifact):
            message = f"{field} refers to a record that is not an artifact: {digest}"
            raise RecordError(message)
        return found

    def _check_references(self, record: Record) -> None:
        if isinstance(record, Artifact):
            for old in record.supersedes:
                same = self._artifact(old, "supersedes").name == record.name
                _require(met=same, message="supersedes names an artifact with another name")
        elif isinstance(record, Run):
            for field, links in (("inputs", record.inputs), ("outputs", record.outputs)):
                for link in links:
                    self._artifact(link.id, field)
        else:
            self._artifact(record.artifact, "artifact")
            for check in record.checks:
                self._artifact(check.report, "report")

    def load(self, digest: Digest) -> Record:
        """Return the record with this ID.

        Raise MissingObjectError for an unknown ID, CorruptObjectError if the
        file has changed and RecordError if it does not hold a valid record.
        """
        path = self._path(digest)
        if not path.is_file():
            raise MissingObjectError(digest)
        data = path.read_bytes()
        if _id(data) != digest:
            message = f"corrupt record: {digest}"
            raise CorruptObjectError(message)
        message = f"not a ledger record: {digest}"
        try:
            record = _rebuild(json.loads(data, parse_int=_integer))
            exact = record_id(record) == digest
        except (KeyError, TypeError, AttributeError, ValueError) as error:
            raise RecordError(message) from error
        _require(met=exact, message=message)
        return record

    def ids(self) -> list[Digest]:
        """Return the IDs of all stored records in sorted order."""
        found = (
            Digest(f"sha256:{path.parent.name}{path.stem}")
            for path in self._root.glob("??/*.json")
            if path.is_file()
        )
        return sorted(digest for digest in found if _DIGEST.fullmatch(digest))
