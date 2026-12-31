"""The local start action can only create a new, private manual record."""

from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import Mock, patch

from test_agent_cli import RULES, agent_cli, inprocess_classifier
import dashboard_start
import recording_queue
from review_ops import ReviewError
import visibility


class FirstRecordTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve() / "Fresh journal"
        self.rules = self.root / "Classification_Rules.md"
        self.index = self.root / "scripts" / "organizer_metadata.json"
        self.body = dict(project="Alpha", title="Build", content="Verified the new build.", visibility=0)

    def save(self, **overrides):
        return dashboard_start.first_record(self.root, self.index, self.body | overrides)

    def test_new_manual_journal_is_indexed_without_recap_opt_in(self):
        with patch.object(agent_cli, "run_production_classifier", inprocess_classifier):
            self.assertEqual(self.save(project="개발팀 Alpha", content="빌드 검증 완료.\r\n3개 항목 통과함."),
                             {"status": "ok"})
        (sid, entry), = agent_cli.load_metadata(self.index)["entries"].items()
        self.assertEqual(entry["primary_category"], ["Projects", "개발팀 Alpha"])
        self.assertEqual(entry["source_heading"], "Build")
        self.assertEqual(entry["kind"], "note")
        self.assertIsNone(entry["session"])
        self.assertIsNone(entry["agent"])
        self.assertFalse(visibility.current(self.root, details=True).recap(sid, entry))
        journal = self.root / entry["source_path"]
        first = journal.read_bytes()
        self.assertIn("3개 항목 통과함.", first.decode("utf-8"))
        with self.assertRaises(ReviewError):
            self.save()
        self.assertEqual(journal.read_bytes(), first)

    def test_short_personal_note_does_not_enable_personal_collection(self):
        with patch.object(agent_cli, "run_production_classifier", inprocess_classifier):
            self.assertEqual(self.save(project="취미", title="기록", content="여행 계획."), {"status": "ok"})
        self.assertFalse(visibility.current(self.root).config)

    def test_existing_empty_layout_and_failed_update_do_not_duplicate_a_note(self):
        agent_cli.ensure_workspace_initialized(self.root)
        (self.root / "Daily_Logs" / ".gitkeep").touch()
        self.rules.write_text(RULES, encoding="utf-8")
        with patch.object(agent_cli, "run_production_classifier", return_value={"ok": False}):
            self.assertEqual(self.save(), {"status": "saved"})
        self.assertEqual(self.rules.read_text(encoding="utf-8"), RULES)
        with self.assertRaises(ReviewError):
            self.save()
        journal, = (self.root / "Daily_Logs").rglob("*.md")
        self.assertEqual(journal.read_text(encoding="utf-8").count("###### Build"), 1)

    def test_invalid_fields_cannot_change_workspace(self):
        for patch_data in (
            {"project": "A/B"}, {"project": "NUL.txt"}, {"project": ".."}, {"project": "A>B"},
            {"project": "A|B"}, {"project": "Alpha\nBeta"}, {"project": "A" * 61},
            {"title": "x\ny"}, {"title": "x\u2028y"}, {"title": "A" * 121},
            {"content": ""}, {"content": False}, {"content": "a" * 4097},
            {"content": "Test\nCategory: Knowledge"}, {"content": "**Files**: secret.md"},
            {"content": "Test\n<!-- source-id: 0123456789abcd -->"},
            {"content": "Test\n###### Extra"}, {"content": "Test\n**Session**: second"},
            {"content": "Test\n![img](../file.png)"}, {"content": "test@example.org"},
            {"content": "Test\nPassword:\tXYZ"}, {"content": "Test \x60../../outside.md\x60"},
            {"content": "user: pasted chat"}, {"content": "[Open](file:///tmp/a)"},
            {"visibility": False}, {"visibility": 0.0}, {"include": True}, {"vault": "elsewhere"},
        ):
            with self.subTest(fields=patch_data):
                with self.assertRaises(ReviewError) as raised:
                    self.save(**patch_data)
                self.assertEqual(raised.exception.status, 400)
        self.assertFalse(self.root.exists())

    def test_protected_paused_and_interrupted_workspaces_are_unavailable(self):
        original = self.root
        for condition in ("work", "personal", "pause_all", "job", "receipt", "stale", "opt_in"):
            self.root = original / condition
            self.index = self.root / "scripts" / "organizer_metadata.json"
            with recording_queue.transaction(self.root) as db:
                if condition in ("work", "personal"):
                    agent_cli.policy.enable(db, condition)
                elif condition == "receipt":
                    db.execute("INSERT INTO recordings VALUES ('test', 'x', 'abcd', 'pending', '{}', 0, NULL)")
                elif condition == "stale":
                    visibility.put(db, "choices_version", 1)
                elif condition == "opt_in":
                    visibility.initialize(db)
                    db.execute("INSERT INTO privacy_rules VALUES ('topic', 'projects', 'include')")
                else:
                    visibility.put(db, condition, True)
            with self.subTest(condition=condition), self.assertRaises(ReviewError):
                self.save()
            self.assertFalse((self.root / "Classification_Rules.md").exists())
            self.assertFalse((self.root / "Daily_Logs").exists())

    def test_existing_metadata_or_records_keep_the_journal_read_only(self):
        self.index.parent.mkdir(parents=True)
        self.index.write_text('{"entries":{"private":{}}}', encoding="utf-8")
        with self.assertRaises(ReviewError):
            self.save()
        self.index.write_text("{}", encoding="utf-8")
        previous = self.root / "Daily_Logs" / "archive" / "prior.MD"
        previous.parent.mkdir(parents=True)
        previous.write_text("# Old record", encoding="utf-8")
        with self.assertRaises(ReviewError):
            self.save()
        self.assertFalse(self.rules.exists())

    def test_refuses_unsafe_existing_rules_and_alternate_index(self):
        self.root.mkdir()
        with self.assertRaises(ReviewError):
            dashboard_start.first_record(self.root, self.root / "index.json", self.body)
        self.rules.write_text(RULES + "| .. | Unsafe | | | | build |\n", encoding="utf-8")
        with self.assertRaises(ReviewError):
            self.save()
        self.assertFalse((self.root / "Daily_Logs").exists())

    def test_linked_or_reparsed_targets_are_rejected_before_save(self):
        agent_cli.ensure_workspace_initialized(self.root)
        stat_result = Path.lstat
        for relative in ("scripts", "scripts/.runtime/automation.lock", "Daily_Logs",
                         "Classification_Rules.md", "Subject", "scripts/organizer_metadata.json"):
            target = self.root / relative

            def linked(path):
                if path == target:
                    return Mock(st_mode=stat.S_IFDIR, st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT)
                return stat_result(path)

            with self.subTest(path=relative), patch.object(Path, "lstat", linked), self.assertRaises(ReviewError):
                self.save()
        self.assertFalse(list((self.root / "Daily_Logs").rglob("*.md")))
