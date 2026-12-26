"""Ledger records and the store that keeps them (decision record 0001)."""

from __future__ import annotations

import hashlib
import json
import os
import re
from collections.abc import Mapping
from contextlib import contextmanager
from dataclasses import dataclass, fields
from datetime import datetime
from typing import TYPE_CHECKING, Any, cast
from urllib.parse import parse_qsl, urlsplit

import rfc8785

from taller_ledger.store import (
    _DIGEST,
    CorruptObjectError,
    Digest,
    MissingObjectError,
    _temporary,
)

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

_TYPES = frozenset(
    {"dataset", "document", "feature", "tokenizer", "checkpoint", "model", "index", "report"}
)
_NAME = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")
_TIME = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", re.ASCII)
_COMMIT = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
# Paths in plain text. A drive letter stands alone, which keeps the "s:/" of a web address out.
_PERSONAL = re.compile(
    r"^[/~]"
    r"|(?<![A-Za-z])[A-Za-z]:[\\/]"
    r"|(?i:file:/)"
    r"|/home/|/Users/|\\Users\\"
    r"|\\\\[^\\\s]+\\"
    r"|~(?:[A-Za-z_][A-Za-z0-9_.-]*)?[\\/]"
    # After a separator. Two slashes after a colon are a web address.
    r"|(?<=[\s=:,;'\"(\[<>|&{`@])/[A-Za-z0-9_.]"
    r"|(?<=[\s=,;'\"(\[<>|&{`@])//[A-Za-z0-9_.]"
    # Joined to a one-letter option, such as -I/opt/include.
    r"|(?<!\S)-[A-Za-z]/[A-Za-z0-9_.]"
)
_ADDRESS = re.compile(r"https://[^\s\x00-\x1f\x7f]+")
_SECRET_WORDS = ("token", "key", "secret", "signature", "password", "credential")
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
        """Sort supersedes, so that its order never changes the ID.

        Values of the wrong type are left as they are, for validation to refuse.
        """
        if type(self.supersedes) is tuple and all(type(old) is str for old in self.supersedes):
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


def _exact(value: object, kind: type[object], field: str) -> None:
    """Refuse a value that is not exactly the declared type, so a bool is not an int."""
    _require(met=type(value) is kind, message=f"{field} must be {kind.__name__}")


def _exact_tuple(value: object, kind: type[object], field: str) -> None:
    """Refuse a value that is not a tuple of the declared item type."""
    _exact(value, tuple, field)
    for item in cast("tuple[object, ...]", value):
        _exact(item, kind, field)


def _text_keys(value: object, field: str) -> None:
    """Refuse a mapping with a key that is not a str, at any depth."""
    if isinstance(value, Mapping):
        for key, item in value.items():
            _exact(key, str, field)
            _text_keys(item, field)
    elif isinstance(value, list | tuple):
        for item in value:
            _text_keys(item, field)


def _check_links(links: object, field: str) -> None:
    _exact_tuple(links, Link, field)
    for link in cast("tuple[Link, ...]", links):
        _exact(link.role, str, "role")
        _exact(link.id, str, "id")


def _check_checks(checks: object) -> None:
    _exact_tuple(checks, Check, "checks")
    for check in cast("tuple[Check, ...]", checks):
        _exact(check.name, str, "name")
        _exact(check.report, str, "report")
        _exact(check.passed, bool, "passed")


def _check_types(record: Record) -> None:
    """Refuse the first value, at any depth, that does not have its declared type."""
    if isinstance(record, Artifact):
        _exact(record.type, str, "type")
        _exact(record.name, str, "name")
        _exact(record.version, str, "version")
        _exact(record.licence, str, "licence")
        _exact(record.content, Content, "content")
        _exact(record.content.digest, str, "digest")
        _exact(record.content.size, int, "size")
        _exact(record.content.media_type, str, "media_type")
        _exact_tuple(record.supersedes, str, "supersedes")
    elif isinstance(record, Run):
        _check_links(record.inputs, "inputs")
        _check_links(record.outputs, "outputs")
        _exact_tuple(record.command, str, "command")
        _exact(record.code, Code, "code")
        _exact(record.code.repository, str, "repository")
        _exact(record.code.commit, str, "commit")
        _exact(record.code.dirty, bool, "dirty")
        _require(met=isinstance(record.settings, Mapping), message="settings must be a mapping")
        _text_keys(record.settings, "settings")
        _require(
            met=record.seed is None or type(record.seed) is int,
            message="seed must be an int or None",
        )
        _exact(record.environment, Environment, "environment")
        _exact(record.environment.lock, str, "lock")
        _exact(record.environment.python, str, "python")
        _exact(record.environment.platform, str, "platform")
        _exact(record.environment.hardware, str, "hardware")
        _exact_tuple(record.sources, str, "sources")
        _exact(record.started, str, "started")
        _exact(record.ended, str, "ended")
        _exact(record.status, str, "status")
    else:
        _exact(record.artifact, str, "artifact")
        _check_checks(record.checks)
        _exact(record.outcome, str, "outcome")
        _exact(record.reason, str, "reason")
        _exact(record.decided, str, "decided")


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


def _web_address(address: str, field: str) -> None:
    """Refuse a web address that is not https, has no host, or could publish a secret.

    The message never repeats the address, because the address may hold a secret.
    """
    message = f"{field} is not a safe https web address"
    # The parser below drops spaces and line breaks without a word.
    _require(met=bool(_ADDRESS.fullmatch(address)), message=message)
    try:
        parts = urlsplit(address)
        _ = parts.port
    except ValueError:
        # The original error can quote the address, so it is not chained.
        raise RecordError(message) from None
    _require(met=bool(parts.hostname), message=message)
    _require(met=parts.username is None and parts.password is None, message=message)
    # A name without a value, such as the anchor #key-facts, is not a parameter.
    pairs = [*parse_qsl(parts.query), *parse_qsl(parts.fragment)]
    secret = any(word in name.lower() for name, _ in pairs for word in _SECRET_WORDS)
    _require(met=not secret, message=message)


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
    _web_address(record.code.repository, "repository")
    commit_message = "commit must be 40 or 64 lower-case hex characters"
    _require(met=bool(_COMMIT.fullmatch(record.code.commit)), message=commit_message)
    for source in record.sources:
        _web_address(source, "sources")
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


def _no_paths(value: object, field: str) -> None:
    """Refuse text that holds an absolute path or a path into a home directory."""
    personal = any(_PERSONAL.search(text) for text in _texts(value))
    _require(met=not personal, message=f"{field} holds an absolute or home path")


def _canonical(record: Record) -> bytes:
    """Validate a record and return its canonical bytes."""
    try:
        _check_types(record)
    except RecursionError as error:
        message = "settings are nested too deeply"
        raise RecordError(message) from error
    body: dict[str, object] = {"schema": 1, "kind": type(record).__name__.lower()}
    for field in fields(record):
        # One field at a time, so that an error can name it.
        try:
            value = _plain(getattr(record, field.name))
            rfc8785.dumps(value)  # type: ignore[arg-type]
        except (ValueError, TypeError, RecursionError) as error:
            message = f"{field.name} cannot be written as canonical JSON: {error}"
            raise RecordError(message) from error
        # Web addresses have their own rule, so they are not searched for paths.
        if field.name == "code":
            fields_kept = cast("dict[str, object]", value)
            visible = [item for key, item in fields_kept.items() if key != "repository"]
            _no_paths(visible, field.name)
        elif field.name != "sources":
            _no_paths(value, field.name)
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


def _items(value: object, field: str) -> list[Any]:
    """Return a JSON array, and refuse any other JSON value."""
    _require(met=isinstance(value, list), message=f"{field} must be a list")
    return cast("list[Any]", value)


def _rebuild(data: dict[str, Any]) -> Record:
    """Turn parsed JSON back into its record class."""
    del data["schema"]
    kind = data.pop("kind")
    if kind == "artifact":
        data["content"] = Content(**data["content"])
        data["supersedes"] = tuple(_items(data["supersedes"], "supersedes"))
        return Artifact(**data)
    if kind == "run":
        for field in ("inputs", "outputs"):
            data[field] = tuple(Link(**link) for link in _items(data[field], field))
        data["command"] = tuple(_items(data["command"], "command"))
        data["sources"] = tuple(_items(data["sources"], "sources"))
        data["code"] = Code(**data["code"])
        data["environment"] = Environment(**data["environment"])
        return Run(**data)
    if kind == "decision":
        data["checks"] = tuple(Check(**check) for check in _items(data["checks"], "checks"))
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
        with self.adding(record) as digest:
            return digest

    @contextmanager
    def adding(self, record: Record) -> Iterator[Digest]:
        """Check a record, then store it only if the block ends without an error.

        The block gets the ID. It is the place to store what the record describes,
        because a refused record never reaches it.
        """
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
            yield digest
            try:
                copy.replace(target)
            except PermissionError:
                # Windows: another caller published it and it is now open.
                if not target.is_file():
                    raise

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
            parsed = json.loads(data, parse_int=_integer)
            record = _rebuild(parsed)
        except (KeyError, TypeError, AttributeError, ValueError, RecursionError) as error:
            if isinstance(error, RecordError):
                raise
            raise RecordError(message) from error
        _require(met=record_id(record) == digest, message=message)
        return record

    def ids(self) -> list[Digest]:
        """Return the IDs of all stored records in sorted order.

        Raise NotADirectoryError if a file lies where the store belongs.
        """
        if self._root.exists() and not self._root.is_dir():
            message = f"not a directory: {self._root}"
            raise NotADirectoryError(message)
        found = (
            Digest(f"sha256:{path.parent.name}{path.stem}")
            for path in self._root.glob("??/*.json")
            if path.is_file()
        )
        return sorted(digest for digest in found if _DIGEST.fullmatch(digest))
