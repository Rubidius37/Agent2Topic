"""Opt-in local agent hooks. Persist only opaque keys, lifecycle and expiry."""

import json
import os
import re
import secrets
import time

import collection_policy as policy
from collection_content import eligible_prompt, safe_reply
from recording_queue import _database, transaction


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


def _guide(vault_dir, task):
    from agent_connections import cli_prefix
    cli = cli_prefix(vault_dir)
    return (f" In the same directory use {cli} as the prefix and --binding {task} on both commands. "
            'Run policy check --path "<existing topic>" --json first. Only if allowed, run '
            'append --path "<same topic>" --stdin --compact once with a brief original result. '
            "No chat, secrets or session IDs. Skip opt-outs and read-only tasks. Stop on skipped.")


def handle_event(vault_dir, event, recover=None, *, agent="codex", guide=False):
    """Return synchronous hook output. Neither prompts nor replies leave this call."""
    original = event.get("hook_event_name")
    if not isinstance(original, str):
        return {}
    name = {"BeforeAgent": "UserPromptSubmit", "AfterAgent": "Stop"}.get(original) if agent == "gemini" else original
    if original == "SessionEnd":
        name = "Interrupt"
    if not isinstance(name, str):
        return {}
    sid, tid = event.get("session_id"), event.get("turn_id")
    if (name not in ("UserPromptSubmit", "Stop", "Interrupt")
            or event.get("agent_id") or event.get("agent_type")):
        return {}
    session = policy.session_key(agent, sid) if isinstance(sid, str) and sid.strip() else None
    # Claude and Gemini provide a session boundary, but no stable turn ID.
    managed = agent in ("claude", "gemini")
    if managed:
        tid = secrets.token_hex(16) if name == "UserPromptSubmit" else None
    turn = (agent + "-" + policy.key(session + ":" + tid)
            if session and isinstance(tid, str) and tid.strip() else None)
    projects = policy.roots(event.get("cwd"))
    project = json.dumps(projects)
    now = int(time.time())
    plan = event.get("permission_mode") == "plan" or event.get("approval_mode") == "plan"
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
                policy.revoke_current(db, agent)
            return {}
        if managed and name != "UserPromptSubmit":
            active = policy._turn(db, [session])
            turn = active["turn"] if active else None
        if not turn or not policy.permits(config, session, projects):
            db.execute("UPDATE codex_turns SET state='closed' WHERE session=? AND state!='closed'", (session,))
            return {}
        mode = config["mode"]
        reminder = _PERSONAL_REMINDER if mode == "personal" else _REMINDER

        def reason(task):
            if guide or agent != "codex":
                return "If you have not recorded this work yet, follow the local policy." + _guide(vault_dir, task)
            return reminder.format(task)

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
            resumed = prior and not plan and prompt == reason(prior["task"])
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
            if agent != "codex" and not resumed:
                return {"hookSpecificOutput": {"hookEventName": original,
                        "additionalContext": "When material work is complete, record the result in A2T." +
                                             _guide(vault_dir, turn)}}
            return {}

        if not row or row["state"] == "closed":
            return {}
        reply = event.get("prompt_response" if agent == "gemini" else "last_assistant_message")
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
            return {"decision": "deny" if agent == "gemini" else "block", "reason": reason(turn)}

    if status in ("pending", "saved") and recover:
        recover(receipt)
    return {}
