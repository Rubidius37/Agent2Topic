"""One synthetic local profile, one activity per supported agent, one shared journal."""

from contextlib import closing
from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import career_cases
import import_history
import recording_queue
import workspace_storage


class CombinedImportTests(unittest.TestCase):
    def test_all_formats_share_a_date_topic_and_recap_without_reimporting(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        home, vault = root / "profile", root / "journal"
        project = home / "projects/Alpha"
        cwd = str(project)
        instant = datetime(2024, 6, 17, 12).astimezone()
        stamp, millis = instant.isoformat(), int(instant.timestamp() * 1000)
        prompt = "Fix the parser"
        # The same session ID is intentionally reused by unrelated products.
        session = "synthetic-session"

        def write(name, *items):
            file = home / name
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text("\n".join(x if isinstance(x, str) else json.dumps(x) for x in items),
                            encoding="utf-8")

        def database(name, schema, **tables):
            path = home / name
            path.parent.mkdir(parents=True, exist_ok=True)
            with closing(sqlite3.connect(path)) as db, db:
                db.executescript(schema)
                for table, values in tables.items():
                    placeholders = ",".join("?" for _ in values)
                    db.execute(f"INSERT INTO {table} VALUES ({placeholders})", values)

        write(".codex/sessions/2024/06/17/rollout-one.jsonl",
              dict(type="session_meta", payload=dict(id=session, source="cli", timestamp=stamp, cwd=cwd)),
              dict(type="event_msg", timestamp=stamp, payload=dict(type="user_message", message=prompt)))
        write(f".claude/projects/alpha/{session}.jsonl",
              dict(type="user", sessionId=session, timestamp=stamp, cwd=cwd, isSidechain=False,
                   userType="external", message=dict(role="user", content=prompt)))
        write(".gemini/tmp/alpha/.project_root", cwd)
        write(f".gemini/tmp/alpha/chats/session-{session}.jsonl",
              dict(sessionId=session, startTime=stamp, kind="main", projectHash=sha256(cwd.encode()).hexdigest()),
              dict(type="user", timestamp=stamp, content=prompt))

        write(".cursor/projects/alpha/agent-transcripts/thread.jsonl",
              dict(message=dict(role="user", content=prompt), timestamp=stamp, cwd=cwd))
        store = ".local/share/opencode/storage/"
        write(store + "session/alpha/s.json", dict(directory=cwd))
        write(store + "message/s/m.json", dict(role="user", time=dict(created=millis)))
        write(store + "part/m/p.json", dict(type="text", text=prompt))
        write(".local/share/crush/projects.json", {"projects": [{"path": cwd}]})
        database("projects/Alpha/.crush/crush.db", """
            CREATE TABLE sessions(id, parent_session_id);
            CREATE TABLE messages(id, session_id, role, parts, created_at);
        """, sessions=(session, None),
                 messages=("m", session, "user", json.dumps([dict(type="text", data=dict(text=prompt))]), millis))
        database(".local/share/goose/sessions/sessions.db", """
            CREATE TABLE sessions(id, working_dir);
            CREATE TABLE messages(id, session_id, role, content_json, created_timestamp);
        """, sessions=(session, cwd),
                 messages=(1, session, "user", json.dumps([dict(type="text", text=prompt)]), stamp))
        thread = {"messages": [{"User": {"content": [{"Text": prompt}]}}]}
        database(".local/share/zed/threads/threads.db", """
            CREATE TABLE threads(id, folder_paths, created_at, updated_at, data_type, data);
        """, threads=(session, cwd, stamp, stamp, "json", json.dumps(thread)))

        for ext in ("kilocode.kilo-code", "saoudrizwan.claude-dev", "rooveterinaryinc.roo-cline"):
            base = f".config/Code/User/globalStorage/{ext}/tasks/"
            write(base + "_index.json", {"entries": [dict(id=session, workspace=cwd)]})
            write(base + session + "/ui_messages.json", [dict(type="say", say="task", text=prompt, ts=millis)])
        write(".gemini/antigravity/brain/one/.system_generated/logs/transcript.jsonl",
              dict(type="USER_INPUT", source="user", created_at=stamp,
                   content=f"<runtime_info>Command Working Directory: {cwd}</runtime_info>"
                           f"<user_request>{prompt}</user_request>"))
        write(".copilot/session-state/one/events.jsonl",
              dict(type="session.start", data=dict(sessionId=session, context=dict(gitRoot=cwd))),
              dict(type="user.message", data=dict(source="user", content=prompt), timestamp=stamp))
        write(".local/share/amp/threads/one.json",
              dict(env=dict(initial=dict(trees=[dict(uri=project.as_uri())])),
                   messages=[dict(role="user", meta=dict(sentAt=stamp), content=prompt)]))
        write(".factory/sessions/alpha/thread.jsonl",
              dict(type="session_start", id=session, cwd=cwd, timestamp=stamp),
              dict(type="message", message=dict(role="user", content=prompt)))
        write("projects/Alpha/.aider.chat.history.md", f"# aider chat started at 2024-06-17 12:00:00\n#### {prompt}  \n")

        write(".pi/agent/sessions/alpha/one.jsonl", dict(type="session", id=session, cwd=cwd),
              dict(type="message", message=dict(role="user", timestamp=millis, content=prompt)))
        write(".qwen/projects/alpha/chats/thread.jsonl",
              dict(type="user", sessionId=session, cwd=cwd, timestamp=stamp, provenance="real_user",
                   message=dict(parts=[dict(text=prompt)])))
        write(".kimi-code/session_index.jsonl", dict(sessionId=session, workDir=cwd))
        write(f".kimi-code/sessions/wd_a/{session}/agents/main/wire.jsonl",
              dict(type="turn.prompt", trigger="normal", origin=dict(kind="user"), time=millis,
                   input=[dict(type="text", text=prompt)]))
        write(".windsurf/transcripts/s.jsonl", dict(type="user_input", timestamp=stamp, cwd=cwd,
                                                   user_input=dict(user_response=prompt)))
        write(".grok/sessions/group/one/summary.json", dict(info=dict(id=session, cwd=cwd)))
        write(".grok/sessions/group/one/updates.jsonl",
              dict(method="session/update", params=dict(sessionId=session, _meta=dict(agentTimestampMs=millis),
                   update=dict(sessionUpdate="user_message_chunk", _meta=dict(promptIndex=1),
                               content=dict(type="text", text=prompt)))))
        write(".kiro/sessions/ws/sess_a/session.json", dict(workspacePaths=[cwd]))
        write(".kiro/sessions/ws/sess_a/messages.jsonl", dict(timestamp=stamp, payload=dict(type="user", content=prompt)))

        expected = dict.fromkeys(import_history.AGENTS, 1)
        self.assertEqual(len(expected), 22)
        with patch.object(Path, "home", return_value=home), patch.dict("os.environ", CODEX_HOME="", CLAUDE_CONFIG_DIR=""):
            sizes = workspace_storage.sources()
        self.assertEqual(set(sizes), set(expected))
        self.assertTrue(all(row["bytes"] > 0 for row in sizes.values()))
        plan = import_history.Plan(vault, "work")
        preview = plan.scan(home=home)
        self.assertEqual(preview["agents"], expected, preview)
        self.assertFalse(preview["warnings"])
        self.assertEqual(preview["days"], 1)
        self.assertEqual(preview["topics"], [dict(path="Projects/Alpha/Debugging", count=22)])
        self.assertFalse((vault / "Daily_Logs").exists())
        self.assertNotIn(prompt, json.dumps(preview))

        result = plan.apply(preview["token"])
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["count"], 22)
        with recording_queue._database(vault) as db:
            ids = {r[0] for r in db.execute("SELECT source_id FROM history_imports")}
        self.assertEqual(len(ids), 22)
        daily = vault / "Daily_Logs/2024-06/2024-06-17.md"
        journal = daily.read_text(encoding="utf-8")
        topics = "\n".join(path.read_text(encoding="utf-8") for path in (vault / "Subject").rglob("*.md"))
        for content in (journal, topics):
            self.assertTrue(all(sid in content for sid in ids))
            self.assertNotIn(prompt, content)
            self.assertNotIn(session, content)
            self.assertNotIn(cwd, content)
        index, = vault.rglob("organizer_metadata.json")
        for period in ("2024-06", "2024-Q2", "2024"):
            recap = career_cases.show(vault, index, period, viewer=True, all_rows=True)
            self.assertEqual(recap["agent_counts"], expected)
            self.assertEqual(recap["record_count"], 22)
            self.assertEqual({row["source_id"] for row in recap["entries"]}, ids)
        retry = import_history.Plan(vault, "work").scan(home=home)
        self.assertEqual(retry["count"], 0)
        self.assertEqual(retry["skipped"].get("duplicate"), 22)
        # Gemini always verifies its owner marker before reusing a session.
        inputs = [p for p in home.rglob("*") if p.is_file() and p.name != ".project_root"]
        self.assertEqual(retry["unchanged_files"], len(inputs))
        self.assertEqual(retry["unchanged_bytes"], sum(p.stat().st_size for p in inputs))
        self.assertIsNone(retry["token"])
        self.assertEqual(daily.read_text(encoding="utf-8"), journal)
