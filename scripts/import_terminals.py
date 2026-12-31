"""Local terminal session readers. Only explicit, dated human prompt events qualify."""

from hashlib import md5
import json
from pathlib import Path
import sqlite3

from import_common import Event, database, files, lines, read_json, read_lines, text
from import_files import _event, _optional


AGENTS = ("pi", "qwen-code", "kimi", "windsurf", "grok-build", "kiro-cli")
_ERRORS = (OSError, ValueError, RecursionError, sqlite3.Error)


def _obj(value):
    return value if isinstance(value, dict) else {}


def _string(value):
    return value.strip() if isinstance(value, str) else ""


def _records(value):
    return (v for v in value if isinstance(v, dict)) if isinstance(value, list) else ()


def _metadata(path):
    return _obj(_optional(path.parent, path.name))


def _pi(path):
    # Omit messages subsequently removed or edited in the Pi transcript.
    edited = {_string(row.get("targetId")) for row in lines(path) if row.get("type") == "context_edit"}
    session = folder = ""
    for row in lines(path):
        if row.get("type") == "session":
            if session or row.get("parentSession"):
                return
            session = _string(row.get("id")) or path.stem
            folder = row.get("cwd")
        elif session and row.get("type") == "message":
            msg = _obj(row.get("message"))
            if msg.get("role") == "user" and _string(row.get("id")) not in edited:
                yield Event("pi", session, msg.get("timestamp") or row.get("timestamp"),
                            folder, text(msg.get("content")), row.get("id"))


def _qwen(path):
    for row in lines(path):
        if (row.get("type") != "user" or row.get("provenance", "real_user") != "real_user"
                or row.get("isSidechain") or "forkedFrom" in row or "agentId" in row
                or row.get("subtype") not in (None, "mid_turn_user_message", "realtime_message", "agent_mention")
                or row.get("backgroundTurn")):
            continue
        msg = _obj(row.get("message"))
        parts = msg.get("parts")
        if (msg.get("role", "user") != "user" or not isinstance(parts, list)
                or not all(isinstance(p, dict) and isinstance(p.get("text"), str)
                           and not p.get("thought") and not p.get("functionResponse") for p in parts)):
            continue
        yield Event("qwen-code", _string(row.get("sessionId")) or path.stem,
                    row.get("timestamp"), row.get("cwd"),
                    "\n".join(p["text"] for p in parts), row.get("uuid"))


def _kimi_folders(home, warn):
    # In old Kimi the directory key is a path checksum, not a path to resolve.
    folders = {}
    for path in files(home, ".kimi/kimi.json"):
        try:
            for item in _records(_obj(read_json(path)).get("work_dirs")):
                cwd = _string(item.get("path"))
                if cwd:
                    folders[md5(cwd.encode(), usedforsecurity=False).hexdigest()] = cwd
        except _ERRORS:
            warn("unreadable")
    for path in files(home, ".kimi-code/session_index.jsonl"):
        try:
            for item in lines(path):
                sid = _string(item.get("sessionId"))
                if sid:
                    folders[("session", sid)] = _string(item.get("workDir"))
        except _ERRORS:
            warn("unreadable")
    return folders


def _kimi(path, folders):
    modern = path.parent.name == "main" and path.parents[1].name == "agents"
    session = path.parents[2] if modern else path.parent
    if _metadata(session / "state.json").get("forkedFrom"):
        return
    if modern:
        folder = folders.get(("session", session.name), "")
        for row in lines(path):
            # A context.append_message can repeat the input, with injected
            # context. Only turn.prompt provides the user's original text.
            if (row.get("type") not in ("turn.prompt", "turn.steer") or row.get("trigger", "normal") != "normal"
                    or ("origin" in row and _obj(row["origin"]).get("kind") != "user")):
                continue
            yield Event("kimi", session.name, row.get("time"), folder,
                        text(row.get("input")), row.get("promptId"))
    else:
        folder = folders.get(session.parent.name, "")
        for row in lines(path):
            msg = _obj(row.get("message"))
            if msg.get("type") in ("TurnBegin", "SteerInput"):
                data = _obj(msg.get("payload"))
                yield Event("kimi", session.name, row.get("timestamp"), folder,
                            text(data.get("user_input")), data.get("turn_id"))


def _windsurf(path):
    # Stock hook transcripts may omit clocks; never assign the file's last
    # modification time to every turn. Also accept captured pre_user_prompt rows.
    for row in lines(path):
        if row.get("agent_action_name") == "pre_user_prompt":
            prompt = _obj(row.get("tool_info")).get("user_prompt")
        elif row.get("type") == "user_input":
            prompt = _obj(row.get("user_input")).get("user_response")
        else:
            continue
        yield Event("windsurf", _string(row.get("trajectory_id")) or path.stem,
                    row.get("timestamp"), row.get("root_workspace_path") or row.get("cwd"),
                    _string(prompt), row.get("execution_id"))


def _grok(path):
    summary = _metadata(path.parent / "summary.json")
    if (summary.get("parent_session_id")
            or _string(summary.get("session_kind")).startswith("subagent")):
        return
    info = _obj(summary.get("info"))
    session = _string(info.get("id")) or path.parent.name
    folder = _string(info.get("cwd"))
    if not folder:
        marker = next(files(path.parents[1], ".cwd"), None)
        if marker:
            folder = next(read_lines(marker), "")
    seen = set()
    pending = None
    indexed = False
    for row in lines(path):
        if row.get("method") not in ("session/update", "_x.ai/session/update"):
            continue
        params = _obj(row.get("params"))
        meta = _obj(params.get("_meta"))
        event_id = _string(meta.get("eventId"))
        if (params.get("sessionId", session) != session or meta.get("isReplay")
                or (event_id and event_id in seen)):
            continue
        if event_id:
            seen.add(event_id)
        update = _obj(params.get("update"))
        details = _obj(update.get("_meta"))
        index = details.get("promptIndex")
        if update.get("sessionUpdate") == "user_message_chunk" and index is not None:
            indexed = True
        human = (update.get("sessionUpdate") == "user_message_chunk"
                 and not details.get("hideFromScrollback") and not details.get("syntheticPrompt")
                 and not details.get("hostTurn") and not details.get("interjection")
                 and (not indexed or index is not None))
        key = (_string(meta.get("promptId")), _string(str(index)) if type(index) is int else _string(index))
        if pending and (not human or key != pending):
            yield Event("grok-build", session, stamp, folder, "".join(parts), identity)
            pending = None
        if not human:
            continue
        if not pending:
            pending = key
            stamp = meta.get("agentTimestampMs") or row.get("timestamp")
            parts = []
            size = 0
            identity = _string(meta.get("promptId")) or event_id
        content = update.get("content")
        piece = text([content] if isinstance(content, dict) else content)
        size += len(piece)
        if not piece or size > (2 << 20):
            parts.clear()
            size = (2 << 20) + 1
        else:
            parts.append(piece)
    if pending:
        yield Event("grok-build", session, stamp, folder, "".join(parts), identity)


def _kiro(path):
    if path.name == "messages.jsonl":
        meta = _metadata(path.parent / "session.json")
        if meta.get("createdReason") == "subagent" or meta.get("parentSessionId"):
            return
        paths = meta.get("workspacePaths")
        folder = paths[0] if isinstance(paths, list) and len(paths) == 1 else ""
        session = _string(meta.get("id")) or path.parent.name
        for row in lines(path):
            data = _obj(row.get("payload"))
            if data.get("type") == "user" and data.get("source") in (None, "chat", "steer"):
                yield Event("kiro-cli", session, row.get("timestamp"), folder,
                            text(data.get("content")), row.get("id"))
    else:
        meta = _metadata(path.with_suffix(".json"))
        session = _string(meta.get("session_id")) or path.stem
        for row in lines(path):
            if row.get("kind") != "Prompt" or row.get("version", "v1") != "v1":
                continue
            data = _obj(row.get("data"))
            parts = []
            for part in _records(data.get("content")):
                if part.get("kind") == "text":
                    value = part.get("data")
                    parts.append(_string(value.get("data") if isinstance(value, dict) else value))
            yield Event("kiro-cli", session, _obj(data.get("meta")).get("timestamp"),
                        meta.get("cwd"), "\n".join(parts), data.get("message_id"))


def _kiro_database(path, warn):
    with database(path) as db:
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not {"conversations_v2", "conversations"} & tables:
            warn("unsupported")
        for table in ("conversations_v2", "conversations"):
            if table not in tables:
                continue
            for record in db.execute(f"SELECT * FROM {table}"):
                row = dict(record)
                raw = row.get("value")
                if not isinstance(raw, (str, bytes)):
                    continue
                try:
                    data = _obj(json.loads(raw))
                except (ValueError, RecursionError):
                    warn("unreadable")
                    continue
                sid = _string(row.get("conversation_id")) or _string(data.get("conversation_id"))
                if not sid:
                    continue
                for exchange in _records(data.get("history")):
                    msg = _obj(exchange.get("user"))
                    prompt = _obj(_obj(msg.get("content")).get("Prompt")).get("prompt")
                    if isinstance(prompt, str):
                        env = _obj(_obj(msg.get("env_context")).get("env_state"))
                        cwd = env.get("current_working_directory") or row.get("key")
                        yield Event("kiro-cli", sid, msg.get("timestamp"), cwd, prompt, msg.get("message_id"))


_READERS = {
    "pi": (_pi, (".pi/agent/sessions/**/*.jsonl",)),
    "qwen-code": (_qwen, (".qwen/projects/*/chats/*.jsonl", ".qwen/projects/*/chats/archive/*.jsonl")),
    "kimi": (_kimi, (".kimi/sessions/*/*/wire.jsonl", ".kimi-code/sessions/*/*/agents/main/wire.jsonl")),
    "windsurf": (_windsurf, (".windsurf/transcripts/*.jsonl",)),
    "grok-build": (_grok, (".grok/sessions/*/*/updates.jsonl",)),
    "kiro-cli": (_kiro, (".kiro/sessions/sess_*/messages.jsonl", ".kiro/sessions/*/sess_*/messages.jsonl",
                         ".kiro/sessions/cli/*.jsonl")),
}


def _paths(agent, home):
    for pattern in _READERS[agent][1]:
        for path in files(home, pattern):
            if agent == "kiro-cli" and path.parent.parent.name in (".history", "snapshots"):
                continue
            yield path
    if agent == "kiro-cli":
        for base in (".local/share", "Library/Application Support", "AppData/Roaming", "AppData/Local"):
            yield from files(home, base + "/kiro-cli/data.sqlite3")


def inputs(agent, home, *, history_only=False):
    if history_only:
        yield from _paths(agent, home)
        return
    if agent == "kimi":
        yield from files(home, ".kimi/kimi.json")
        yield from files(home, ".kimi-code/session_index.jsonl")
    for path in _paths(agent, home):
        yield path
        if agent == "kimi":
            modern = path.parent.name == "main" and path.parents[1].name == "agents"
            yield from files(path.parents[2] if modern else path.parent, "state.json")
        elif agent == "grok-build":
            yield from files(path.parent, "summary.json")
            yield from files(path.parents[1], ".cwd")
        elif agent == "kiro-cli" and path.suffix == ".jsonl":
            yield from files(path.parent, "session.json" if path.name == "messages.jsonl" else path.stem + ".json")


def _streams(agent, home, warn):
    args = (_kimi_folders(home, warn),) if agent == "kimi" else ()
    for path in _paths(agent, home):
        if path.suffix == ".sqlite3":
            yield _kiro_database(path, warn)
        else:
            yield _READERS[agent][0](path, *args)


def events(agent, home: Path, warn):
    if agent not in _READERS:
        return
    seen = set()
    for stream in _streams(agent, home, warn):
        try:
            for item in stream:
                for event in _event(agent, item.session, item.stamp, item.folder, item.prompt, warn, item.identity):
                    key = event.session, event.stamp, hash(event.prompt)
                    if key not in seen:
                        seen.add(key)
                        yield event
        except _ERRORS:
            warn("unreadable")
