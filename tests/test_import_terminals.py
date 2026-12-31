"""Adapter fixtures are all generated locally, with no dependency on installed agents."""

import json
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import import_terminals as terminals


STAMP = "2026-01-03T12:00:00Z"
MILLIS = 1767441600000
CWD = "/projects/Beacon"
TASK = "Review the parser and extend tests."


class TerminalFixtures(unittest.TestCase):
    def setUp(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.home = Path(root.name)
        self.warnings = []

    def write(self, relative, *rows):
        path = self.home / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
        return path

    def scan(self, agent):
        return list(terminals.events(agent, self.home, self.warnings.append))

    def test_pi_session_roles(self):
        base = ".pi/agent/sessions/work/"
        header = {"type": "session", "id": "s1", "cwd": CWD}
        msg = {"role": "user", "timestamp": MILLIS, "content": [{"type": "text", "text": TASK}]}
        self.write(base + "s1.jsonl", header,
                   {"type": "message", "message": dict(msg, role="assistant")},
                   {"type": "message", "message": dict(msg, role="toolResult")},
                   {"type": "message", "message": msg, "id": "turn1"},
                   {"type": "message", "message": msg, "id": "turn1"})
        self.write(base + "s2.jsonl", dict(header, id="s2", parentSession="s1"),
                   {"type": "message", "message": msg})
        event, = self.scan("pi")
        self.assertEqual((event.session, event.stamp, event.prompt, event.folder, event.identity),
                         ("s1", MILLIS, TASK, CWD, "turn1"))

    def test_qwen_ignores_forks_tool_results_and_injections(self):
        row = {"type": "user", "sessionId": "s2", "timestamp": STAMP, "cwd": CWD,
               "message": {"parts": [{"text": TASK}]}, "provenance": "real_user"}
        self.write(".qwen/projects/ex/chats/example.jsonl", dict(row, isSidechain=True),
                   dict(row, forkedFrom="parent"), dict(row, provenance="cron"),
                   dict(row, message={"parts": [{"text": "thought", "thought": True}]}),
                   dict(row, message={"parts": [{"functionResponse": {"text": "tool"}}]}),
                   dict(row, type="assistant"), row)
        self.write(".qwen/projects/ex/chats/archive/example.jsonl", row)
        event, = self.scan("qwen-code")
        self.assertEqual((event.session, event.prompt, event.folder), ("s2", TASK, CWD))

    def test_kimi_metadata_and_user_prompts_only(self):
        self.write(".kimi/kimi.json", {"work_dirs": [{"path": CWD}]})
        bucket = terminals.md5(CWD.encode(), usedforsecurity=False).hexdigest()
        self.write(".kimi/sessions/" + bucket + "/old/wire.jsonl",
                   {"timestamp": MILLIS / 1000, "message": {"type": "TurnBegin", "payload": {"user_input": TASK}}},
                   {"timestamp": STAMP, "message": {"type": "ToolCall", "payload": {"user_input": "tool"}}})
        self.write(".kimi-code/session_index.jsonl",
                   {"sessionId": "new", "workDir": CWD, "sessionDir": "/unrelated"})
        prompt = {"type": "turn.prompt", "promptId": "key", "trigger": "normal", "time": MILLIS,
                  "input": [{"type": "text", "text": TASK}], "origin": {"kind": "user"}}
        base = ".kimi-code/sessions/wd_x/new/agents/"
        self.write(base + "main/wire.jsonl", prompt, dict(prompt, type="context.append_message"),
                   dict(prompt, origin={"kind": "system_trigger"}), dict(prompt, trigger="notify"))
        self.write(base + "agent-0/wire.jsonl", dict(prompt, time=MILLIS + 1))
        self.assertEqual([(e.session, e.stamp, e.folder, e.prompt) for e in self.scan("kimi")],
                         [("old", MILLIS / 1000, CWD, TASK), ("new", MILLIS, CWD, TASK)])

    def test_windsurf_never_uses_file_time_or_tool_cwd(self):
        row = {"type": "user_input", "user_input": {"user_response": TASK}}
        self.write(".windsurf/transcripts/s.jsonl", row, dict(row, timestamp=STAMP),
                   {"type": "run_command", "command_execution": {"cwd": CWD}},
                   {"agent_action_name": "pre_user_prompt", "tool_info": {"user_prompt": TASK},
                    "timestamp": STAMP, "execution_id": "e1", "trajectory_id": "trajectory"})
        first, second = self.scan("windsurf")
        self.assertEqual((first.prompt, first.folder, first.session), (TASK, "", "s"))
        self.assertEqual((second.prompt, second.session, second.identity), (TASK, "trajectory", "e1"))
        self.assertEqual(self.warnings, ["missing_date"])

    def test_grok_prompt_fragments_and_replayed_events(self):
        def event(part, eid, replay=False, **extra):
            return {"method": "session/update", "params": {
                "sessionId": "session", "_meta": {"agentTimestampMs": MILLIS, "promptId": "p",
                                                 "eventId": eid, "isReplay": replay},
                "update": {"sessionUpdate": "user_message_chunk", "_meta": {"promptIndex": 1, **extra},
                           "content": {"type": "text", "text": part}}}}

        base = ".grok/sessions/group/session/"
        self.write(base + "summary.json", {"info": {"id": "session", "cwd": CWD}})
        self.write(base + "updates.jsonl", event("hidden", "hidden", syntheticPrompt=True),
                   event(TASK[:9], "one"), event("duplicate", "one"),
                   event("replay", "other", True), event(TASK[9:], "two"))
        item, = self.scan("grok-build")
        self.assertEqual((item.session, item.folder, item.identity, item.prompt), ("session", CWD, "p", TASK))

    def test_kiro_messages_and_prompt_logs(self):
        current = ".kiro/sessions/foo/sess_a/"
        self.write(current + "session.json", {"workspacePaths": [CWD]})
        self.write(current + "messages.jsonl",
                   {"timestamp": STAMP, "payload": {"type": "user", "content": TASK}},
                   {"timestamp": STAMP, "payload": {"type": "user", "source": "hook", "content": "action"}})
        self.write(".kiro/sessions/cli/old.json", {"session_id": "sess_b", "cwd": CWD})
        self.write(".kiro/sessions/cli/old.jsonl",
                   {"version": "v1", "kind": "Prompt", "data": {"meta": {"timestamp": MILLIS},
                    "content": [{"kind": "text", "data": {"data": TASK}}]}})
        self.assertEqual([(e.session, e.stamp, e.folder, e.prompt) for e in self.scan("kiro-cli")],
                         [("sess_a", STAMP, CWD, TASK), ("sess_b", MILLIS, CWD, TASK)])

    def test_kiro_db_skips_malformed_records_and_does_not_write(self):
        path = self.home / ".local/share/kiro-cli/data.sqlite3"
        path.parent.mkdir(parents=True)
        db = sqlite3.connect(path)
        db.execute("CREATE TABLE conversations_v2 (key, conversation_id, value)")
        db.execute("INSERT INTO conversations_v2 VALUES (?, ?, ?)", (CWD, "bad", "{"))
        history = [{"user": {"timestamp": STAMP, "content": {"Prompt": {"prompt": TASK}}}},
                   {"user": {"timestamp": STAMP, "content": {"ToolResult": {"prompt": "hidden"}}}}]
        db.execute("INSERT INTO conversations_v2 VALUES (?, ?, ?)", (CWD, "old", json.dumps({"history": history})))
        db.commit()
        db.close()
        original = path.read_bytes()
        event, = self.scan("kiro-cli")
        self.assertEqual((event.folder, event.stamp, event.prompt), (CWD, STAMP, TASK))
        self.assertEqual(self.warnings, ["unreadable"])
        self.assertEqual(path.read_bytes(), original)
        self.assertEqual(list(path.parent.iterdir()), [path])

    def test_bad_file_does_not_block_valid_sessions(self):
        root = ".pi/agent/sessions/"
        self.write(root + "a.jsonl").write_bytes(b"\xff")
        self.write(root + "b.jsonl", {"type": "session", "id": "valid", "cwd": "relative"},
                   {"type": "message", "message": {"role": "user", "timestamp": MILLIS, "content": TASK}})
        event, = self.scan("pi")
        self.assertEqual((event.folder, event.session), ("", "valid"))
        self.assertEqual(self.warnings, ["unreadable"])
