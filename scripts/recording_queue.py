"""Durable, per-vault receipts for idempotent appends.

Reserve before competing for the vault lock. Only a vault lock owner may
advance a job. No SQLite transaction spans a Markdown write or classifier run.
"""

from contextlib import closing, contextmanager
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
    path = Path(vault_dir).absolute() / "scripts" / ".runtime" / "recordings" / "queue.sqlite3"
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
    except sqlite3.Error as exc:
        raise RuntimeError(f"Cannot access recording queue: {exc}") from exc


def task_status(vault_dir, task_id):
    with _database(vault_dir) as db:
        if db is None:
            return None
        row = db.execute("SELECT stage FROM recordings WHERE task=?", (task_id,)).fetchone()
        return row["stage"] if row else None


def reserve(vault_dir, task_id, request, today):
    """Freeze implicit dates on first submission, even if a later retry crosses midnight."""
    validate_task_id(task_id)
    digest = sha256(json.dumps(request, sort_keys=True).encode()).hexdigest()
    frozen = dict(request, date_str=request.get("date_str") or today)
    with _database(vault_dir, write=True) as db:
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
        return row["source_id"], inserted.rowcount == 1, row["stage"]


def check_replacement(vault_dir, previous, task_id=None, *, db=None):
    """A failed index refresh can leave an existing replacement invisible to search."""
    if db is None:
        with _database(vault_dir) as reader:
            if reader is not None:
                check_replacement(vault_dir, previous, task_id, db=reader)
        return
    if db.execute("""
        SELECT 1 FROM recordings WHERE stage != 'done' AND replaces=? AND task IS NOT ?
    """, (previous, task_id)).fetchone():
        raise ValueError("A replacement is already queued for this source. Run recover first.")


def load_job(vault_dir, task_id):
    with _database(vault_dir, write=True) as db:
        row = db.execute("SELECT * FROM recordings WHERE task=?", (task_id,)).fetchone()
        if row is None:
            raise ValueError("Unknown recording task.")
        # Rotate attempted jobs so a persistent failure cannot starve later jobs.
        if row["stage"] != "done":
            db.execute("UPDATE recordings SET touched=? WHERE task=?", (time.time_ns(), task_id))
        return row["stage"], row["source_id"], json.loads(row["data"])


def reject_invalid(vault_dir, task_id):
    """A rejected pre-write validation must leave the ID available for correction."""
    with _database(vault_dir, write=True) as db:
        db.execute("DELETE FROM recordings WHERE task=? AND stage='pending'", (task_id,))


def mark_saved(vault_dir, task_id, result):
    # Replace the queued body with a small receipt as soon as Markdown is durable.
    with _database(vault_dir, write=True) as db:
        db.execute("UPDATE recordings SET stage='saved', data=? WHERE task=?",
                   (json.dumps(result), task_id))


def mark_done(vault_dir, task_id):
    with _database(vault_dir, write=True) as db:
        db.execute("UPDATE recordings SET stage='done' WHERE task=?", (task_id,))


def pending(vault_dir, limit=0, task_id=None):
    where = "stage != 'done'"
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
