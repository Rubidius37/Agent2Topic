"""Screen Codex session starts locally. No transcript or prompt text in the projection."""

from collections import Counter, defaultdict
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
import io
import json
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import re
import stat

import collection_policy as policy
from codex_hooks import eligible_prompt
from collection_content import MODES, safe_reply, sensitive
import rewind_edition
import visibility
import wrapped_stories


HEADER_LIMIT = 1024 * 1024
INTERACTIVE = {"cli", "vscode", "appServer", "app_server", "desktop", "app"}
SUFFIXES = (".jsonl", ".jsonl.zst")
try:
    from compression import zstd
except ImportError:
    try:
        import zstandard as zstd
    except ImportError:
        zstd = None


@dataclass(frozen=True)
class Session:
    day: str
    folder: str
    refs: tuple[str, ...]
    source: Path = field(repr=False)


def _linked(path):
    try:
        info = path.lstat()
    except OSError:
        return True
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def _files(home, archived):
    for name in (["sessions", "archived_sessions"] if archived else ["sessions"]):
        folder = home / name
        if not folder.exists() or _linked(folder):
            continue
        for parent, dirs, names in os.walk(folder):
            root = Path(parent)
            dirs[:] = sorted(d for d in dirs if not _linked(root / d))
            for filename in sorted(names):
                if filename.startswith("rollout-") and filename.endswith(SUFFIXES):
                    yield root / filename


@contextmanager
def _stream(path):
    with path.open("rb") as raw:
        if path.suffix != ".zst":
            yield raw
        elif hasattr(zstd, "ZstdDecompressor") and hasattr(zstd.ZstdDecompressor, "stream_reader"):
            with io.BufferedReader(zstd.ZstdDecompressor(max_window_size=64 << 20).stream_reader(raw)) as decoded:
                yield decoded
        else:
            with zstd.open(raw, "rb") as decoded:
                yield decoded


def _header(path):
    # Never seek a later session_meta: a transcript may contain quoted or copied events.
    with _stream(path) as stream:
        return _read_header(stream, path)


def _read_header(stream, path):
    line = stream.readline(HEADER_LIMIT + 1)
    if not line or len(line) > HEADER_LIMIT or b'"session_meta"' not in line[:256]:
        raise ValueError
    header = json.loads(line)
    if not isinstance(header, dict) or header.get("type") != "session_meta":
        raise ValueError
    meta = header.get("payload")
    if not isinstance(meta, dict):
        raise ValueError
    source = meta.get("source")
    if (not isinstance(source, str) or source not in INTERACTIVE or meta.get("parent_thread_id")
            or meta.get("agent_path") or meta.get("forked_from_id")):
        return None
    sid = meta.get("id") or meta.get("session_id")
    stamp = meta.get("timestamp") or header.get("timestamp")
    folder = meta.get("cwd")
    if not all(isinstance(s, str) and s.strip() for s in (sid, stamp, folder)):
        raise ValueError
    instant = datetime.fromisoformat(stamp.removesuffix("Z") + ("+00:00" if stamp.endswith("Z") else ""))
    if instant.tzinfo is None:
        raise ValueError
    day = instant.astimezone().date().isoformat()
    if folder.startswith("\\\\?\\"):
        folder = folder[4:]
    if (len(folder) > 4096 or any(ord(c) < 32 for c in folder)
            or ".." in PureWindowsPath(folder).parts or re.search(r"[\ud800-\udfff]", folder)):
        raise ValueError
    if PureWindowsPath(folder).is_absolute():
        if not re.match(r"^[a-zA-Z]:[\\/]", folder):
            raise ValueError
        folder = str(PureWindowsPath(folder))
    elif not PurePosixPath(folder).is_absolute():
        raise ValueError
    refs = tuple(dict.fromkeys(policy.key(s) for s in (sid, meta.get("session_id")) if isinstance(s, str) and s))
    return Session(day, folder, refs, path)


def _requests(stream):
    """Bound the preview independently of the session length. Ignore injected role=user context."""
    remaining = 16 * HEADER_LIMIT
    for _ in range(1024):
        line = stream.readline(min(HEADER_LIMIT, remaining) + 1)
        remaining -= len(line)
        if not line or remaining < 0:
            return
        if not line.endswith(b"\n") and len(line) > HEADER_LIMIT:
            while remaining > 0 and not line.endswith(b"\n"):
                line = stream.readline(min(HEADER_LIMIT, remaining))
                if not line:
                    return
                remaining -= len(line)
            continue
        if b'"event_msg"' not in line or not (b'"UserMessage"' in line or b'"user_message"' in line):
            continue
        event = json.loads(line)
        if not isinstance(event, dict) or event.get("type") != "event_msg":
            continue
        payload = event.get("payload")
        if not isinstance(payload, dict):
            continue
        if payload.get("type") == "user_message":
            if not payload.get("images") and not payload.get("local_images"):
                yield payload.get("message")
            continue
        item = payload.get("item")
        if (payload.get("type") != "item_completed" or not isinstance(item, dict)
                or item.get("type") != "UserMessage"):
            continue
        parts = item.get("content")
        if not isinstance(parts, list) or not parts or not all(
                isinstance(p, dict) and p.get("type") == "text" and isinstance(p.get("text"), str)
                for p in parts):
            continue
        yield "\n".join(p["text"] for p in parts)


def screen(sessions, vault, mode, *, excluded_topics=()):
    """Apply workspace blocks before opening session bodies. Retain only eligible starts."""
    if mode not in MODES:
        raise ValueError("Unknown collection mode.")
    config = {"topics": list(excluded_topics)}
    selected = []
    for session in sessions:
        label = _label(session.folder)
        if label and not safe_reply(label, mode):
            continue
        try:
            if _linked(session.source) or not session.source.is_file():
                continue
            with _stream(session.source) as stream:
                current = _read_header(stream, session.source)
                if (not current or current.day != session.day or current.folder != session.folder
                        or not set(current.refs).issubset(session.refs)):
                    continue
                for text in _requests(stream):
                    if (eligible_prompt(text, mode)
                            and not (vault and policy.blocked_message(vault, config, text))):
                        selected.append(session)
                        break
        except READ_ERRORS:
            continue
    return selected


def _label(folder):
    path = PureWindowsPath(folder) if PureWindowsPath(folder).is_absolute() else PurePosixPath(folder)
    label = path.name.strip()
    if (not label or label.startswith(".") or path.parent.name.casefold() in ("users", "home")
            or len(label) > 80 or sensitive(label) or label.casefold() in ("__proto__", "prototype", "constructor")
            or re.search(r"[/\\<>|\x00-\x1f\x7f\ud800-\udfff\u202a-\u202e\u2066-\u2069]", label)):
        return None
    return label


READ_ERRORS = (OSError, ValueError, TypeError, EOFError, OverflowError, RecursionError)
if zstd is not None:
    READ_ERRORS += (zstd.ZstdError,)


def scan(home, archived=False):
    """Return only session dates, project keys and opaque policy references."""
    counts = Counter()
    sessions = {}
    by_ref = {}
    for path in _files(home, archived):
        counts["files"] += 1
        try:
            if _linked(path) or not path.is_file():
                counts["invalid"] += 1
                continue
            if path.suffix == ".zst" and zstd is None:
                counts["compressed"] += 1
                continue
            session = _header(path)
            if session is None:
                counts["noninteractive"] += 1
                continue
            # Keep every known ID for policy matching even when duplicate headers disagree.
            matches = {by_ref[ref] for ref in session.refs if ref in by_ref}
            for duplicate in sorted(matches):
                counts["duplicate"] += 1
                other = sessions.pop(duplicate)
                first = other if other.day <= session.day else session
                session = Session(first.day, first.folder, tuple(dict.fromkeys(other.refs + session.refs)), first.source)
            key = session.refs[0]
            sessions[key] = session
            for ref in session.refs:
                by_ref[ref] = key
        except READ_ERRORS:
            counts["invalid"] += 1
    return list(sessions.values()), dict(counts)


def restriction(state):
    if state:
        if state.pause_all or state.config.get("paused"):
            return "paused"
        if state.config and not state.config.get("allow"):
            return "no_projects"
    return None


def allowed(sessions, state):
    """Recheck vault blocks and explicit recap exclusions, without writing or classifying."""
    if not state:
        return sessions
    config = state.config
    if restriction(state):
        return []
    denied = set(config.get("sessions", ()))
    excluded = {ref for (kind, ref), choice in state.choices.items() if kind == "topic" and choice == "exclude"}
    excluded.update(config.get("topics", ()))
    denied.update(ref for (kind, ref), choice in state.choices.items() if kind == "session" and choice == "exclude")
    blocked = set(config.get("projects", ()))
    for sid, origin in state.origins.items():
        if (state.choices.get(("source", sid)) == "exclude" or blocked.intersection(origin.projects)
                or any(excluded.intersection(path) for path in origin.topics)):
            denied.add(origin.session)
    decisions = {}

    def permitted(folder):
        # Untrusted session paths are never opened, stat'ed or resolved over the network.
        if not blocked and not excluded and not config.get("allow"):
            return True
        if not Path(folder).is_absolute():
            return False
        path = Path(os.path.normpath(folder))
        keys = {policy.key(os.path.normcase(str(p))) for p in (path, *path.parents)}
        if keys & blocked:
            return False
        topics = visibility.prefixes(["Projects", path.name])
        roots = [refs for project, refs in config.get("allow", []) if project in keys]
        if config.get("allow") and not roots:
            return False
        return not (topics & excluded or any(excluded.intersection(refs) for refs in roots))

    result = []
    for session in sessions:
        if denied.intersection(session.refs):
            continue
        if session.folder not in decisions:
            decisions[session.folder] = permitted(session.folder)
        if decisions[session.folder]:
            result.append(session)
    return result


def projects(sessions, year):
    """One tile per working directory. Disambiguate identical basenames without exposing parents."""
    groups = defaultdict(list)
    for item in sessions:
        if item.day[:4] == year:
            key = os.path.normcase(item.folder)
            groups[key].append(item)
    result = []
    taken = set()
    for key, group in sorted(groups.items(), key=lambda pair: (-len(pair[1]), pair[0])):
        name = _label(group[0].folder)
        if name:
            base, suffix = name, 1
            while name.casefold() in taken:
                suffix += 1
                name = f"{base} ({suffix})"
            taken.add(name.casefold())
        result.append((name, group))
    return result


def edition(year, selected):
    """Reuse the story engine with one row per top-level session, never a career case."""
    months = Counter()
    counts = Counter()
    dates = defaultdict(set)
    chapters = defaultdict(lambda: defaultdict(list))
    rows = []
    for name, group in selected:
        for item in group:
            if not year + "-01-01" <= item.day <= year + "-12-20":
                continue
            rows.append(dict(source_id=str(len(rows)), date=item.day, topic=name))
            counts[name] += 1
            dates[name].add(item.day)
            months[item.day[:7]] += 1
            chapters[name][item.day[:7]].append(item.day)
    if not rows:
        raise ValueError("No session starts through December 20.")
    calendar = sorted(set().union(*dates.values()))
    book = {name: [dict(branch=month, start=min(days), end=max(days), days=len(set(days)), records=len(days))
                   for month, days in sorted(items.items())] for name, items in chapters.items()}
    report = dict(period=year, project_counts=counts, project_days={k: len(v) for k, v in dates.items()},
                  calendar_days=calendar, active_days=len(calendar), highlight_count=0,
                  month_counts={f"{year}-{m:02}": months[f"{year}-{m:02}"] for m in range(1, 13)},
                  wrapped_stories=wrapped_stories.select(year, rows), book_pages=book)
    player = rewind_edition.personal_edition(report)
    player["book_pages"] = {row["topic"]: book[row["topic"]] for row in player["leaders"]}
    return report, player
