import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import import_files


STAMP = "2026-02-15T12:00:00Z"
REQUEST = "Test the parser."
OTHER = "Do not import"


class FileImportTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.warnings = []

    def write(self, name, data):
        path = self.home / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if not isinstance(data, str):
            if path.suffix == ".jsonl":
                data = "\n".join(map(json.dumps, data))
            else:
                data = json.dumps(data)
        path.write_text(data, encoding="utf-8")
        return path

    def read(self, name):
        result = list(import_files.events(name, self.home, self.warnings.append))
        self.assertTrue(all(item.agent == name for item in result))
        return result

    def one(self, name, session, folder="/work/project"):
        event, = self.read(name)
        self.assertEqual((event.session, event.folder, event.stamp, event.prompt),
                         (session, folder, STAMP, REQUEST))
        self.assertNotIn(REQUEST, repr(event))
        self.assertFalse(self.warnings)
        return event

    def test_editor_task_and_feedback_only(self):
        for agent, extension in (("cline", "saoudrizwan.claude-dev"), ("roo-code", "rooveterinaryinc.roo-cline"),
                                 ("kilo-code", "kilocode.kilo-code")):
            with self.subTest(agent=agent):
                base = f"AppData/Roaming/Code/User/globalStorage/{extension}/"
                self.write(base + "tasks/_index.json", {"entries": [
                    {"id": "one", "cwdOnTaskInitialization": "/work/project"},
                    {"id": "child", "parentTaskId": "one"}]})
                self.write(base + "tasks/one/ui_messages.json", [
                    {"type": "say", "say": "text", "text": REQUEST, "ts": 1710000000000},
                    {"type": "say", "say": "text", "text": OTHER, "ts": 1710000000001},
                    {"type": "ask", "ask": "tool", "text": OTHER, "ts": 1710000000002},
                    {"type": "say", "say": "user_feedback", "text": "Try again.", "ts": 1710000000003},
                ])
                self.write(base + "tasks/child/ui_messages.json", [
                    {"type": "say", "say": "task", "text": OTHER, "ts": 1710000000001}])
                result = list(import_files.tasks(agent, self.home, self.warnings.append))
                self.assertEqual([r.prompt for r in result], [REQUEST, "Try again."])
                self.assertEqual({r.folder for r in result}, {"/work/project"})
                self.assertFalse(self.warnings)

    def test_cline_sdk(self):
        base = ".cline/data/sessions/group/run"
        self.write(base + ".messages.json", {"sessionId": "sdk", "messages": [
            {"role": "user", "ts": STAMP, "content": [{"type": "text", "text": REQUEST}]},
            {"role": "assistant", "ts": STAMP, "content": OTHER},
            {"role": "user", "ts": STAMP, "content": [{"type": "tool_result", "text": OTHER}]}]})
        self.write(base + ".json", {"workspace_root": "/work/project"})
        self.one("cline", "sdk")

    def test_copilot_cli(self):
        self.write(".copilot/session-state/one/events.jsonl", [
            {"type": "session.start", "data": {"sessionId": "cli", "context": {"gitRoot": "/work/project"}}},
            {"type": "user.message", "id": "main", "data": {"source": "user", "content": REQUEST}, "timestamp": STAMP},
            {"type": "user.message", "agentId": "other", "data": {"content": OTHER}, "timestamp": STAMP},
            {"type": "user.message", "data": {"content": OTHER, "isAutopilotContinuation": True}, "timestamp": STAMP},
        ])
        self.assertEqual(self.one("github-copilot", "cli").identity, "main")

    def test_editor_latest_request_excludes_replaced_deleted_and_other_extensions(self):
        base = ".config/Code/User/workspaceStorage/local/"
        self.write(base + "workspace.json", {"folder": "file:///work/project"})
        old = {"timestamp": STAMP, "message": {"text": OTHER}}
        doc = {"sessionId": "one", "responderUsername": "GitHub Copilot", "requests": [old]}
        current = {"timestamp": STAMP, "message": {"text": "edit"}}
        other = {**old, "agent": {"extensionId": {"value": "vendor.other"}}}
        self.write(base + "chatSessions/one.json", doc)
        self.write(base + "chatSessions/one.jsonl", [
            {"kind": 0, "v": doc}, {"kind": 2, "k": ["requests"], "i": 0, "v": [current, old, other]},
            {"kind": 1, "k": ["requests", 0, "message", "text"], "v": REQUEST},
            {"kind": 3, "k": ["requests", 1]}])
        self.one("github-copilot", "one")

    def test_amp(self):
        self.write(".local/share/amp/threads/uuid.json", {
            "env": {"initial": {"trees": [{"uri": "file:///work/project"}]}},
            "messages": [{"meta": {"sentAt": STAMP}, "role": "user", "content": REQUEST},
                         {"role": "user", "synthetic": True, "content": OTHER},
                         {"role": "assistant", "content": OTHER}]})
        self.one("amp", "uuid")

    def test_factory_droid(self):
        self.write(".factory/sessions/project/droid.jsonl", [
            {"type": "session_start", "cwd": "/work/project", "id": "one", "timestamp": STAMP},
            {"type": "message", "message": {"role": "user", "content": REQUEST}},
            {"type": "message", "message": {"role": "user", "content": [{"type": "tool_result", "text": OTHER}]}},
            {"type": "message", "message": {"role": "assistant", "content": OTHER}}])
        self.one("factory-droid", "one")

    def test_antigravity(self):
        self.write(".gemini/antigravity/brain/one/.system_generated/logs/transcript.jsonl", [
            {"type": "USER_INPUT", "created_at": STAMP, "source": "system", "content": OTHER},
            {"type": "USER_INPUT", "created_at": STAMP, "source": "user",
             "content": "<runtime_info>Command Working Directory: /work/project</runtime_info>"
                        f"<user_request>{REQUEST}</user_request><ADDITIONAL_METADATA>{OTHER}</ADDITIONAL_METADATA>"},
            {"type": "PLANNER_RESPONSE", "created_at": STAMP, "content": OTHER}])
        self.one("antigravity", "one")

    def test_aider(self):
        path = self.write("projects/example/.aider.chat.history.md",
                          "# aider chat started at 2026-01-02 12:34:56\n"
                          "\n#### Fix the bug.  \n#### Add tests.  \n\n"
                          "#### Markdown heading\n~~~\n#### Example  \n~~~\n"
                          "# aider chat started at 2026-01-03 12:00:00\n#### Follow up  \n")
        a, b = self.read("aider")
        self.assertEqual((a.prompt, b.prompt), ("Fix the bug.\nAdd tests.", "Follow up"))
        self.assertEqual(a.folder, str(path.parent))
        self.assertTrue(a.stamp.startswith("2026-01-02T12:34:56"))
        self.assertNotEqual(a.session, b.session)

    def test_home_history_never_labels_aider_events_with_the_user_name(self):
        self.write(".aider.chat.history.md",
                   "# aider chat started at unknown\n#### Ignored  \n"
                   "# aider chat started at 2026-02-01 11:30:00\n#### Test parser  \n")
        row, = self.read("aider")
        self.assertEqual((row.folder, row.prompt), ("", "Test parser"))
        self.assertEqual(self.warnings, ["missing_date"])

    def test_unreadable_and_undated_thread_do_not_block_other_files(self):
        base = ".local/share/amp/threads/"
        self.write(base + "broken.json", "{")
        self.write(base + "undated.json", {"messages": [{"role": "user", "content": OTHER}]})
        self.write(base + "ok.json", {"created": STAMP, "messages": [{"role": "user", "content": REQUEST}]})
        event, = self.read("amp")
        self.assertEqual(event.prompt, REQUEST)
        self.assertEqual(event.folder, "")
        self.assertCountEqual(self.warnings, ["missing_date", "unreadable"])


if __name__ == "__main__":
    unittest.main()
