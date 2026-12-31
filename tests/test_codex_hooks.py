import os
from pathlib import Path
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock, patch


SCRIPTS_DIR = str(Path(__file__).resolve().parents[1] / "scripts")
if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)

from codex_hooks import active_task_id, associate_task, handle_event
import collection_policy as policy
import recording_queue


class CodexHooksTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.vault = Path(temp.name)
        env = patch.dict(os.environ, CODEX_THREAD_ID="session-red", CODEX_SESSION_ID="")
        env.start()
        self.addCleanup(env.stop)
        policy.configure(self.vault, "allow", project=os.getcwd(), path="Projects")

    def event(self, kind, turn="turn-red", recover=None, **extra):
        event = dict(hook_event_name=kind, session_id="session-red", turn_id=turn, cwd=os.getcwd(),
                     prompt="Implement a fix", last_assistant_message="Fixed the bug.")
        return handle_event(self.vault, dict(event, **extra), recover=recover)

    def reserve(self):
        with recording_queue.transaction(self.vault) as db:
            origin, task = policy.current(db, "Projects/Alpha")
            recording_queue.reserve(self.vault, task, {}, "2025-01-01", db=db, origin=origin)

    def test_remind_once_without_storing_or_echoing_private_input(self):
        self.assertEqual(self.event("UserPromptSubmit", prompt="Fix prompt-private"), {})
        task = active_task_id(self.vault)
        self.assertRegex(task, "^codex-[a-f0-9]{32}$")
        reply = self.event("Stop", last_assistant_message="reply-private 수정했습니다.",
                           transcript_path="transcript-private")
        self.assertEqual(reply["decision"], "block")
        self.assertIn("--task-id " + task, reply["reason"])
        for secret in ("session-red", "turn-red", "prompt-private", "reply-private", "transcript-private"):
            self.assertNotIn(secret, reply["reason"])
            for file in self.vault.rglob("*"):
                if file.is_file():
                    self.assertNotIn(secret.encode(), file.read_bytes())
        self.assertEqual(self.event("Stop"), {})
        self.assertEqual(active_task_id(self.vault), task)
        self.assertEqual(self.event("Stop", stop_hook_active=True), {})
        self.assertIsNone(active_task_id(self.vault))
        self.assertEqual(self.event("UserPromptSubmit"), {})
        self.assertEqual(self.event("Stop"), {})

    def test_personal_reminder_is_scoped_and_filters_credentials(self):
        prompt = "Create a hobby project"
        self.event("UserPromptSubmit", prompt=prompt)
        self.assertIsNone(active_task_id(self.vault))
        with patch.object(self, "vault", self.vault / "personal"):
            policy.initialize_mode(self.vault, "personal")
            policy.configure(self.vault, "allow", project=os.getcwd(), path="Personal")
            self.event("UserPromptSubmit", prompt=prompt)
            reply = self.event("Stop", last_assistant_message="Created a hobby project.")
            self.assertIn("Personal mode", reply["reason"])
            self.assertNotIn("hobby", reply["reason"])
            self.event("UserPromptSubmit", turn="other", prompt="가족 여행을 계획해줘")
            self.assertEqual(self.event("Stop", turn="other", last_assistant_message="Created password=demo"), {})

    def test_only_matching_session_vault_and_current_turn_can_close(self):
        self.assertIsNone(active_task_id(self.vault))
        fresh = self.vault / "elsewhere"
        self.assertIsNone(active_task_id(fresh))
        self.assertFalse(fresh.exists())
        self.event("UserPromptSubmit")
        old = active_task_id(self.vault)
        self.assertIsNone(active_task_id(self.vault / "elsewhere"))
        with patch.dict(os.environ, CODEX_THREAD_ID="other"):
            self.assertIsNone(active_task_id(self.vault))
            with patch.dict(os.environ, CODEX_SESSION_ID="session-red"):
                self.assertEqual(active_task_id(self.vault), old)
        self.event("UserPromptSubmit", "turn-blue")
        current = active_task_id(self.vault)
        self.assertNotEqual(old, current)
        self.event("UserPromptSubmit")  # A late duplicate must not resurrect the old turn.
        self.assertEqual(self.event("Stop"), {})
        self.assertEqual(active_task_id(self.vault), current)
        self.assertEqual(self.event("Interrupt", "turn-blue"), {})
        self.assertIsNone(active_task_id(self.vault))
        self.assertEqual(self.event("Stop", "turn-blue"), {})

    def test_continuation_with_new_turn_keeps_original_receipt(self):
        self.event("UserPromptSubmit")
        original = active_task_id(self.vault)
        reason = self.event("Stop")["reason"]
        self.event("UserPromptSubmit", "next", prompt=reason)
        self.assertEqual(active_task_id(self.vault), original)
        self.reserve()
        recover = Mock()
        self.assertEqual(self.event("Stop", "next", recover, stop_hook_active=True), {})
        recover.assert_called_once_with(original)
        self.assertIsNone(active_task_id(self.vault))

    def test_opt_out_in_same_turn_disables_the_binding(self):
        self.event("UserPromptSubmit")
        self.reserve()
        self.event("UserPromptSubmit", prompt="기록하지 마")
        self.assertIsNone(active_task_id(self.vault))
        self.assertEqual(recording_queue.pending(self.vault)[0], 0)
        self.assertEqual(self.event("Stop"), {})

    def test_absent_expired_or_subagent_events_are_quiet(self):
        self.assertEqual(self.event("Stop"), {})
        self.event("UserPromptSubmit", turn="")
        self.event("UserPromptSubmit", agent_id="child")
        self.assertIsNone(active_task_id(self.vault))
        self.event("UserPromptSubmit")
        self.assertEqual(self.event("SubagentStop"), {})
        self.assertEqual(self.event("Stop", agent_type="worker"), {})
        self.assertIsNotNone(active_task_id(self.vault))
        with patch("codex_hooks.time.time", return_value=10**11):
            self.assertIsNone(active_task_id(self.vault))
            self.assertEqual(self.event("Stop"), {})

    def test_read_only_opt_out_plan_and_routine_are_quiet(self):
        for i, prompt in enumerate(("Read-only analysis", "Don't log this", "No recording",
                                    "수정하고 기록은 하지 마", "코드 리뷰만", "확인만 해줘", "Thanks!")):
            with self.subTest(prompt=prompt):
                self.event("UserPromptSubmit", str(i), prompt=prompt)
                self.assertIsNone(active_task_id(self.vault))
                self.assertEqual(self.event("Stop", str(i)), {})
        self.event("UserPromptSubmit", permission_mode="plan")
        self.assertIsNone(active_task_id(self.vault))
        self.assertEqual(self.event("Stop"), {})
        for i, message in enumerate((None, "", "Here is my plan.", "알겠습니다.", "No files changed.",
                                     "The feature has not been implemented.", "Will be fixed.")):
            with self.subTest(message=message):
                turn = f"no-result-{i}"
                self.event("UserPromptSubmit", turn)
                self.assertEqual(self.event("Stop", turn, last_assistant_message=message), {})
                self.assertIsNone(active_task_id(self.vault))

    def test_pending_and_saved_can_retry_once_outside_transaction(self):
        for stage in ("pending", "saved", "done"):
            with self.subTest(stage=stage):
                self.event("UserPromptSubmit", stage)
                task = active_task_id(self.vault)
                self.reserve()
                if stage != "pending":
                    recording_queue.mark_saved(self.vault, task, {})
                if stage == "done":
                    recording_queue.mark_done(self.vault, task)
                recover = Mock(side_effect=lambda key: recording_queue.mark_done(self.vault, key))
                self.assertEqual(self.event("Stop", stage, recover, last_assistant_message=None), {})
                self.assertEqual(self.event("Stop", stage, recover), {})
                if stage == "done":
                    recover.assert_not_called()
                else:
                    recover.assert_called_once_with(task)
                self.assertIsNone(active_task_id(self.vault))

    def test_explicit_receipt_lookup_only_for_correct_turn(self):
        self.event("UserPromptSubmit")
        old = active_task_id(self.vault)
        self.event("UserPromptSubmit", "next")
        new = active_task_id(self.vault)
        associate_task(self.vault, "other-task", expected_turn=old)
        self.assertEqual(active_task_id(self.vault), new)
        associate_task(self.vault, "custom-task", expected_turn=new)
        self.assertEqual(active_task_id(self.vault), "custom-task")
        self.reserve()
        recover = Mock()
        self.assertEqual(self.event("Stop", "next", recover), {})
        recover.assert_called_once_with("custom-task")

    def test_concurrent_stop_events_yield_only_one_reminder(self):
        self.event("UserPromptSubmit")
        with ThreadPoolExecutor(max_workers=4) as pool:
            replies = list(pool.map(self.event, ["Stop"] * 4))
        self.assertEqual(sum(r.get("decision") == "block" for r in replies), 1)

    def test_unrelated_receipt_is_never_recovered_by_stop(self):
        self.event("UserPromptSubmit")
        old = active_task_id(self.vault)
        self.reserve()
        self.event("UserPromptSubmit", "later")
        associate_task(self.vault, old)
        recover = Mock()
        self.assertEqual(self.event("Stop", "later", recover), {})
        recover.assert_not_called()

    def test_first_hook_without_allow_list_stays_quiet_and_has_no_turn_history(self):
        self.vault /= "new-vault"
        self.event("UserPromptSubmit")
        self.assertIsNone(active_task_id(self.vault))
        self.assertEqual(self.event("Stop"), {})
        with recording_queue._database(self.vault) as db:
            self.assertIsNotNone(policy.read(db))
            self.assertEqual(db.execute("SELECT count(*) FROM codex_turns").fetchone()[0], 0)

    def test_missing_project_and_mixed_turn_clear_previous_binding(self):
        for i, extra in enumerate((dict(cwd=None), dict(cwd="."), dict(turn_id=""),
                                   dict(session_id=None), dict(prompt="Fix the parser and my salary."))):
            self.event("UserPromptSubmit", f"work-{i}")
            self.assertIsNotNone(active_task_id(self.vault))
            self.event("UserPromptSubmit", f"other-{i}", **extra)
            self.assertIsNone(active_task_id(self.vault))
            self.assertEqual(self.event("Stop", f"work-{i}"), {})

    def test_blocked_session_does_not_accumulate_turn_history(self):
        self.event("UserPromptSubmit")
        policy.configure(self.vault, "block-session")
        self.assertEqual(self.event("Stop"), {})
        self.event("UserPromptSubmit", "later")
        self.assertEqual(self.event("Stop", "later"), {})
        with recording_queue._database(self.vault) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM codex_turns").fetchone()[0], 0)

    def test_block_topic_after_start_suppresses_reminder(self):
        self.event("UserPromptSubmit")
        policy.configure(self.vault, "block-topic", path="Projects")
        self.assertEqual(self.event("Stop"), {})
        self.assertIsNone(active_task_id(self.vault))

    def test_sensitive_reply_cannot_trigger_reminder_or_retry(self):
        reply = "Fixed the parser. Contact canary@example.invalid."
        self.event("UserPromptSubmit")
        self.assertEqual(self.event("Stop", last_assistant_message=reply), {})
        self.event("UserPromptSubmit", "later")
        self.reserve()
        recover = Mock()
        self.assertEqual(self.event("Stop", "later", recover, last_assistant_message=reply), {})
        recover.assert_not_called()
        self.assertIsNone(active_task_id(self.vault))
        # The reply was never part of the independently vetted queued summary.
        self.assertEqual(recording_queue.pending(self.vault)[0], 1)
        for file in self.vault.rglob("*"):
            if file.is_file():
                self.assertNotIn(b"canary", file.read_bytes())

    def test_stop_opt_out_cancels_queued_summary(self):
        for i, reply in enumerate(("Fixed the parser. Do not record.", "수정했습니다. 기록은 생략했습니다.")):
            turn = f"opt-out-{i}"
            self.event("UserPromptSubmit", turn)
            self.reserve()
            recover = Mock()
            self.assertEqual(self.event("Stop", turn, recover, last_assistant_message=reply), {})
            recover.assert_not_called()
            self.assertEqual(recording_queue.pending(self.vault)[0], 0)
