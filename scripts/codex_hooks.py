"""Opt-in local Codex hooks. Persist only opaque keys, lifecycle and expiry."""

from hashlib import sha256
import os
import re
import time

from recording_queue import _database, task_status


_SKIP = re.compile(
    r"\bread[- ]?only\b|\b(?:plan|review|analysis|explanation) only\b|"
    r"\b(?:no|without|skip|do not|don['’]t|never|stop)\s+(?:use\s+|any\s+|keep a\s+|work\s+)?"
    r"(?:a2t|agent2topic|logs?|logging|record(?:s|ing)?|edit(?:s|ing)?|save|append|"
    r"chang(?:e|es|ing)|writ(?:e|ing)|modif(?:y|ying|ications?))\b|"
    r"읽기\s*전용|(?:검토|분석|확인|설명|계획|리뷰|답변)만|"
    r"(?:기록|일지|로그|a2t|저장|수정|변경|작성).{0,16}?"
    r"(?:생략|금지|없이|하지\s*마|하지\s*말|하지\s*않|지\s*마|지\s*말|안\s*해|쓰지)|"
    r"^(?:thanks?|ok|status|고마워|감사|ㅇㅋ|진행\s*상황)[!?. ]*$",
    re.I,
)
_NO_RESULT = re.compile(
    r"\b(?:no|none|nothing|not|never|wasn['’]t|weren['’]t|haven['’]t|hasn['’]t|"
    r"would|should|could|will|to be)\b[^.!?\n]{0,45}\b(?:implemented|fixed|edited|"
    r"updated|added|created|written|changed|removed|refactored|committed|pushed|"
    r"deployed|merged|passed)\b",
    re.I,
)
_COMPLETED = re.compile(
    r"\b(?:implemented|fixed|edited|updated|added|created|wrote|changed|removed|"
    r"refactored|committed|pushed|deployed|merged|ran (?:the )?tests?|"
    r"tests? passed|\d+ passed)\b|"
    r"(?:구현|수정|추가|변경|생성|작성|삭제|반영|적용|저장|커밋|푸시|배포|"
    r"리팩터링|테스트|검증|실행)(?:을|를)?\s*(?:했|하였|완료|함|됐|되었)|"
    r"(?:테스트|\d+\s*개).{0,15}통과",
    re.I,
)
_REMINDER = (
    "If this turn completed material work and recording is allowed and still missing, "
    "follow the existing local Agent2Topic recording instructions once. Use append "
    "with --task-id {}. Do not search history or repeat work. If already submitted, "
    "read-only, opted out, or unsure, finish without recording."
)


def _key(value):
    return sha256(value.encode("utf-8")).hexdigest()[:32]


def _active_turn(vault_dir):
    """Resolve the CLI process to a live turn without creating hook state."""
    sessions = [os.environ.get(name) for name in ("CODEX_THREAD_ID", "CODEX_SESSION_ID")]
    if not any(sessions):
        return None
    with _database(vault_dir) as db:
        if db is None or not db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='codex_turns'"
        ).fetchone():
            return None
        for session in sessions:
            if session:
                row = db.execute("""
                    SELECT turn, receipt FROM codex_turns WHERE session=? AND expires>?
                    AND state IN ('active', 'reminded')
                """, (_key(session), time.time())).fetchone()
                if row:
                    return row
    return None


def active_task_id(vault_dir):
    row = _active_turn(vault_dir)
    return row["receipt"] if row else None


def associate_task(vault_dir, task_id, *, expected_turn=None):
    """Keep a successful explicit reservation associated with its original turn."""
    row = _active_turn(vault_dir)
    if row and (expected_turn is None or row["receipt"] == expected_turn):
        with _database(vault_dir, write=True) as db:
            db.execute("""
                UPDATE codex_turns SET receipt=? WHERE turn=? AND receipt=? AND expires>?
                AND state IN ('active', 'reminded')
            """, (task_id, row["turn"], row["receipt"], time.time()))


def handle_event(vault_dir, event, recover=None):
    """Return synchronous hook output. Neither prompts nor replies leave this call."""
    name = event.get("hook_event_name")
    sid, tid = event.get("session_id"), event.get("turn_id")
    if (name not in ("UserPromptSubmit", "Stop", "Interrupt")
            or event.get("agent_id") or event.get("agent_type")
            or not all(isinstance(s, str) and s.strip() for s in (sid, tid))):
        return {}

    session = _key(sid)
    turn = "codex-" + _key(session + ":" + tid)
    now = int(time.time())
    plan = event.get("permission_mode") == "plan"
    with _database(vault_dir, write=True) as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS codex_turns (
                turn TEXT PRIMARY KEY, session TEXT NOT NULL, task TEXT NOT NULL,
                receipt TEXT NOT NULL, state TEXT NOT NULL, expires INTEGER NOT NULL
            )
        """)
        # Serialize the match and transition so duplicate Stops cannot both continue.
        db.execute("BEGIN IMMEDIATE")
        db.execute("DELETE FROM codex_turns WHERE expires<=?", (now,))
        row = db.execute("SELECT * FROM codex_turns WHERE turn=?", (turn,)).fetchone()
        if name == "UserPromptSubmit":
            prompt = event.get("prompt")
            skip = plan or not isinstance(prompt, str) or not prompt.strip() or _SKIP.search(prompt)
            # A Stop continuation can be delivered as a new user prompt. Only
            # transfer the key from a live reminder for this same session.
            prior = db.execute("""
                SELECT * FROM codex_turns WHERE session=? AND state='reminded'
            """, (session,)).fetchone()
            resumed = prior and not plan and prompt == _REMINDER.format(prior["task"])
            if row:
                if skip and not resumed:
                    db.execute("UPDATE codex_turns SET state='closed' WHERE turn=?", (turn,))
                return {}
            db.execute("UPDATE codex_turns SET state='closed' WHERE session=? AND state!='closed'",
                       (session,))
            values = ((prior["task"], prior["receipt"], "reminded", prior["expires"]) if resumed
                      else (turn, turn, "closed" if skip else "active", now + 86400))
            db.execute("INSERT INTO codex_turns VALUES (?, ?, ?, ?, ?, ?)", (turn, session, *values))
            return {}

        if not row or row["state"] == "closed":
            return {}
        if row["state"] == "reminded" and name == "Stop" and not event.get("stop_hook_active"):
            return {}
        db.execute("UPDATE codex_turns SET state='closed' WHERE turn=?", (turn,))
        if plan or name == "Interrupt":
            return {}
        receipt = row["receipt"]
        status = task_status(vault_dir, receipt)
        reply = event.get("last_assistant_message")
        if (status is None and not event.get("stop_hook_active")
                and isinstance(reply, str) and _COMPLETED.search(_NO_RESULT.sub("", reply))):
            db.execute("UPDATE codex_turns SET state='reminded', expires=? WHERE turn=?",
                       (now + 900, turn))
            return {"decision": "block", "reason": _REMINDER.format(turn)}

    if status in ("pending", "saved") and recover:
        recover(receipt)
    return {}
