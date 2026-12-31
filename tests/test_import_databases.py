"""Local database readers. Every file and path is fictional and test-owned."""

from contextlib import closing
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from agent_rewind import zstd
from import_databases import events


STAMP = "2026-06-18T13:00:00Z"
EPOCH = 1781787600000


class JournalDatabases(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name) / "copy"
        self.project = str(self.home / "demo")
        self.warnings = []

    def file(self, name):
        path = self.home / name
        path.parent.mkdir(parents=True, exist_ok=True)
        return path

    def save(self, name, obj):
        self.file(name).write_text(json.dumps(obj), encoding="utf-8")

    def db(self, name, schema, values):
        path = self.file(name)
        with closing(sqlite3.connect(path)) as db, db:
            db.executescript(schema)
            for table, rows in values.items():
                marks = ",".join(["?"] * len(rows[0]))
                db.executemany(f"INSERT INTO {table} VALUES ({marks})", rows)
        return path

    def scan(self, agent):
        before = {p: p.read_bytes() for p in self.home.rglob("*") if p.is_file()}
        result = list(events(agent, self.home, self.warnings.append))
        self.assertEqual(before, {p: p.read_bytes() for p in self.home.rglob("*") if p.is_file()})
        self.assertTrue(all(e.agent == agent for e in result))
        return [(e.session, e.folder, e.stamp, e.prompt) for e in result]

    def test_cursor_uses_workspace_and_header_clock_and_deduplicates_jsonl(self):
        base = "AppData/Roaming/Cursor/User/"
        workspace = base + "workspaceStorage/ws/"
        self.save(workspace + "workspace.json", {"folder": Path(self.project).as_uri()})
        header = {"allComposers": [{"composerId": "session"}]}
        self.db(workspace + "state.vscdb", "CREATE TABLE ItemTable(key TEXT,value TEXT);",
                {"ItemTable": [("composer.composerHeaders", json.dumps(header))]})
        self.db(base + "globalStorage/state.vscdb", "CREATE TABLE cursorDiskKV(key TEXT,value BLOB);",
                {"cursorDiskKV": [
                    ("composerConvHeaders:session:0", json.dumps([{"bubbleId": "b", "createdAt": STAMP}])),
                    ("bubbleId:session:b", json.dumps({"type": 1, "text": "Fix the lint issue"}).encode()),
                    ("bubbleId:session:a", json.dumps({"type": 2, "text": "No reply", "createdAt": STAMP})),
                    ("bubbleId:session:t", json.dumps({"type": 1, "text": "No tool", "createdAt": STAMP,
                                                       "toolFormerData": {"name": "tool"}})),
                ]})
        records = [{"role": "user", "timestamp": STAMP, "message": {
            "content": [{"type": "text", "text": "Context <user_query>Fix the lint issue</user_query>"}]}},
            {"role": "assistant", "timestamp": STAMP, "message": {"content": "Reply"}},
            {"role": "user", "content": "No timestamp"}]
        self.file(".cursor/projects/mobile/agent-transcripts/session.jsonl").write_text(
            "\n".join(map(json.dumps, records)), encoding="utf-8")
        self.assertEqual(self.scan("cursor"), [("session", Path(self.project).as_posix(), STAMP, "Fix the lint issue")])
        self.assertEqual(self.warnings, ["missing_date"])

    def test_cursor_transcript_with_nested_role(self):
        self.save(".cursor/projects/demo/agent-transcripts/s/s.jsonl",
                  {"message": {"role": "user", "content": "Add parser tests"}, "created_at": STAMP})
        self.assertEqual(self.scan("cursor"), [("s", "", STAMP, "Add parser tests")])

    def test_cursor_skips_conflicting_roles_and_incomplete_or_hidden_context(self):
        source = self.file(".cursor/projects/demo/agent-transcripts/s.jsonl")
        records = [
            {"role": "user", "message": {"role": "assistant", "content": "Assistant message"}},
            {"role": "user", "content": [{"type": "text", "text": "Hidden", "hidden": True}]},
            {"role": "user", "content": "Context <user_query>Incomplete"},
            {"role": "user", "content": [{"type": "tool_result", "text": "No tool"}]},
        ]
        source.write_text("\n".join(json.dumps(dict(row, timestamp=STAMP)) for row in records), encoding="utf-8")
        self.assertEqual(self.scan("cursor"), [])

    def test_new_and_old_opencode_and_kilo(self):
        for product, agent in [("opencode", "opencode"), ("kilo", "kilo-code")]:
            with self.subTest(agent=agent):
                self.db(".local/share/" + product + "/" + product + ".db", """
                    CREATE TABLE session_v2(id, directory, parent_id);
                    CREATE TABLE session_message(id, session_id, type, data, time_created);
                    CREATE TABLE session(id, directory);
                    CREATE TABLE message(id, session_id, data);
                    CREATE TABLE part(id, message_id, data);
                """, {
                    "session_v2": [("s2", self.project, None), ("nested", self.project, "s2")],
                    "session_message": [
                        ("m1", "s2", "user", json.dumps({"text": "Add tests"}), EPOCH),
                        ("m2", "s2", "synthetic", json.dumps({"text": "No automatic prompt"}), EPOCH),
                        ("m3", "nested", "user", json.dumps({"text": "Nested"}), EPOCH)],
                    "session": [("s", self.project)],
                    "message": [("m", "s", json.dumps({"time": {"created": EPOCH}, "role": "user"}))],
                    "part": [("a", "m", json.dumps({"type": "text", "text": "Repair parser"})),
                             ("b", "m", json.dumps({"type": "text", "text": "Hidden", "synthetic": True})),
                             ("c", "m", json.dumps({"type": "tool", "text": "Result"}))],
                })
                self.assertCountEqual(self.scan(agent), [("s", self.project, EPOCH, "Repair parser"),
                                                         ("s2", self.project, EPOCH, "Add tests")])
                self.assertFalse(self.warnings)

    def test_json_storage_with_corrupt_adjacent_database_and_hostile_message_id(self):
        base = ".local/share/opencode/"
        self.file(base + "opencode-stale.db").write_bytes(b"Unreadable" * 100)
        self.save(base + "storage/session/p/s.json", {"id": "s", "directory": self.project})
        self.save(base + "storage/message/s/m.json", {"role": "user", "time": {"created": EPOCH}})
        self.save(base + "storage/part/m/a.json", {"type": "text", "text": "Debug crash"})
        self.save(base + "storage/message/s/wrong.json", {"role": "user", "id": "../m",
                                                          "time": {"created": EPOCH + 5000}})
        self.assertEqual(self.scan("opencode"), [("s", self.project, EPOCH, "Debug crash")])
        self.assertEqual(self.warnings, ["unreadable"])

    def test_crush_rejects_external_manifest_and_hidden_content(self):
        outside = str(self.home.parent / "original")
        self.save(".local/share/crush/projects.json",
                  {"projects": [{"path": outside}, {"path": self.project, "data_dir": "../private"},
                                {"path": self.project}]})
        for folder in ("demo", outside):
            self.db(folder + "/.crush/crush.db", """
                CREATE TABLE sessions(id, parent_session_id);
                CREATE TABLE messages(id, session_id, role, parts, created_at);
            """, {"sessions": [("s", None), ("tool", "s")], "messages": [
                ("m", "s", "user", json.dumps([{"type": "text", "data": {"text": "Run lint"}},
                                               {"type": "text", "data": {"text": "Private", "hidden": True}}]), EPOCH),
                ("t", "tool", "user", json.dumps([{"type": "text", "data": {"text": "Tool"}}]), EPOCH),
            ]})
        self.assertEqual(self.scan("crush"), [("s", self.project, EPOCH, "Run lint")])
        self.assertEqual(self.warnings, ["unsupported", "unsupported"])

    def test_goose_accepts_only_visible_user_messages(self):
        self.db("AppData/Roaming/Block/goose/data/sessions/sessions.db", """
            CREATE TABLE sessions(id, working_dir);
            CREATE TABLE messages(id, session_id, role, content_json, created_timestamp, user_visible);
        """, {"sessions": [("s", self.project)], "messages": [
            (1, "s", "user", json.dumps([{"type": "text", "text": "Run tests"}]), "2026-06-18 13:00:00", 1),
            (2, "s", "user", json.dumps([{"type": "toolResponse", "text": "Hidden"}]), EPOCH, 1),
            (3, "s", "assistant", json.dumps([{"type": "text", "text": "Reply"}]), EPOCH, 1),
            (4, "s", "user", json.dumps([{"type": "text", "text": "Ignore"}]), EPOCH, 0),
        ]})
        self.assertEqual(self.scan("goose"), [("s", self.project, "2026-06-18 13:00:00+00:00", "Run tests")])

    def test_zed_reports_lack_of_optional_zstd(self):
        self.db(".local/share/zed/threads/threads.db", "CREATE TABLE threads(id, data_type, data);",
                {"threads": [("a", "zstd", b"zstd stream")]})
        with patch("import_databases.zstd", None):
            self.assertEqual(self.scan("zed"), [])
        self.assertEqual(self.warnings, ["unsupported"])

    def test_zed_ignores_imports_and_never_reassigns_cross_day_followups(self):
        messages = [{"User": {"id": "u1", "content": [{"Text": "Patch code"}]}},
                    {"Agent": {"content": [{"Text": "Reply"}]}},
                    {"User": {"id": "u2", "content": [{"Text": "Confirm status"}]}}]
        raw = json.dumps({"messages": messages})
        rows = [("a", None, self.project, STAMP, "2026-06-21T10:00:00Z", "json", raw),
                ("child", "a", self.project, STAMP, STAMP, "json", raw),
                ("b", None, self.project, STAMP, STAMP, "json", json.dumps({"imported": True, "messages": messages}))]
        expected = [("a", self.project, STAMP, "Patch code")]
        if zstd:
            encoded = (zstd.compress(raw.encode()) if hasattr(zstd, "compress")
                       else zstd.ZstdCompressor().compress(raw.encode()))
            rows.append(("c", None, self.project, STAMP, STAMP, "zstd", encoded))
            expected += [("c", self.project, STAMP, line) for line in ("Patch code", "Confirm status")]
        self.db("Library/Application Support/Zed/threads/threads.db", """
            CREATE TABLE threads(id, parent_id, folder_paths, created_at, updated_at, data_type, data);
        """, {"threads": rows})
        self.assertEqual(self.scan("zed"), expected)
        self.assertEqual(self.warnings, ["missing_date"])
