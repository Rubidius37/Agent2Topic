"""Opt-in local Codex hooks. Persist only opaque keys, lifecycle and expiry."""

import json
import os
import re
import time

import collection_policy as policy
from collection_content import collection_prompt, safe_reply
from recording_queue import _database, transaction


_SKIP = re.compile(
    r"\b(?:no need to|do not want (?:this|it)|don['’]t want (?:this|it))\s+(?:be\s+)?"
    r"(?:record|log|sav)(?:e|ed|ged)?\b|"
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
_STOP_OPTOUT = re.compile(
    r"\b(?:skip|do not|don['’]t|never|stop|no)\s+(?:a2t\s+)?"
    r"(?:logs?|logging|record(?:s|ing)?|append)\b|"
    r"(?:기록|일지|로그|a2t).{0,12}?(?:생략|금지|하지\s*마|하지\s*말|하지\s*않|쓰지)",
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
    "follow the local Agent2Topic instructions once. Run policy check --path <topic> "
    "before preparing a summary. If allowed, use append --stdin --compact "
    "with --task-id {}. Do not search history or repeat work. If already submitted, "
    "read-only, opted out, or unsure, finish without recording."
)
_PERSONAL_REMINDER = (
    "Personal mode is enabled for this workspace. If there is a useful outcome to keep, "
    "run policy check --path <topic> and, only if allowed, append --stdin --compact "
    "with --task-id {} once. Summarize in your own words. Omit identifiers, credentials, "
    "verbatim messages and attachments. Do not record opt-outs, small talk or uncertain content."
)


def eligible_prompt(prompt, mode):
    return collection_prompt(prompt, mode) and not _SKIP.search(prompt)


def _active_turn(vault_dir):
    """Resolve the CLI process to a live turn without creating hook state."""
    with _database(vault_dir) as db:
        return policy.bound_turn(db, policy.read(db), policy.roots(os.getcwd()))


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
            or event.get("agent_id") or event.get("agent_type")):
        return {}
    session = policy.key(sid) if isinstance(sid, str) and sid.strip() else None
    turn = ("codex-" + policy.key(session + ":" + tid)
            if session and isinstance(tid, str) and tid.strip() else None)
    projects = policy.roots(event.get("cwd"))
    project = json.dumps(projects)
    now = int(time.time())
    plan = event.get("permission_mode") == "plan"
    # Serialize the match and transition so duplicate Stops cannot both continue.
    with transaction(vault_dir) as db:
        from visibility import get
        if get(db, "job") or get(db, "pause_all"):
            return {}
        config = policy.read(db)
        if config is None:
            if name != "UserPromptSubmit":
                return {}
            config = policy.enable(db)
        db.execute("""
            CREATE TABLE IF NOT EXISTS codex_turns (
                turn TEXT PRIMARY KEY, session TEXT NOT NULL, task TEXT NOT NULL,
                receipt TEXT NOT NULL, state TEXT NOT NULL, expires INTEGER NOT NULL,
                project TEXT
            )
        """)
        if not any(r["name"] == "project" for r in db.execute("PRAGMA table_info(codex_turns)")):
            # Legacy turns lack a trusted project. Never carry them into protected mode.
            db.execute("ALTER TABLE codex_turns ADD COLUMN project TEXT")
            db.execute("DELETE FROM codex_turns")
        if not session:
            if name == "UserPromptSubmit":
                policy.revoke_current(db)
            return {}
        if not turn or not policy.permits(config, session, projects):
            db.execute("UPDATE codex_turns SET state='closed' WHERE session=? AND state!='closed'", (session,))
            return {}
        mode = config["mode"]
        reminder = _PERSONAL_REMINDER if mode == "personal" else _REMINDER
        db.execute("DELETE FROM codex_turns WHERE expires<=?", (now,))
        row = db.execute("SELECT * FROM codex_turns WHERE turn=?", (turn,)).fetchone()
        if name == "UserPromptSubmit":
            prompt = event.get("prompt")
            skip = (plan or not eligible_prompt(prompt, mode)
                    or policy.blocked_message(vault_dir, config, prompt))
            # A Stop continuation can be delivered as a new user prompt. Only
            # transfer the key from a live reminder for this same session.
            prior = db.execute("""
                SELECT * FROM codex_turns WHERE session=? AND state='reminded' AND project=?
            """, (session, project)).fetchone()
            resumed = prior and not plan and prompt == reminder.format(prior["task"])
            if row:
                if row["state"] != "closed" and (row["project"] != project or (skip and not resumed)):
                    policy.revoke_turn(db, row)
                return {}
            db.execute("UPDATE codex_turns SET state='closed' WHERE session=? AND state!='closed'",
                       (session,))
            if skip and not resumed:
                return {}
            values = ((prior["task"], prior["receipt"], "reminded", prior["expires"]) if resumed
                      else (turn, turn, "active", now + 86400))
            db.execute("INSERT INTO codex_turns VALUES (?, ?, ?, ?, ?, ?, ?)", (turn, session, *values, project))
            return {}

        if not row or row["state"] == "closed":
            return {}
        reply = event.get("last_assistant_message")
        if isinstance(reply, str) and (_STOP_OPTOUT.search(reply)
                                       or policy.blocked_message(vault_dir, config, reply)):
            policy.revoke_turn(db, row)
            return {}
        skip = (plan or name == "Interrupt" or row["project"] != project
                or (reply is not None and not safe_reply(reply, mode)))
        if not skip and row["state"] == "reminded" and not event.get("stop_hook_active"):
            return {}
        db.execute("UPDATE codex_turns SET state='closed' WHERE turn=?", (turn,))
        if skip:
            return {}
        receipt = row["receipt"]
        job = db.execute("SELECT stage, source_id FROM recordings WHERE task=?", (receipt,)).fetchone()
        status = job["stage"] if job else None
        if status in ("pending", "saved"):
            try:
                origin = policy.recorded(db, job["source_id"])
                origin.check(config)
            except policy.Denied:
                return {}
            if origin.session != session or origin.turn != row["task"] or origin.projects != projects:
                return {}
        if (status is None and not event.get("stop_hook_active")
                and isinstance(reply, str) and _COMPLETED.search(_NO_RESULT.sub("", reply))):
            db.execute("UPDATE codex_turns SET state='reminded', expires=? WHERE turn=?",
                       (now + 900, turn))
            return {"decision": "block", "reason": reminder.format(turn)}

    if status in ("pending", "saved") and recover:
        recover(receipt)
    return {}
