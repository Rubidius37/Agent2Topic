"""Read human requests from local transcript and editor task histories."""

from datetime import datetime
import json
from pathlib import PureWindowsPath
import re
from urllib.parse import unquote, urlsplit

from import_common import Event, files, lines, read_json, read_lines, text


AGENTS = ("antigravity", "cline", "roo-code", "github-copilot", "amp", "factory-droid", "aider")
_EXTENSIONS = {
    "cline": "saoudrizwan.claude-dev",
    "roo-code": "rooveterinaryinc.roo-cline",
    "kilo-code": "kilocode.kilo-code",
}


def _obj(value):
    return value if isinstance(value, dict) else {}


def _id(value):
    if isinstance(value, (str, int)) and not isinstance(value, bool):
        return str(value).strip()
    return ""


def _folder(value):
    # Local metadata only. Never open paths or links named by the session.
    if isinstance(value, dict):
        if value.get("scheme") != "file" or value.get("authority"):
            return ""
        value = value.get("path")
    if not isinstance(value, str):
        return ""
    if value.startswith("file:"):
        try:
            uri = urlsplit(value)
        except ValueError:
            return ""
        if uri.netloc or uri.query or uri.fragment:
            return ""
        value = unquote(uri.path)
    if re.match(r"^/[a-zA-Z]:/", value):
        value = value[1:]
    if (value.startswith(("//", "\\\\")) or ".." in PureWindowsPath(value).parts
            or re.search(r"[\x00-\x1f\ud800-\udfff]", value)):
        return ""
    return value if value.startswith("/") or re.match(r"^[a-zA-Z]:[\\/]", value) else ""


def _event(agent, sid, stamp, cwd, content, warn, identity=None):
    prompt = text(content).strip()
    if not prompt or prompt.startswith(("<system", "<tool_result", "<environment_details")):
        return
    if not isinstance(stamp, (str, int, float)) or not stamp or isinstance(stamp, bool):
        warn("missing_date")
        return
    yield Event(agent, sid, stamp, _folder(cwd), prompt, _id(identity))


def _optional(root, name):
    path = next(files(root, name), None)
    return read_json(path) if path else None


def editor_paths(editors=("Code", "Code - Insiders", "Cursor", "Windsurf")):
    for base in (".config", "AppData/Roaming", "Library/Application Support"):
        for editor in editors:
            yield f"{base}/{editor}/User"
    if "Code" in editors:
        yield ".vscode-server/data/User"


def _task_index(home, prefix, warn):
    index = {}
    for suffix in ("/state/taskHistory.json", "/tasks/_index.json"):
        try:
            records = _optional(home, prefix + suffix)
        except (OSError, ValueError, RecursionError):
            warn("unreadable")
            continue
        if isinstance(records, dict) and "entries" in records:
            records = records["entries"]
        if not isinstance(records, (dict, list)):
            continue
        for key, value in (records.items() if isinstance(records, dict) else (("", v) for v in records)):
            row = _obj(value)
            sid = _id(row.get("id")) or key
            if sid:
                index.setdefault(sid, {}).update(row)
    return index


def tasks(agent, home, warn):
    """Cline family. Only the first 'text' is the initial human task."""
    for base in editor_paths():
        prefix = f"{base}/globalStorage/{_EXTENSIONS[agent]}"
        index = None
        for path in files(home, prefix + "/tasks/*/ui_messages.json"):
            try:
                if index is None:
                    index = _task_index(home, prefix, warn)
                sid = path.parent.name
                meta = index.get(sid, {})
                if meta.get("parentTaskId"):
                    continue
                cwd = meta.get("workspace") or meta.get("cwdOnTaskInitialization")
                messages = read_json(path)
                if not isinstance(messages, list):
                    warn("unsupported")
                    continue
                for i, value in enumerate(messages):
                    msg = _obj(value)
                    if msg.get("type") != "say" or msg.get("images") or msg.get("partial"):
                        continue
                    if msg.get("say") == "user_feedback" or (not i and msg.get("say") in ("task", "text")):
                        yield from _event(agent, sid, msg.get("ts") or meta.get("ts"), cwd,
                                          msg.get("text"), warn, msg.get("id"))
            except (OSError, ValueError, TypeError, RecursionError):
                warn("unreadable")


def _user(msg):
    return (msg.get("role") == "user" and not msg.get("isMeta") and not msg.get("synthetic")
            and not msg.get("attachments") and not msg.get("isToolResult"))


def _thread(agent, path, warn):
    doc = _obj(read_json(path))
    if not isinstance(doc.get("messages"), list):
        warn("unsupported")
        return
    if agent == "amp":
        sid = _id(doc.get("id")) or path.stem
        trees = _obj(_obj(doc.get("env")).get("initial")).get("trees")
        cwd = _obj(trees[0]).get("uri") if isinstance(trees, list) and len(trees) == 1 else ""
        started = doc.get("created")
    else:
        sid = _id(doc.get("sessionId")) or path.parent.name
        meta = _obj(_optional(path.parent, path.name.removesuffix(".messages.json") + ".json"))
        cwd = meta.get("cwd") or meta.get("workspace_root")
        started = meta.get("createdAt")
    for value in doc["messages"]:
        msg = _obj(value)
        if _user(msg):
            stamp = _obj(msg.get("meta")).get("sentAt") or msg.get("ts") or msg.get("timestamp") or started
            yield from _event(agent, sid, stamp, cwd, msg.get("content"), warn,
                              msg.get("messageId") or msg.get("id"))


def _transcript(agent, path, warn):
    cli = agent == "github-copilot"
    sid, cwd, started = (path.parent.name if cli else path.stem), "", None
    for row in lines(path):
        kind = row.get("type")
        if kind == ("session.start" if cli else "session_start"):
            meta = _obj(row.get("data")) if cli else row
            if meta.get("parentSessionId") or meta.get("parent_session_id") or row.get("agentId"):
                return
            context = _obj(meta.get("context")) if cli else meta
            cwd = context.get("cwd") or context.get("gitRoot")
            sid = _id(meta.get("sessionId" if cli else "id")) or sid
            started = row.get("timestamp")
        elif kind == ("user.message" if cli else "message"):
            msg = _obj(row.get("data" if cli else "message"))
            if cli:
                if (row.get("agentId") or msg.get("isAutopilotContinuation")
                        or msg.get("source") not in (None, "user") or msg.get("attachments")):
                    continue
            elif not _user(msg) or msg.get("isSystem"):
                continue
            yield from _event(agent, sid, row.get("timestamp") or started,
                              cwd, msg.get("content"), warn, row.get("id"))


def _antigravity(agent, path, warn):
    # A provider may mirror the same conversation under brain/<id>/.../logs.
    sid = next((p.name for p in path.parents if p.parent.name == "brain"), path.parent.name)
    for row in lines(path):
        if row.get("type") != "USER_INPUT" or row.get("attachments"):
            continue
        if re.search(r"agent|system|tool|auto", _id(row.get("source")), re.I):
            continue
        content = text(row.get("content"))
        cwd = row.get("cwd")
        for tag in ("runtime_info", "ADDITIONAL_METADATA", "SYSTEM_MESSAGE", "t3_code_instructions"):
            start = f"<{tag}>"
            if start in content:
                before, _, tail = content.partition(start)
                detail, end, after = tail.partition(f"</{tag}>")
                if tag == "runtime_info" and end and not cwd:
                    match = re.search(r"(?:Command Working Directory:\s*|Active Workspaces:\s*-\s*)([^\n]+)", detail)
                    if match:
                        cwd = match[1].strip()
                content = before + after
        if "<user_request>" in content:
            content, end, _ = content.partition("<user_request>")[2].partition("</user_request>")
            if not end:
                continue
        yield from _event(agent, _id(row.get("conversation_id")) or sid, row.get("created_at"),
                          cwd, content, warn, row.get("id"))


def _snapshot(path):
    # VS Code appends mutations. Only use the final state (including removals).
    if path.suffix == ".json":
        return _obj(read_json(path))
    if path.stat().st_size > 32 << 20:
        raise ValueError
    doc = {}
    for line in read_lines(path):
        if not line.strip():
            continue
        patch = _obj(json.loads(line))
        op, value = patch.get("kind"), patch.get("v")
        if op == 0:
            doc = _obj(value)
            continue
        keys = patch.get("k")
        if not isinstance(keys, list) or not keys or keys[0] not in (
                "requests", "sessionId", "responderUsername", "workingDirectory"):
            continue
        node = doc
        for key in keys[:-1]:
            node = node[key]
        key = keys[-1]
        if op == 1:
            node[key] = value
        elif op == 2 and isinstance(node[key], list):
            pos = patch.get("i", len(node[key]))
            if not isinstance(pos, int) or pos < 0 or not isinstance(patch.get("v", []), list):
                raise ValueError
            node[key][pos:] = patch.get("v", [])
        elif op == 3:
            del node[key]
        else:
            raise ValueError
    return doc


def _vscode(agent, path, warn):
    doc = _snapshot(path)
    sid = _id(doc.get("sessionId")) or path.stem
    cwd = doc.get("workingDirectory") or _obj(_optional(path.parent.parent, "workspace.json")).get("folder")
    if not isinstance(doc.get("requests"), list):
        warn("unsupported")
        return
    for row in doc["requests"]:
        req = _obj(row)
        owner = _obj(req.get("agent"))
        ext = owner.get("extensionId")
        extension = (_obj(ext).get("value") if isinstance(ext, dict) else ext) or owner.get("id")
        marker = extension or doc.get("responderUsername") or req.get("modelId")
        if "copilot" not in _id(marker).lower() or req.get("isHidden") or req.get("isSystemInitiated"):
            continue
        yield from _event(agent, sid, req.get("timestamp") or doc.get("creationDate"), cwd,
                          _obj(req.get("message")).get("text"), warn, req.get("requestId"))


def _aider(agent, path, warn, home):
    cwd = "" if path.parent == home else str(path.parent)
    stamp, parts, fenced, size = None, [], "", 0
    for line in read_lines(path):
        fence = re.match(r"^\s*(\x60{3,}|~{3,})", line)
        if stamp and not fenced and line.startswith("#### ") and line.endswith("  "):
            size += len(line)
            if size > 2 << 20:
                raise ValueError
            parts.append(line[5:-2])
            continue
        if parts:
            yield from _event(agent, stamp, stamp, cwd, "\n".join(parts), warn)
            parts.clear()
            size = 0
        if fence:
            if not fenced:
                fenced = fence[1]
            elif line.strip() == fenced:
                fenced = ""
        elif not fenced and line.startswith("# aider chat started at "):
            try:
                local = datetime.strptime(line.removeprefix("# aider chat started at ").strip(), "%Y-%m-%d %H:%M:%S")
                stamp = local.astimezone().isoformat()
            except (ValueError, OSError, OverflowError):
                stamp = None
                warn("missing_date")
    if parts:
        yield from _event(agent, stamp, stamp, cwd, "\n".join(parts), warn)


def _layouts(agent):
    if agent == "antigravity":
        for root in (".gemini/antigravity", ".t3/userdata/providers/antigravity"):
            yield root + "/**/transcript.jsonl", _antigravity
    if agent == "cline":
        yield ".cline/data/sessions/*/*.messages.json", _thread
    if agent == "amp":
        yield ".local/share/amp/threads/*.json", _thread
    if agent == "factory-droid":
        yield ".factory/sessions/**/*.jsonl", _transcript
    if agent == "github-copilot":
        yield ".copilot/session-state/*/events.jsonl", _transcript
        for base in editor_paths(("Code", "Code - Insiders")):
            prefix = base + "/workspaceStorage/*/chatSessions/"
            for suffix in (".jsonl", ".json"):
                yield prefix + "*" + suffix, _vscode
    if agent == "aider":
        yield ".aider.chat.history.md", _aider
        for base in ("projects", "repos", "work", "dev", "src", "code", "workspace"):
            for layout in ("/*/", "/*/*/"):
                yield base + layout + ".aider.chat.history.md", _aider


def inputs(agent, home, *, history_only=False):
    """Include the project and ownership metadata that can change a task's route."""
    if agent in _EXTENSIONS:
        for base in editor_paths():
            prefix = f"{base}/globalStorage/{_EXTENSIONS[agent]}"
            patterns = ("tasks/*/ui_messages.json",)
            if not history_only:
                patterns += ("state/taskHistory.json", "tasks/_index.json")
            for tail in patterns:
                yield from files(home, f"{prefix}/{tail}")
    for pattern, reader in _layouts(agent):
        for path in files(home, pattern):
            yield path
            if history_only:
                continue
            if reader is _vscode:
                yield from files(path.parent.parent, "workspace.json")
            elif agent == "cline":
                yield from files(path.parent, path.name.removesuffix(".messages.json") + ".json")


def events(agent, home, warn):
    if agent in _EXTENSIONS:
        yield from tasks(agent, home, warn)
    snapshots = set()
    for pattern, reader in _layouts(agent):
        for path in files(home, pattern):
            if reader is _vscode:
                if path.suffix == ".jsonl":
                    snapshots.add(path.with_suffix(".json"))
                elif path in snapshots:
                    continue
            try:
                if reader is _aider:
                    yield from reader(agent, path, warn, home)
                else:
                    yield from reader(agent, path, warn)
            except (OSError, ValueError, TypeError, IndexError, KeyError, OverflowError, RecursionError):
                warn("unreadable")
