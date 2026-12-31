"""Read-only, bounded access to local history. Never resolve paths found in messages."""

from contextlib import contextmanager
from dataclasses import dataclass, field
import json
from pathlib import Path
import sqlite3

from agent_rewind import _linked, _stream


@dataclass(frozen=True)
class Event:
    agent: str
    session: str = field(repr=False)
    stamp: object
    folder: str = field(repr=False)
    prompt: str = field(repr=False)
    identity: str = field(default="", repr=False)


def files(root: Path, pattern: str):
    """Walk only the named directories. Path.rglob can cross Windows junctions."""
    if _linked(root) or not root.is_dir():
        return
    parts = Path(pattern).parts
    if not parts or Path(pattern).anchor or ".." in parts or parts[-1] == "**":
        raise ValueError("Expected a relative file pattern.")

    def walk(parent, index, depth):
        if depth > 32:
            return
        part = parts[index]
        if part == "**":
            yield from walk(parent, index + 1, depth)
        try:
            paths = (sorted(parent.iterdir()) if any(c in part for c in "*?[")
                     else [parent / part])
        except OSError:
            return
        for path in paths:
            if _linked(path):
                continue
            if part == "**":
                if path.is_dir():
                    yield from walk(path, index, depth + 1)
            elif path.match(part):
                if index == len(parts) - 1:
                    if path.is_file():
                        yield path
                elif path.is_dir():
                    yield from walk(path, index + 1, depth + 1)
    yield from walk(root, 0, 0)


def _regular(path):
    if _linked(path) or not path.is_file():
        raise OSError("Expected a local file.")


def byte_lines(stream, limit=2 << 20):
    while True:
        raw = stream.readline(limit + 1)
        if not raw:
            break
        if len(raw) > limit:
            while raw and not raw.endswith(b"\n"):
                raw = stream.readline(limit)
            continue
        yield raw


def read_lines(path):
    _regular(path)
    with _stream(path) as stream:
        for raw in byte_lines(stream):
            yield raw.decode("utf-8-sig").rstrip("\r\n")


def lines(path):
    for raw in read_lines(path):
        try:
            record = json.loads(raw)
        except (ValueError, RecursionError):
            continue
        if isinstance(record, dict):
            yield record


def read_json(path):
    _regular(path)
    with path.open("rb") as stream:
        raw = stream.read((32 << 20) + 1)
    if len(raw) > 32 << 20:
        raise ValueError("History file exceeds the JSON size limit.")
    return json.loads(raw)


def text(value):
    if isinstance(value, str):
        return value
    if not isinstance(value, list) or not value:
        return ""
    parts = []
    for part in value:
        if isinstance(part, str):
            parts.append(part)
        elif (isinstance(part, dict) and part.get("type") in ("text", "input_text")
              and isinstance(part.get("text"), str)):
            parts.append(part["text"])
        else:
            return ""
    return "\n".join(parts)


@contextmanager
def database(path):
    _regular(path)
    # Never let SQLite create a journal, shared memory or lock files in a host's profile.
    db = sqlite3.connect(path.absolute().as_uri() + "?mode=ro&immutable=1",
                         uri=True, timeout=1)
    try:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA query_only=ON")
        if hasattr(db, "setlimit"):
            db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 32 << 20)
        yield db
    finally:
        db.close()
