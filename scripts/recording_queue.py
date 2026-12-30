"""Durable, per-vault receipts for idempotent appends.

Reserve before competing for the vault lock. Only a vault lock owner may
advance a job. Policy changes serialize with reservation and Markdown writes.
"""

from contextlib import closing, contextmanager, nullcontext
from hashlib import sha256
import json
from pathlib import Path
import re
import secrets
import sqlite3
import time


def validate_task_id(task_id):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}", task_id):
        raise ValueError("Use a nonempty, opaque --task-id (up to 128 letters, digits, . _ : -).")
    return task_id


@contextmanager
def _database(vault_dir, *, write=False):
    path = Path(vault_dir).resolve() / "scripts" / ".runtime" / "recordings" / "queue.sqlite3"
    if path.resolve() != path:
        raise RuntimeError("Recording store must be local to the vault.")
    marker = path.with_name(".protected")
    privacy = path.with_name(".privacy")
    if (marker.exists() or privacy.exists()) and (not path.is_file() or not path.stat().st_size):
        raise RuntimeError("Protected recording store unavailable.")
    if not write and not path.is_file():
        yield None
        return
    if write:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        # External vaults may be Git repositories with no runtime ignore rule.
        try:
            with (path.parent / ".gitignore").open("x", encoding="ascii") as ignore:
                ignore.write("*\n")
        except FileExistsError:
            pass
    try:
        uri = path.as_uri() + ("?mode=rwc" if write else "?mode=ro")
        with closing(sqlite3.connect(uri, uri=True, timeout=2)) as db, db:
            db.row_factory = sqlite3.Row
            if privacy.exists() and db.execute(
                "SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name IN ('privacy_state','privacy_rules')"
            ).fetchone()[0] != 2:
                raise RuntimeError("Privacy store unavailable.")
            if marker.exists() and not db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='collection_policy'"
            ).fetchone():
                raise RuntimeError("Protected recording store unavailable.")
            if write:
                db.execute("PRAGMA secure_delete=ON")
                db.execute("""
                    CREATE TABLE IF NOT EXISTS recordings (
                        task TEXT PRIMARY KEY, digest TEXT NOT NULL,
                        source_id TEXT UNIQUE NOT NULL, stage TEXT NOT NULL,
                        data TEXT NOT NULL, touched INTEGER NOT NULL, replaces TEXT
                    )
                """)
                db.execute("CREATE INDEX IF NOT EXISTS unfinished ON recordings(touched) WHERE stage != 'done'")
            yield db
            if write and not privacy.exists() and db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='privacy_state'"
            ).fetchone():
                privacy.touch(mode=0o600)
            if write and not marker.exists() and db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='collection_policy'"
            ).fetchone():
                marker.touch(mode=0o600)
    except sqlite3.Error as exc:
        raise RuntimeError(f"Cannot access recording queue: {exc}") from exc


@contextmanager
def transaction(vault_dir):
    with _database(vault_dir, write=True) as db:
        db.execute("BEGIN IMMEDIATE")
        yield db


def cancel(db, task_id):
    """Discard pending payloads and retire saved receipts without deleting sources."""
    row = db.execute("SELECT stage,source_id FROM recordings WHERE task=?", (task_id,)).fetchone()
    if row and row["stage"] in ("pending", "held"):
        # A crash can occur after replacing Markdown but before marking the job saved.
        # Retain just the random marker, never the task, session or pending payload.
        db.execute("INSERT OR IGNORE INTO collection_suspended VALUES (?)", (row["source_id"],))
        db.execute("DELETE FROM recordings WHERE task=?", (task_id,))
        db.execute("DELETE FROM collection_origins WHERE source_id=?", (row["source_id"],))
    elif row and row["stage"] == "saved":
        db.execute("UPDATE recordings SET stage='blocked', data='{}' WHERE task=?", (task_id,))


def task_status(vault_dir, task_id):
    with _database(vault_dir) as db:
        if db is None:
            return None
        row = db.execute("SELECT stage FROM recordings WHERE task=?", (task_id,)).fetchone()
        return row["stage"] if row else None


def reserve(vault_dir, task_id, request, today, *, db=None, origin=None):
    """Freeze implicit dates on first submission, even if a later retry crosses midnight."""
    validate_task_id(task_id)
    digest = sha256(json.dumps(request, sort_keys=True).encode()).hexdigest()
    frozen = dict(request, date_str=request.get("date_str") or today)
    with (transaction(vault_dir) if db is None else nullcontext(db)) as db:
        from collection_policy import Denied, current, read, remember
        from visibility import get

        if get(db, "job") or get(db, "pause_all") or get(db, "revoked:" + sha256(task_id.encode()).hexdigest()):
            raise Denied()

        config = read(db)
        if config:
            if not origin or not origin.topics:
                raise Denied()
            if request.get("raw_category_path"):
                bound, _ = current(db, request["raw_category_path"])
                if (origin.projects != bound.projects or origin.turn != bound.turn
                        or origin.session != bound.session or origin.topics[0] != bound.topics[0]):
                    raise Denied()
            origin.check(config)
        inserted = db.execute("""
            INSERT INTO recordings VALUES (?, ?, ?, 'pending', ?, ?, ?)
            ON CONFLICT(task) DO NOTHING
        """, (task_id, digest, secrets.token_hex(8), json.dumps(frozen), time.time_ns(),
              request.get("supersedes")))
        if request.get("supersedes"):
            check_replacement(vault_dir, request["supersedes"], task_id, db=db)
        row = db.execute("SELECT digest, source_id, stage FROM recordings WHERE task=?", (task_id,)).fetchone()
        if row["digest"] != digest:
            raise ValueError("This task ID already has different content or options. Check its record first.")
        if inserted.rowcount:
            remember(db, row["source_id"], origin)
        return row["source_id"], inserted.rowcount == 1, row["stage"]


def check_replacement(vault_dir, previous, task_id=None, *, db=None):
    """A failed index refresh can leave an existing replacement invisible to search."""
    if db is None:
        with _database(vault_dir) as reader:
            if reader is not None:
                check_replacement(vault_dir, previous, task_id, db=reader)
        return
    if db.execute("""
        SELECT 1 FROM recordings WHERE stage IN ('pending','saved') AND replaces=? AND task IS NOT ?
    """, (previous, task_id)).fetchone():
        raise ValueError("A replacement is already queued for this source. Run recover first.")


def load_job(vault_dir, task_id, *, db=None):
    with (transaction(vault_dir) if db is None else nullcontext(db)) as db:
        row = db.execute("SELECT * FROM recordings WHERE task=?", (task_id,)).fetchone()
        if row is None:
            raise ValueError("Unknown recording task.")
        # Rotate attempted jobs so a persistent failure cannot starve later jobs.
        if row["stage"] != "done":
            db.execute("UPDATE recordings SET touched=? WHERE task=?", (time.time_ns(), task_id))
        return row["stage"], row["source_id"], json.loads(row["data"])


def reject_invalid(vault_dir, task_id):
    """A rejected pre-write validation must leave the ID available for correction."""
    with transaction(vault_dir) as db:
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='collection_origins'").fetchone():
            db.execute("""DELETE FROM collection_origins WHERE source_id IN
                          (SELECT source_id FROM recordings WHERE task=? AND stage='pending')""", (task_id,))
        db.execute("DELETE FROM recordings WHERE task=? AND stage='pending'", (task_id,))


def mark_saved(vault_dir, task_id, result, *, db=None):
    # Replace the queued body with a small receipt as soon as Markdown is durable.
    receipt = {k: result[k] for k in ("source_id", "log_path", "category_path") if k in result}
    if result.get("session"):
        from collection_policy import key
        receipt["session_ref"] = key(result["session"])
    else:
        receipt["session_ref"] = result.get("session_ref")
    with (transaction(vault_dir) if db is None else nullcontext(db)) as db:
        db.execute("UPDATE recordings SET stage='saved', data=? WHERE task=? AND stage!='blocked'",
                   (json.dumps(receipt), task_id))


def mark_done(vault_dir, task_id):
    with transaction(vault_dir) as db:
        row = db.execute("SELECT data FROM recordings WHERE task=? AND stage='saved'", (task_id,)).fetchone()
        if row:
            receipt = json.loads(row["data"])
            receipt.pop("session_ref", None)
            db.execute("UPDATE recordings SET stage='done', data=? WHERE task=?", (json.dumps(receipt), task_id))


def pending_scopes(db):
    """Project only routing fields from pending requests and saved receipts."""
    if db is None or not db.execute("SELECT 1 FROM recordings WHERE stage IN ('pending','saved') LIMIT 1").fetchone():
        return ()
    return db.execute("""
        SELECT source_id, stage, json_type(data, '$.session_ref') IS NOT NULL AS known_session,
               COALESCE(json_extract(data, '$.log_path'), json_extract(data, '$.log_file')) AS log_path,
               json_extract(data, '$.date_str') AS day,
               COALESCE(json_extract(data, '$.raw_category_path'),
                        (SELECT group_concat(value, '/') FROM json_each(r.data, '$.category_path'))) AS topic,
               json_extract(data, '$.session') AS session,
               json_extract(data, '$.session_ref') AS session_ref
          FROM recordings AS r WHERE stage IN ('pending','saved')
    """)


def pending(vault_dir, limit=0, task_id=None):
    where = "stage IN ('pending','saved')"
    params = ()
    if task_id is not None:
        where += " AND task=?"
        params = (validate_task_id(task_id),)
    with _database(vault_dir) as db:
        if db is None:
            return 0, []
        count = db.execute(f"SELECT COUNT(*) FROM recordings WHERE {where}", params).fetchone()[0]
        rows = db.execute(f"""
            SELECT task AS task_id, source_id, stage FROM recordings WHERE {where}
            ORDER BY touched, task LIMIT ?
        """, (*params, limit)) if limit else ()
        return count, [dict(row) for row in rows]
