"""Read user-authored prompts from local stores, independently of installed clients."""

from datetime import datetime
import io
import json
from pathlib import Path
import re
import sqlite3

from agent_rewind import zstd
from import_common import Event, database, files, lines, read_json, text
import import_files

AGENTS = ("cursor", "opencode", "kilo-code", "crush", "goose", "zed")
_ERRORS = (OSError, ValueError, sqlite3.Error, RecursionError, EOFError)


def _obj(value):
    return value if isinstance(value, dict) else {}


def _rows(value):
    return (item for item in value if isinstance(item, dict)) if isinstance(value, list) else ()


def _string(value):
    return value if isinstance(value, str) else ""


def _decode(blob):
    if not isinstance(blob, (bytes, str)):
        return None
    try:
        return json.loads(blob)
    except (ValueError, RecursionError):
        return None


def _columns(db, table):
    # All names passed here are hardcoded. Avoid evaluating views in a foreign database.
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name=? AND type='table' "
                      "AND sql LIKE 'CREATE TABLE%'", (table,)).fetchone():
        return set()
    return {row[1] for row in db.execute(f'PRAGMA table_info("{table}")')}


def _read(paths, warn, reader, *args):
    for path in paths:
        try:
            yield from reader(path, *args)
        except _ERRORS:
            warn("unreadable")


def _json(path, warn):
    try:
        return read_json(path)
    except _ERRORS:
        warn("unreadable")
        return None


def _utc(stamp):
    # SQLite's CURRENT_TIMESTAMP produces a UTC string without an offset.
    if isinstance(stamp, str) and re.fullmatch(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d(?:\.\d+)?", stamp):
        return stamp + "+00:00"
    return stamp


def _visible(piece):
    return not any(piece.get(k) for k in ("hidden", "ignored", "synthetic", "isSynthetic"))


def _open_message(agent, sid, mid, folder, info, pieces, fallback=None):
    if not _visible(info):
        return
    stamp = _obj(info.get("time")).get("created") or fallback
    directory = _obj(info.get("path")).get("cwd") or folder
    prompt = _string(info.get("text")) or text([
        p for p in pieces if p.get("type") == "text" and _visible(p)
    ])
    if prompt:
        yield Event(agent, sid, stamp, directory, prompt, mid)


def _open_db(path, agent, warn):
    # OpenCode v2 stores user text inline. Legacy OpenCode and Kilo also use parts.
    with database(path) as db:
        found = False
        for sessions, messages, parts in (("session_v2", "session_message", "session_part"),
                                          ("session", "message", "part")):
            cols = _columns(db, messages)
            session_cols = _columns(db, sessions)
            if not cols or not session_cols:
                continue
            found = True
            role = "m.type" if "type" in cols else "NULL"
            created = "m.time_created" if "time_created" in cols else "NULL"
            root = "WHERE coalesce(s.parent_id,'')=''" if "parent_id" in session_cols else ""
            order = _columns(db, parts)
            sort = "ordinal" if "ordinal" in order else "id" if "id" in order else "rowid"
            query = (f"SELECT m.session_id, m.id, m.data, s.directory, {role}, {created} "
                     f"FROM {messages} m JOIN {sessions} s ON s.id=m.session_id {root}")
            for sid, mid, raw, directory, role, stamp in db.execute(query):
                if role is not None and role != "user":
                    continue
                data = _obj(_decode(raw))
                if (role or data.get("role")) != "user":
                    continue
                pieces = _rows(data.get("content"))
                if order and not data.get("text"):
                    chunks = db.execute(f"SELECT data FROM {parts} WHERE message_id=? ORDER BY {sort}", (mid,))
                    pieces = (_obj(_decode(item[0])) for item in chunks)
                yield from _open_message(agent, sid, mid, directory, data, pieces, stamp)
        if not found:
            warn("unsupported")


def _open_files(home, base, agent, warn):
    directories = {}
    for path in files(home, base + "/session/*/*.json"):
        data = _obj(_json(path, warn))
        directories[_string(data.get("id")) or path.stem] = (
            None if data.get("parentID") else _string(data.get("directory")))
    for path in files(home, base + "/message/*/*.json"):
        data = _obj(_json(path, warn))
        if data.get("role") != "user":
            continue
        sid = _string(data.get("sessionID")) or path.parent.name
        folder = directories.get(sid, "")
        if folder is None:
            continue
        # Look up parts by the file's stem, never by an ID read from the message.
        if not re.fullmatch(r"[\w-]+", path.stem):
            warn("unsupported")
            continue
        chunks = files(home, f"{base}/part/{path.stem}/*.json")
        pieces = [_obj(_json(p, warn)) for p in chunks]
        yield from _open_message(agent, sid, data.get("id") or path.stem, folder, data,
                                 pieces or _rows(data.get("content")))


def _crush_projects(home, warn):
    yield from ((p, str(home)) for p in files(home, ".crush/crush.db"))
    for manifest in files(home, ".local/share/crush/projects.json"):
        for project in _rows(_obj(_json(manifest, warn)).get("projects")):
            # A copied registry may still refer to the user's real project. Never
            # follow it outside this home or interpolate path characters as globs.
            directory = _string(project.get("path"))
            store = _string(project.get("data_dir") or ".crush")
            if not directory or not store:
                continue
            try:
                folder = Path(directory)
                location = folder.relative_to(home)
                rel = (folder / store / "crush.db").relative_to(home)
                if (any(part.endswith((" ", ".")) for part in location.parts + rel.parts)
                        or re.search(r"[\x00-\x1f\ud800-\udfff*?\[:]", str(rel))):
                    raise ValueError
            except ValueError:
                warn("unsupported")
                continue
            for path in files(home, str(rel)):
                yield path, directory


def _messages(path, agent, folder, warn):
    with database(path) as db:
        sc = _columns(db, "sessions")
        mc = _columns(db, "messages")
        if not sc or not mc:
            warn("unsupported")
            return
        fields = ("m.parts,m.created_at,NULL" if agent == "crush"
                  else "m.content_json,m.created_timestamp,s.working_dir")
        query = (f"SELECT m.session_id,m.id,{fields} FROM messages m JOIN sessions s "
                 "ON m.session_id=s.id WHERE m.role='user'")
        if "parent_session_id" in sc:
            query += " AND coalesce(s.parent_session_id,'')=''"
        if "user_visible" in mc:
            query += " AND m.user_visible=1"
        for sid, mid, raw, stamp, cwd in db.execute(query):
            parts = _decode(raw)
            if agent == "crush":
                parts = [_string(p["data"].get("text")) for p in _rows(parts)
                         if p.get("type") == "text" and _obj(p.get("data")) and _visible(p["data"])]
            elif any(not _visible(p) for p in _rows(parts)):
                continue
            prompt = text(parts)
            if prompt:
                yield Event(agent, sid, _utc(stamp), folder or cwd, prompt, str(mid))


def _thread(raw, kind, warn):
    if kind == "zstd" and zstd and isinstance(raw, bytes):
        try:
            limit = 32 << 20
            compressed = io.BytesIO(raw)
            if hasattr(zstd.ZstdDecompressor, "stream_reader"):
                stream = zstd.ZstdDecompressor(max_window_size=64 << 20).stream_reader(compressed)
            else:
                stream = zstd.open(compressed, "rb")
            with stream:
                raw = stream.read(limit + 1)
            if len(raw) > limit:
                raise ValueError
        except (*_ERRORS, zstd.ZstdError):
            warn("unreadable")
            return {}
    elif kind != "json":
        warn("unsupported")
        return {}
    return _obj(_decode(raw))


def _day(stamp):
    if isinstance(stamp, str):
        try:
            instant = datetime.fromisoformat(stamp.removesuffix("Z") + ("+00:00" if stamp.endswith("Z") else ""))
            if instant.tzinfo:
                return instant.astimezone().date()
        except (OSError, ValueError, OverflowError):
            return None


def _zed(path, warn):
    with database(path) as db:
        columns = _columns(db, "threads")
        if not columns:
            warn("unsupported")
            return
        for row in db.execute("SELECT * FROM threads"):
            meta = dict(row)
            if meta.get("parent_id"):
                continue
            thread = _thread(meta.get("data"), meta.get("data_type"), warn)
            if not thread or thread.get("imported"):
                continue
            start = _utc(meta.get("created_at") or _obj(thread.get("initial_project_snapshot")).get("timestamp"))
            end = _utc(meta.get("updated_at") or thread.get("updated_at"))
            folder = _string(meta.get("folder_paths")).partition("\n")[0]
            # Most Zed versions have only thread clocks. Never put a whole
            # multi-day conversation on its last edit date.
            day = _day(start)
            fallback = start if day and day == _day(end) else None
            for index, item in enumerate(_rows(thread.get("messages"))):
                user = _obj(item.get("User"))
                if not user or not _visible(user):
                    continue
                prompt = text([part.get("Text") for part in _rows(user.get("content")) if "Text" in part])
                if prompt:
                    stamp = user.get("timestamp") or user.get("created_at") or (start if not index else fallback)
                    yield Event("zed", meta.get("id"), _utc(stamp), folder, prompt, user.get("id") or str(index))


def _workspace(item):
    uri = _obj(_obj(item.get("workspaceIdentifier")).get("uri"))
    return import_files._folder(uri.get("fsPath") or uri.get("external"))


def _cursor_line(path, folders):
    for row in lines(path):
        message = _obj(row.get("message")) or row
        if (row.get("role") or message.get("role")) != "user" or message.get("role", "user") != "user":
            continue
        if not _visible(row) or not _visible(message):
            continue
        content = message.get("content")
        if any(not _visible(part) for part in _rows(content)):
            continue
        prompt = text(content)
        if not prompt:
            continue
        # Some exported records wrap the user's request with editor context.
        _, opening, query = prompt.partition("<user_query>")
        if opening:
            prompt, closing, _ = query.partition("</user_query>")
            if not closing:
                continue
        sid = _string(row.get("composerId") or row.get("sessionId")) or path.stem
        stamp = row.get("timestamp") or row.get("createdAt") or row.get("created_at")
        folder = row.get("cwd") or folders.get(sid, "")
        yield Event("cursor", sid, stamp, folder, prompt, row.get("bubbleId", ""))


def _bubbles(db, prefix):
    for key, value in db.execute("SELECT key,value FROM cursorDiskKV WHERE key GLOB ?", (prefix + "*",)):
        yield key[len(prefix):], _decode(value)


def _cursor_db(path, folders, warn):
    sidecar = path.with_name("workspace.json")
    folder = import_files._folder(_obj(_json(sidecar, warn)).get("folder")) if sidecar.is_file() else ""
    with database(path) as db:
        if _columns(db, "ItemTable"):
            for row in db.execute("SELECT value FROM ItemTable WHERE key IN "
                                  "('composer.composerData','composer.composerHeaders')"):
                for item in _rows(_obj(_decode(row[0])).get("allComposers")):
                    sid = _string(item.get("composerId"))
                    if sid:
                        folders[sid] = _workspace(item) or folder or folders.get(sid, "")
        if not _columns(db, "cursorDiskKV"):
            return
        timestamps = {}

        def bubble(sid, bid, item):
            if type(item.get("type")) is not int or item["type"] != 1 or item.get("toolFormerData") or not _visible(item):
                return
            stamp = item.get("createdAt") or item.get("startedAtMs") or timestamps.get((sid, bid))
            prompt = _string(item.get("text"))
            if prompt:
                yield Event("cursor", sid, stamp, folders.get(sid) or folder, prompt, bid)

        for key, headers in _bubbles(db, "composerConvHeaders:"):
            for header in _rows(headers):
                timestamps[key.partition(":")[0], _string(header.get("bubbleId"))] = header.get("createdAt")
        for sid, data in _bubbles(db, "composerData:"):
            data = _obj(data)
            folders[sid] = _workspace(data) or folders.get(sid) or folder
            for header in _rows(data.get("fullConversationHeadersOnly")):
                if header.get("createdAt"):
                    timestamps[sid, _string(header.get("bubbleId"))] = header["createdAt"]
            for index, item in enumerate(_rows(data.get("conversation"))):
                yield from bubble(sid, _string(item.get("bubbleId")) or str(index), item)
        for key, data in _bubbles(db, "bubbleId:"):
            sid, _, bid = key.partition(":")
            if bid:
                yield from bubble(sid, bid, _obj(data))


def _stores(agent, home):
    if agent == "cursor":
        for base in import_files.editor_paths(("Cursor",)):
            for glob in ("workspaceStorage/*/state.vscdb", "globalStorage/state.vscdb"):
                yield from files(home, base + "/" + glob)
        yield from files(home, ".cursor/projects/**/agent-transcripts/**/*.jsonl")
    elif agent in ("opencode", "kilo-code"):
        product = "kilo" if agent == "kilo-code" else "opencode"
        yield from files(home, f".local/share/{product}/{product}*.db")
    elif agent == "goose":
        for base in (".local/share", "Library/Application Support", "AppData/Roaming", "AppData/Local"):
            for name in ("goose", "Block/goose", "Block/goose/data"):
                yield from files(home, f"{base}/{name}/sessions/sessions.db")
    elif agent == "zed":
        for base in (".local/share/zed", "Library/Application Support/Zed", "AppData/Local/Zed"):
            yield from files(home, base + "/threads/threads.db")


def inputs(agent, home, *, history_only=False):
    for path in _stores(agent, home):
        yield path
        if path.suffix == ".vscdb" and not history_only:
            yield from files(path.parent, "workspace.json")
    if agent in ("opencode", "kilo-code"):
        product = "kilo" if agent == "kilo-code" else "opencode"
        for kind in ("session", "message", "part"):
            yield from files(home, f".local/share/{product}/storage/{kind}/*/*.json")
        if agent == "kilo-code":
            yield from import_files.inputs(agent, home, history_only=history_only)
    elif agent == "crush":
        if not history_only:
            yield from files(home, ".local/share/crush/projects.json")
        for path, _ in _crush_projects(home, lambda reason: None):
            yield path


def _sources(agent, home, warn):
    if agent == "cursor":
        folders = {}
        for path in _stores(agent, home):
            if path.suffix == ".vscdb":
                yield from _read([path], warn, _cursor_db, folders, warn)
            else:
                yield from _read([path], warn, _cursor_line, folders)
    elif agent in ("opencode", "kilo-code"):
        product = "kilo" if agent == "kilo-code" else "opencode"
        base = ".local/share/" + product
        yield from _read(_stores(agent, home), warn, _open_db, agent, warn)
        yield from _open_files(home, base + "/storage", agent, warn)
        if agent == "kilo-code":
            yield from import_files.tasks(agent, home, warn)
    elif agent == "crush":
        for path, folder in _crush_projects(home, warn):
            yield from _read([path], warn, _messages, agent, folder, warn)
    elif agent == "goose":
        yield from _read(_stores(agent, home), warn, _messages, agent, "", warn)
    elif agent == "zed":
        yield from _read(_stores(agent, home), warn, _zed, warn)


def events(agent, home: Path, warn):
    # Migrations can leave both the legacy and new copy of a message.
    seen = set()
    for item in _sources(agent, home, warn):
        if (not isinstance(item.session, str) or not item.session or not item.prompt.strip()
                or re.search(r"[\x00-\x1f\ud800-\udfff]", item.session)):
            continue
        for event in import_files._event(agent, item.session, item.stamp, item.folder, item.prompt, warn, item.identity):
            # Cursor transcript exports and database bubbles use different IDs.
            if agent == "cursor" or not event.identity:
                key = event.session, event.stamp, hash(event.prompt)
            else:
                key = event.session, event.identity
            if key not in seen:
                seen.add(key)
                yield event
