"""Verify durable append and replay against a disposable Markdown workspace."""

from contextlib import redirect_stderr, redirect_stdout
from datetime import date
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from test_agent_cli import RULES, agent_cli, inprocess_classifier
import collection_policy


class RecordingQueueTests(unittest.TestCase):
    topic = "Projects/Alpha/Testing"
    body = "Set the retry timeout to 300 ms."

    def setUp(self):
        env = patch.dict(os.environ, {k: "" for k in os.environ if k.startswith(
            ("CODEX_", "PAGENT_", "AGENT2TOPIC_", "CLAUDE_CODE_", "OPENCODE_")
        )})
        env.start()
        self.addCleanup(env.stop)
        vault = tempfile.TemporaryDirectory()
        self.addCleanup(vault.cleanup)
        self.root = Path(vault.name)
        self.logs = self.root / "Daily_Logs"
        self.logs.mkdir()
        (self.root / "scripts").mkdir()
        (self.root / "Classification_Rules.md").write_text(RULES, encoding="utf-8")
        runner = patch.object(agent_cli, "run_production_classifier", side_effect=inprocess_classifier)
        self.classifier = runner.start()
        self.addCleanup(runner.stop)

    def cli(self, *args, expected="ok"):
        output = io.StringIO()
        with redirect_stdout(output):
            code = agent_cli.main(["--vault-dir", str(self.root), *args, "--json"])
        raw = output.getvalue()
        result = json.loads(raw)
        self.assertEqual(result["status"], expected, raw[:300])
        if expected == "busy":
            self.assertEqual(code, agent_cli.LOCK_BUSY_EXIT_CODE)
        else:
            self.assertEqual(code == 0, expected == "ok", raw[:300])
        return result

    def append(self, key="task-1", *args, body=None, expected="ok"):
        return self.cli("append", "--task-id", key, "--path", self.topic,
                        "--content", self.body if body is None else body, *args, expected=expected)

    def assert_pending(self, count):
        self.assertEqual(self.cli("status")["pending_recordings"], count)

    def only_log(self):
        log, = self.logs.rglob("*.md")
        return log

    def test_retry_returns_original_source_and_conflicting_payload_is_rejected(self):
        first = self.append()
        log = self.root / first["log_path"]
        original = log.read_bytes()
        self.assertEqual(self.append()["source_id"], first["source_id"])
        self.append(body="A different decision.", expected="error")
        self.assertEqual(log.read_bytes(), original)
        self.assert_pending(0)
        self.assertNotEqual(self.append("task-2")["source_id"], first["source_id"])

    def test_no_update_with_task_id_fails_without_saving_or_queuing(self):
        self.append("task-1", "--no-update", expected="error")
        self.assertFalse(list(self.logs.rglob("*.md")))
        self.assert_pending(0)

    def test_duplicate_rebuilds_a_missing_index_without_writing_the_body_twice(self):
        first = self.append()
        (self.root / "scripts" / "organizer_metadata.json").unlink()
        self.assertEqual(self.append()["source_id"], first["source_id"])
        self.assertEqual(self.only_log().read_text(encoding="utf-8").count(self.body), 1)
        self.assertEqual(self.cli("context", "--topic", self.topic)["total_entries"], 1)

    def test_completed_job_does_not_retain_queued_body_or_expose_it_in_lock(self):
        self.append()
        runtime = self.root / "scripts" / ".runtime"
        for path in runtime.rglob("*"):
            if path.is_file():
                self.assertNotIn(self.body.encode(), path.read_bytes())
        self.assertEqual((runtime / "recordings" / ".gitignore").read_text().strip(), "*")

    def test_busy_retries_queue_once_and_recover_on_the_original_day(self):
        with patch.object(agent_cli, "date") as clock:
            clock.today.return_value = date(2025, 1, 31)
            with agent_cli.VaultProcessLock(str(self.root), "another-writer"):
                busy = self.append(expected="busy")
                self.assertTrue(busy["queued"])
                self.assertEqual(self.append(expected="busy")["source_id"], busy["source_id"])
            self.assert_pending(1)
            preview = self.cli("recover", "--dry-run")
            self.assertEqual(preview["pending"], 1)
            self.assertEqual(preview["jobs"][0]["source_id"], busy["source_id"])
            self.assertNotIn(self.body, json.dumps(preview))
            self.assertFalse(list(self.logs.rglob("*.md")))
            self.classifier.assert_not_called()
            clock.today.return_value = date(2025, 2, 1)
            self.assertEqual(self.cli("recover", "--task-id", "task-1")["pending"], 0)
        self.assertEqual(self.only_log().name, "2025-01-31.md")
        self.assertEqual(self.only_log().read_text(encoding="utf-8").count(self.body), 1)
        self.assert_pending(0)

    def test_default_recovery_processes_only_one_pending_item(self):
        with agent_cli.VaultProcessLock(str(self.root), "another-writer"):
            self.append("task-1", expected="busy")
            self.append("task-2", body="Another task.", expected="busy")
        self.assert_pending(2)
        self.assertEqual(self.cli("recover")["pending"], 1)
        self.assertEqual(self.cli("recover", "--limit", "1")["pending"], 0)
        self.assertEqual(self.cli("context", "--topic", self.topic)["total_entries"], 2)

    def test_crash_immediately_after_markdown_replace_does_not_duplicate_entry(self):
        write = agent_cli.atomic_write_text

        def write_then_stop(path, *args, **kwargs):
            write(path, *args, **kwargs)
            if Path(path).suffix == ".md":
                raise SystemExit("interrupted immediately after saving the log")

        with patch.object(agent_cli, "atomic_write_text", side_effect=write_then_stop):
            with self.assertRaisesRegex(SystemExit, "interrupted"):
                self.append()
        self.classifier.assert_not_called()
        self.assert_pending(1)
        log = self.only_log()
        original = log.read_bytes()
        self.assertEqual(self.cli("recover")["pending"], 0)
        self.assertEqual(log.read_bytes(), original)
        source, = self.cli("context", "--topic", self.topic)["entries"]
        self.assertEqual(self.append()["source_id"], source["source_id"])

    def test_failed_write_reports_recoverable_job_and_keeps_source_id(self):
        with patch.object(agent_cli, "atomic_write_text", side_effect=OSError("Disk full")):
            failed = self.append(expected="error")
        self.assertTrue(failed["queued"])
        self.assertEqual(failed["stage"], "pending")
        self.assertFalse(list(self.logs.rglob("*.md")))
        self.assertEqual(self.cli("recover")["pending"], 0)
        self.assertEqual(self.append()["source_id"], failed["source_id"])
        self.assertEqual(self.only_log().read_text(encoding="utf-8").count(self.body), 1)

    def fail_after_save(self):
        with patch.object(agent_cli, "run_production_classifier",
                          return_value={"ok": False, "returncode": 1, "output": "Index unavailable"}):
            self.append(expected="error")
        self.assert_pending(1)
        return self.only_log()

    def test_saved_entry_needs_only_classification(self):
        log = self.fail_after_save()
        original = log.read_bytes()
        with patch.object(agent_cli, "append_log_entry") as writer:
            self.assertEqual(self.cli("recover")["pending"], 0)
            writer.assert_not_called()
        self.classifier.assert_called_once()
        self.assertEqual(log.read_bytes(), original)
        self.assertEqual(self.cli("context", "--topic", self.topic)["total_entries"], 1)

    def test_success_exit_with_stale_index_keeps_the_entry_pending(self):
        self.append("previous", body="Already indexed.")
        with patch.object(agent_cli, "run_production_classifier",
                          return_value={"ok": True, "returncode": 0, "output": ""}):
            self.append(expected="error")
        self.assert_pending(1)
        self.assertEqual(self.cli("recover")["pending"], 0)
        self.assertEqual(self.cli("context", "--topic", self.topic)["total_entries"], 2)
        self.assertEqual(self.only_log().read_text(encoding="utf-8").count(self.body), 1)

    def test_removed_marker_is_never_recreated_by_recovery(self):
        log = self.fail_after_save()
        text = log.read_text(encoding="utf-8")
        marker, = agent_cli.iter_active_source_id_matches(text)
        edited = text.replace(marker.group(0), "")
        log.write_text(edited, encoding="utf-8")
        self.assertEqual(self.cli("recover", expected="error")["pending"], 1)
        self.assertEqual(log.read_text(encoding="utf-8"), edited)
        self.assert_pending(1)

    def test_removed_completed_source_cannot_claim_success_or_silently_reappear(self):
        self.append()
        self.only_log().unlink()
        self.append(expected="error")
        self.assertFalse(list(self.logs.rglob("*.md")))

    def test_rules_changed_while_waiting_preserves_the_original_request(self):
        with agent_cli.VaultProcessLock(str(self.root), "another-writer"):
            self.append(expected="busy")
        rules = self.root / "Classification_Rules.md"
        rules.write_text(RULES.replace("Alpha", "Beta"), encoding="utf-8")
        self.assertEqual(self.cli("recover", expected="error")["pending"], 1)
        rules.write_text(RULES, encoding="utf-8")
        self.assertEqual(self.cli("recover")["pending"], 0)
        self.assertEqual(self.only_log().read_text(encoding="utf-8").count(self.body), 1)

    def test_invalid_fresh_request_can_be_corrected(self):
        output = io.StringIO()
        with redirect_stdout(output):
            code = agent_cli.main(["--vault-dir", "", "append", "--path", self.topic,
                                   "--content", "Invalid.", "--json"])
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(output.getvalue())["status"], "error")
        self.append("../not-a-task", expected="error")
        self.append(body="", expected="error")
        self.assert_pending(0)
        self.append()

    def test_saved_replacement_blocks_competing_writes_until_recovered(self):
        old = self.append("original", body="Initial decision.")["source_id"]
        with patch.object(agent_cli, "run_production_classifier", return_value={"ok": False}):
            self.append("r1", "--supersedes", old, expected="error")
        self.append("r2", "--supersedes", old, expected="error")
        self.cli("append", "--path", self.topic, "--supersedes", old, "--content", "Other.", expected="error")
        self.assert_pending(1)
        self.assertEqual(self.cli("recover")["pending"], 0)
        self.assertEqual(self.cli("context", "--topic", self.topic)["total_entries"], 2)

    def hook(self, event_name, turn="one", **kwargs):
        if event_name == "UserPromptSubmit" and turn == "one":
            collection_policy.configure(self.root, "allow", project=os.getcwd(), path="Projects")
        event = dict(hook_event_name=event_name, session_id="session-1", turn_id=turn,
                     cwd=os.getcwd(), prompt="수정해줘", last_assistant_message="수정했습니다.")
        output = io.StringIO()
        with redirect_stdout(output), redirect_stderr(io.StringIO()), patch(
            "sys.stdin", io.StringIO(json.dumps(dict(event, **kwargs), ensure_ascii=False))
        ):
            code = agent_cli.main(["--vault-dir", str(self.root), "codex-hook"])
        self.assertEqual(code, 0)
        return json.loads(output.getvalue())

    def implicit(self, expected="ok"):
        return self.cli("append", "--path", self.topic, "--content", self.body, expected=expected)

    @patch.dict(os.environ, CODEX_THREAD_ID="session-1")
    def test_implicit_task_uses_explicit_receipt_then_new_turn_gets_new_id(self):
        self.assertEqual(self.hook("UserPromptSubmit"), {})
        first = self.append()
        self.assertEqual(self.implicit()["source_id"], first["source_id"])
        self.assertEqual(self.hook("Stop"), {})
        self.hook("UserPromptSubmit", "two")
        second = self.implicit()
        self.assertNotEqual(first["task_id"], second["task_id"])
        self.assertEqual(self.hook("Stop", "two"), {})
        self.assertEqual(self.only_log().read_text(encoding="utf-8").count(self.body), 2)

    @patch.dict(os.environ, CODEX_THREAD_ID="session-1")
    def test_stop_recovers_only_this_turn_and_keeps_stdout_clean_on_contention(self):
        with agent_cli.VaultProcessLock(str(self.root), "another-writer"):
            self.hook("UserPromptSubmit")
            self.implicit(expected="busy")
            self.assertEqual(self.hook("Stop"), {})
            self.hook("UserPromptSubmit", "two")
            self.implicit(expected="busy")
        self.assert_pending(2)
        self.assertEqual(self.hook("Stop", "two"), {})
        self.assert_pending(1)
        self.assertEqual(self.only_log().read_text(encoding="utf-8").count(self.body), 1)

    @patch.dict(os.environ, CODEX_THREAD_ID="session-1")
    def test_stop_retries_classifier_only_and_never_prompts_twice(self):
        self.hook("UserPromptSubmit")
        response = self.hook("Stop")
        self.assertEqual(response["decision"], "block")
        self.hook("UserPromptSubmit", "two", prompt=response["reason"])
        with patch.object(agent_cli, "run_production_classifier", return_value={"ok": False}):
            failed = self.implicit(expected="error")
        self.assertIn(failed["task_id"], response["reason"])
        with patch.object(agent_cli, "append_log_entry") as writer:
            self.assertEqual(self.hook("Stop", "two", stop_hook_active=True), {})
            writer.assert_not_called()
        self.assert_pending(0)
        self.assertEqual(self.only_log().read_text(encoding="utf-8").count(self.body), 1)

    def test_interrupted_after_indexing_does_not_supersede_twice(self):
        old = self.append("original", body="Initial decision.")["source_id"]

        def classify_then_stop(*args, **kwargs):
            self.assertTrue(inprocess_classifier(*args, **kwargs)["ok"])
            raise SystemExit("interrupted after indexing")

        with patch.object(agent_cli, "run_production_classifier", side_effect=classify_then_stop):
            with self.assertRaisesRegex(SystemExit, "interrupted"):
                self.append("replacement", "--supersedes", old)
        replacement = self.cli("source", "--id", old)["superseded_by"]
        self.assertEqual(self.cli("recover")["pending"], 0)
        self.assertEqual(self.append("replacement", "--supersedes", old)["source_id"], replacement)
        self.assertEqual(self.cli("source", "--id", old)["superseded_by"], replacement)
        self.assertEqual(self.only_log().read_text(encoding="utf-8").count(self.body), 1)


if __name__ == "__main__":
    unittest.main()
