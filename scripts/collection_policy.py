"""Vault-local collection policy. Authorize before staging and again before writing."""

from contextvars import ContextVar
from dataclasses import asdict, dataclass
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import time
from unicodedata import normalize

from collection_content import MODES, collection_entry, sensitive, unsafe_structure
from hierarchical_classifier import CATEGORY_LEVELS, node_matches, normalize_name, parse_rules_from_markdown
from recording_queue import _database, cancel, transaction


class Denied(RuntimeError):
    """Never attach the rejected request, path or session to a diagnostic."""

    def __init__(self):
        super().__init__("Recording skipped by collection policy.")


def key(value):
    return sha256(value.encode("utf-8")).hexdigest()[:32]


def roots(path):
    """Match resolved directory boundaries, including nested worktrees."""
    if not isinstance(path, (str, Path)) or not Path(path).is_absolute():
        return []
    try:
        folder = Path(path).resolve(strict=True)
        if folder.is_dir():
            return [key(os.path.normcase(str(p))) for p in (folder, *folder.parents)]
    except (OSError, RuntimeError, ValueError):
        pass
    return []


def topic(path):
    """A list of opaque prefix IDs, so matching never compares string prefixes."""
    if isinstance(path, str):
        path = re.split(r"[/>]", path)
    if not path or len(path) > CATEGORY_LEVELS:
        raise Denied()
    parts = []
    for label in path:
        label = normalize("NFKC", label)
        if re.search(r"[\x00-\x1f|/\\>\x7f]", label) or sensitive(label):
            raise Denied()
        part = normalize_name(label)
        if part in ("", ".", ".."):
            raise Denied()
        parts.append(part)
    return [key("/".join(parts[:i])) for i in range(1, len(parts) + 1)]


def _table(db, name):
    return db is not None and db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)
    ).fetchone() is not None


def _ids(items):
    return isinstance(items, list) and all(
        isinstance(item, str) and re.fullmatch("[a-f0-9]{32}", item) for item in items
    )


def read(db):
    if not _table(db, "collection_policy"):
        if _table(db, "collection_origins"):
            raise Denied()
        return None
    row = db.execute("SELECT data FROM collection_policy WHERE id=1").fetchone()
    try:
        config = json.loads(row[0]) if row else None
        if (not isinstance(config, dict)
                or set(config) - {"mode"} != {"paused", "allow", "sessions", "projects", "topics"}
                or config.get("mode", "work") not in MODES
                or not isinstance(config["paused"], bool)
                or not all(_ids(config[k]) for k in ("sessions", "projects", "topics"))
                or not isinstance(config["allow"], list)
                or not all(isinstance(pair, list) and len(pair) == 2 and _ids(pair[:1])
                           and _ids(pair[1]) and pair[1] for pair in config["allow"])
                or not _table(db, "collection_origins") or not _table(db, "collection_suspended")):
            raise Denied()
        # Existing protected vaults retain their original Work behavior.
        config.setdefault("mode", "work")
        return config
    except (TypeError, ValueError, RecursionError):
        raise Denied() from None


def enable(db, mode="work"):
    if mode not in MODES:
        raise Denied()
    config = read(db)
    if config is None:
        config = dict(mode=mode, paused=False, allow=[], projects=[], topics=[], sessions=[])
        db.execute("CREATE TABLE collection_policy(id INTEGER PRIMARY KEY, data TEXT NOT NULL)")
        db.execute("INSERT INTO collection_policy VALUES (1, ?)", (json.dumps(config),))
        db.execute("CREATE TABLE collection_origins(source_id TEXT PRIMARY KEY, data TEXT NOT NULL)")
        db.execute("CREATE TABLE collection_suspended(source_id TEXT PRIMARY KEY)")
        # Never replay or discard unknown requests just because a hook was installed.
        db.execute("UPDATE recordings SET stage='held' WHERE stage='pending'")
        db.execute("UPDATE recordings SET stage='blocked', data='{}' WHERE stage='saved'")
    return config


def initialize_mode(vault_dir, mode):
    """Bind a protected workspace once. Never relabel a journal or its queued work."""
    if mode not in MODES:
        raise ValueError("Choose work or personal.")
    path = Path(vault_dir)
    if mode == "personal" and any((parent / "Classification_Rules.md").is_file()
                                  for parent in path.resolve().parents):
        raise ValueError("Keep Personal outside existing workspaces.")
    if mode == "personal" and path.exists() and any(path.iterdir()):
        with _database(vault_dir) as db:
            if (read(db) or {}).get("mode") != mode:
                raise ValueError("Use an empty, separate --vault-dir for Personal.")
    with transaction(vault_dir) as db:
        config = read(db)
        if config and config["mode"] != mode:
            raise ValueError("This workspace already has a mode. Use a separate --vault-dir.")
        if not config:
            enable(db, mode)


def permits(config, session, projects, topics=()):
    if (not config or config["paused"] or not projects or session in config["sessions"]
            or set(config["projects"]).intersection(projects)):
        return False
    allowed = {t[-1] for p, t in config["allow"]
               if p in projects and not set(config["topics"]).intersection(t)}
    if session and not allowed:
        return False
    return all(not set(config["topics"]).intersection(path)
               and (not session or allowed.intersection(path)) for path in topics)


def mentions_blocked(config, tree, text):
    """Match blocked rule labels and keywords beyond the classifier's opening window."""
    if not config["topics"]:
        return False
    if tree.errors:
        return True
    text = normalize_name(normalize("NFKC", text))
    compact = text.replace(" ", "")
    # A longer, allowed sibling consumes its own name (e.g. 'Test Two' vs 'Test').
    names = {}
    for path, node in tree.nodes.items():
        ref = topic(path)
        blocked = bool(set(ref).intersection(config["topics"]))
        if blocked and node_matches(node, text, compact):
            return True
        name = normalize_name(path[-1])
        # A common leaf (e.g. Projects/*/Testing) is not a unique topic name.
        names[name] = ref[-1] in config["topics"] and names.get(name, True)
    if not any(names.values()):
        return False
    labels = "|".join(map(re.escape, sorted(names, key=len, reverse=True)))
    pattern = r"(?<![a-z0-9])(?:" + labels + r")(?![a-z0-9])"
    return any(names[m.group()] for m in re.finditer(pattern, text))


def blocked_message(vault_dir, config, text):
    if not config["topics"]:
        return False
    try:
        tree = parse_rules_from_markdown(Path(vault_dir) / "Classification_Rules.md")
        return mentions_blocked(config, tree, text)
    except (OSError, ValueError, Denied):
        return True


# The table name and Codex IDs are stable on disk across upgrades. Other
# providers get distinct namespaces even if two hosts reuse a session UUID.
AGENT_ID = r"[a-z][a-z0-9_-]{0,31}"
TURN_ID = AGENT_ID + r"-[a-f0-9]{32}"
binding = ContextVar("hook_binding", default=None)
_NATIVE = {
    "codex": ("CODEX_THREAD_ID", "CODEX_SESSION_ID"),
    "claude": ("CLAUDE_CODE_SESSION_ID",),
    "gemini": ("GEMINI_SESSION_ID", "GEMINI_CLI_SESSION_ID"),
    "opencode": ("OPENCODE_SESSION_ID",),
}


def session_key(agent, sid):
    if not isinstance(agent, str) or not re.fullmatch(AGENT_ID, agent):
        raise Denied()
    return key(sid if agent == "codex" else agent + ":" + sid)


def _native_ids():
    return [(agent, os.environ[k]) for agent, names in _NATIVE.items() for k in names
            if os.environ.get(k, "").strip()]


def _hosts():
    hosts = {agent for agent, _ in _native_ids()}
    for agent, names in (("codex", ("CODEX_CI", "CODEX_SHELL", "CODEX_TOOL_CALL_ID")),
                         ("claude", ("CLAUDECODE",)), ("gemini", ("GEMINI_CLI",)),
                         ("opencode", ("OPENCODE",))):
        if any(os.environ.get(k) for k in names):
            hosts.add(agent)
    return hosts


def _sessions():
    ids = _native_ids()
    if len(_hosts()) > 1:
        # A nested host cannot borrow an outer agent's turn.
        return []
    return list(dict.fromkeys(session_key(agent, sid) for agent, sid in ids))


def agent_environment():
    return binding.get() is not None or bool(_hosts()) or any(os.environ.get(k) for k in (
        "AGENT2TOPIC_AGENT_ID", "PAGENT_AGENT_ID",
        "AGENT2TOPIC_SESSION_ID", "PAGENT_SESSION_ID",
    ))


@dataclass
class Origin:
    session: str | None
    projects: list
    turn: str | None
    topics: list

    def check(self, config):
        if not self.topics or not permits(config, self.session, self.projects, self.topics):
            raise Denied()

    def encode(self):
        return json.dumps(asdict(self))

    @classmethod
    def decode(cls, data):
        try:
            obj = cls(**json.loads(data))
            if (not _ids(obj.projects) or not isinstance(obj.topics, list)
                    or not all(_ids(t) and t for t in obj.topics)
                    or (obj.session is None and obj.turn is not None)
                    or (obj.session is not None and (
                        not _ids([obj.session]) or not re.fullmatch(TURN_ID, obj.turn)
                    ))):
                raise Denied()
            return obj
        except (ValueError, TypeError, RecursionError):
            raise Denied() from None


def _turn(db, sessions):
    if _table(db, "codex_turns"):
        token = binding.get()
        if token is not None:
            if not re.fullmatch(TURN_ID, token) or _hosts() - {token.rsplit("-", 1)[0]}:
                return None
            row = db.execute("""
                SELECT * FROM codex_turns WHERE task=? AND expires>?
                AND state IN ('active','reminded')
            """, (token, time.time())).fetchone()
            if not row or (_native_ids() and row["session"] not in sessions):
                return None
            return row
        for session in sessions:
            result = db.execute("""
                SELECT * FROM codex_turns WHERE session=? AND expires>?
                AND state IN ('active','reminded')
            """, (session, time.time())).fetchone()
            if result:
                return result
    return None


def revoke_current(db, agent):
    row = _turn(db, [session_key(a, sid) for a, sid in _native_ids() if a == agent])
    if row:
        revoke_turn(db, row)


def bound_turn(db, config, projects):
    sessions = _sessions()
    row = _turn(db, sessions)
    if (row and "project" in row.keys() and row["project"] == json.dumps(projects)
            and all(permits(config, session, projects) for session in sessions)):
        return row
    return None


def current(db, path, *, automatic=False):
    """Only an unconfigured standalone CLI retains the legacy append contract."""
    from visibility import get
    if get(db, "job") or get(db, "pause_all"):
        raise Denied()
    config = read(db)
    if config is None:
        if automatic or binding.get() is not None:
            raise Denied()
        return None, None
    projects = roots(os.getcwd())
    session = task = receipt = None
    if automatic or agent_environment():
        row = bound_turn(db, config, projects)
        if not row:
            raise Denied()
        session, task, receipt = row["session"], row["task"], row["receipt"]
    origin = Origin(session, projects, task, [topic(path)])
    origin.check(config)
    return origin, receipt


def preflight(vault_dir, path, *, automatic=False):
    try:
        with _database(vault_dir) as db:
            return current(db, path, automatic=automatic)
    except (OSError, RuntimeError, ValueError):
        raise Denied() from None


def inspect_fields(origin, request, task_id, mode="work"):
    if origin is None:
        return
    if (unsafe_structure(request) or request["auto_create_rule"] or not request["escape_headings"]
            or (not origin.session and request.get("agent"))
            or request["session"] or (task_id and sensitive(task_id))
            or (request["log_file"] and not re.fullmatch(
                r"(?:\d{4}-\d\d[/\\])?\d{4}-\d\d-\d\d\.md", request["log_file"]))
            or (request["date_str"] and not re.fullmatch(r"\d{4}-\d\d-\d\d", request["date_str"]))):
        raise Denied()
    if not collection_entry(request, mode, automatic=bool(origin.session)):
        raise Denied()
    if origin.session:
        values = json.dumps([*request.values(), task_id], ensure_ascii=False)
        if any(
            raw and (raw in values if len(raw) >= 8 else
                     re.search(r"(?<![\w-])" + re.escape(raw) + r"(?![\w-])", values))
            for _, raw in _native_ids()
        ):
            raise Denied()


def remember(db, source_id, origin):
    if origin is not None:
        db.execute("INSERT INTO collection_origins VALUES (?, ?)", (source_id, origin.encode()))


def recorded(db, source_id):
    row = db.execute("SELECT data FROM collection_origins WHERE source_id=?", (source_id,)).fetchone()
    if not row:
        raise Denied()
    return Origin.decode(row[0])


def suspended_sources(db):
    """A vault refresh must not retry a saved entry behind the queue's back."""
    config = read(db)
    if not config:
        return set()
    suspended = {row[0] for row in db.execute("SELECT source_id FROM collection_suspended")}
    for row in db.execute("""
        SELECT r.source_id, r.stage, o.data FROM recordings r
        LEFT JOIN collection_origins o ON r.source_id=o.source_id
        WHERE r.stage!='done' OR o.source_id IS NOT NULL
    """):
        if row["stage"] in ("blocked", "held", "pending"):
            suspended.add(row["source_id"])
            continue
        try:
            Origin.decode(row["data"]).check(config)
        except Denied:
            suspended.add(row["source_id"])
    return suspended


def _revoke(db, config, turn=None):
    jobs = db.execute("""
        SELECT task, source_id FROM recordings WHERE stage IN ('pending','saved')
    """).fetchall()
    for job in jobs:
        try:
            origin = recorded(db, job["source_id"])
            origin.check(config)
            if turn and origin.turn == turn:
                raise Denied()
        except Denied:
            cancel(db, job["task"])


def revoke_turn(db, row):
    db.execute("UPDATE codex_turns SET state='closed' WHERE turn=?", (row["turn"],))
    _revoke(db, read(db), row["task"])


def close_turn(vault_dir, *, agent=None):
    """A rejected append is not a missing record. Never initialize an empty vault."""
    try:
        sessions = (_sessions() if agent is None else
                    [session_key(a, sid) for a, sid in _native_ids() if a == agent])
        if not sessions and binding.get() is None:
            return
        with _database(vault_dir) as db:
            if not read(db):
                return
            row = _turn(db, sessions)
        if row:
            with transaction(vault_dir) as db:
                revoke_turn(db, row)
    except (OSError, RuntimeError, ValueError):
        pass


def status(vault_dir):
    from visibility import get
    with _database(vault_dir) as db:
        config = read(db)
        mode = config["mode"] if config else "work"
        if get(db, "pause_all"):
            return dict(mode=mode, protected=bool(config), paused=True, pause_all=True)
        if not config:
            return dict(mode=mode, protected=False)
        held = db.execute("SELECT COUNT(*) FROM recordings WHERE stage='held'").fetchone()[0]
        return dict(mode=mode, protected=True, paused=config["paused"], held=held,
                    **{k: len(v) for k, v in config.items() if isinstance(v, list)})


def configure(vault_dir, action, project=None, path=None, *, session_ref=None, db=None):
    from contextlib import nullcontext
    from visibility import advance, get, put
    standalone = db is None
    sessions = [session_ref] if session_ref else _sessions()
    if not _ids(sessions):
        raise ValueError("Invalid session reference.")

    if action == "allow" or action.endswith("-project"):
        projects = roots(os.path.abspath(project)) if project else []
        if not projects:
            raise ValueError("Use --project with an existing project directory.")
    if action == "allow" or action.endswith("-topic"):
        labels = topic(path)
    with (transaction(vault_dir) if db is None else nullcontext(db)) as db:
        if get(db, "job"):
            raise Denied()
        if binding.get() is not None:
            row = bound_turn(db, read(db), roots(os.getcwd()))
            if not row or action not in ("block-session", "skip-turn"):
                raise Denied()
            sessions = [row["session"]]
        if action.endswith("-session") and not sessions:
            raise ValueError("A current agent session is required.")
        config = enable(db)
        turn = None
        if action == "skip-turn":
            row = _turn(db, sessions)
            if not row:
                raise ValueError("No active turn.")
            turn = row["task"]
            db.execute("UPDATE codex_turns SET state='closed' WHERE turn=?", (row["turn"],))
        elif action in ("pause", "resume"):
            config["paused"] = action == "pause"
        else:
            if action == "allow":
                target, values = config["allow"], [[projects[0], labels]]
            elif action.endswith("-session"):
                target, values = config["sessions"], sessions
            elif action.endswith("-project"):
                target, values = config["projects"], [projects[0]]
            elif action.endswith("-topic"):
                target, values = config["topics"], [labels[-1]]
            else:
                raise ValueError("Unknown policy action.")
            for value in values:
                if action.startswith("unblock-"):
                    if value in target:
                        target.remove(value)
                elif value not in target:
                    target.append(value)
        db.execute("UPDATE collection_policy SET data=? WHERE id=1", (json.dumps(config),))
        put(db, "policy_version", get(db, "policy_version", 0) + 1)
        if action.startswith(("block-", "unblock-")):
            advance(db)
        if _table(db, "codex_turns"):
            if action == "block-session":
                db.executemany("DELETE FROM codex_turns WHERE session=?", [(s,) for s in sessions])
            elif action in ("pause", "block-topic", "block-project"):
                rows = db.execute("SELECT * FROM codex_turns WHERE state!='closed'").fetchall()
                for row in rows:
                    project = json.loads(row["project"]) if "project" in row.keys() and row["project"] else []
                    if not permits(config, row["session"], project):
                        db.execute("UPDATE codex_turns SET state='closed' WHERE turn=?", (row["turn"],))
        if action.startswith("block-") or action == "pause":
            # A legacy request with unknown origin cannot be proven out of scope.
            db.execute("""INSERT OR IGNORE INTO collection_suspended
                          SELECT source_id FROM recordings WHERE stage='held'""")
            db.execute("DELETE FROM recordings WHERE stage='held'")
        _revoke(db, config, turn)
    if standalone and action.startswith(("block-", "unblock-")):
        from topic_controls import refresh_if_idle
        refresh_if_idle(vault_dir)
