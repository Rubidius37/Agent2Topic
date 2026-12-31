"""Exercise collection policy at the CLI boundary with disposable projects."""

from contextlib import redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from test_agent_cli import RULES, agent_cli, inprocess_classifier


class CollectionPolicyTests(unittest.TestCase):
    session = "synthetic-thread-42"
    topic = "Projects/Alpha/Testing"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.vault = Path(tmp.name) / "vault"
        self.vault.mkdir()
        self.rules = self.vault / "Classification_Rules.md"
        self.rules.write_text(RULES + (
            "| Projects | Alpha | Restricted Area | | | payroll |\n"
            "| Projects | Alpha | Restricted Area Two | | | |\n"
            "| Projects | AlphaBeta | Testing | | | |\n"
        ), encoding="utf-8")
        self.project = Path(tmp.name) / "project"
        self.project.mkdir()
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.project)
        env = patch.dict(os.environ, {k: "" for k in os.environ if k.startswith(
            ("CODEX_", "PAGENT_", "AGENT2TOPIC_", "CLAUDE_CODE_", "OPENCODE_")
        )})
        env.start()
        self.addCleanup(env.stop)
        os.environ.update(CODEX_THREAD_ID=self.session, CODEX_SESSION_ID=self.session)
        classifier = patch.object(agent_cli, "run_production_classifier", side_effect=inprocess_classifier)
        self.classifier = classifier.start()
        self.addCleanup(classifier.stop)
        self.output = io.StringIO()
        self.allow()

    def call(self, *args, stdin="", expected="ok"):
        stdout = io.StringIO()
        argv = ["--vault-dir", str(self.vault), *args]
        if args[0] != "codex-hook":
            argv.append("--json")
        with redirect_stdout(stdout), redirect_stderr(self.output), patch("sys.stdin", io.StringIO(stdin)):
            code = agent_cli.main(argv)
        self.output.write(stdout.getvalue())
        expected_code = {"busy": agent_cli.LOCK_BUSY_EXIT_CODE, "error": 1}.get(expected, 0)
        self.assertEqual(code, expected_code, stdout.getvalue()[:300])
        result = json.loads(stdout.getvalue())
        if args[0] != "codex-hook":
            self.assertEqual(result["status"], expected)
        return result

    def allow(self):
        self.call("policy", "allow", "--project", os.getcwd(), "--path", "Projects/Alpha")

    def check(self, topic=None):
        return self.call("policy", "check", "--path", topic or self.topic)["allowed"]

    def event(self, turn, prompt=None):
        payload = dict(session_id=os.environ["CODEX_THREAD_ID"], turn_id=str(turn), cwd=os.getcwd())
        if prompt is not None:
            payload.update(hook_event_name="UserPromptSubmit", prompt=prompt)
        else:
            payload.update(hook_event_name="Stop", last_assistant_message="Fixed the parser.")
        self.assertEqual(self.call("codex-hook", stdin=json.dumps(payload)), {})

    def append(self, *args, topic=None, body="Fixed the parser.", expected="skipped"):
        return self.call("append", "--path", topic or self.topic, "--stdin", *args,
                         stdin=body, expected=expected)

    def snapshot(self):
        return {p.relative_to(self.vault): p.read_bytes() for p in self.vault.rglob("*") if p.is_file()}

    def assert_absent(self, *markers):
        files = self.snapshot()
        for marker in markers:
            self.assertNotIn(marker, self.output.getvalue())
            for name, content in files.items():
                self.assertNotIn(marker, str(name))
                self.assertNotIn(marker.encode(), content, str(name))

    def test_automatic_preflight_without_configuration_leaves_new_vault_untouched(self):
        fresh = self.vault.with_name("fresh-vault")
        with patch.object(self, "vault", fresh):
            self.assertFalse(self.check())
            self.assertFalse(fresh.exists())

    def test_unbound_agent_and_preflight_are_read_only_then_work_can_be_recorded(self):
        before = self.snapshot()
        self.assertFalse(self.check())
        self.assertEqual(before, self.snapshot())
        self.append("--task-id", "other-task", "--session", "other-session")
        self.assertFalse((self.vault / "Daily_Logs").exists())
        self.event(1, "Fix the parser")
        before = self.snapshot()
        self.assertTrue(self.check())
        self.assertFalse(self.check("Projects/AlphaBeta/Testing"))
        self.assertEqual(before, self.snapshot())
        self.event(2, "Fix the parser")
        saved = self.append(expected="ok")
        self.event(2)
        self.assertIn("Fixed the parser.", (self.vault / saved["log_path"]).read_text(encoding="utf-8"))
        self.classifier.assert_called_once()
        self.assert_absent(self.session, "Fix the parser")

    def test_opt_out_cannot_fall_back_to_manual_or_an_explicit_task(self):
        self.event(1, "Fix the parser but do not record this. prompt-canary")
        self.assertFalse(self.check())
        self.append()
        self.append("--session", "spoofed", "--task-id", "task-canary", "--create-rule",
                    "--log-file", "other.md", topic="Projects/Alpha/rule-canary")
        self.event(1)
        self.classifier.assert_not_called()
        self.assert_absent("prompt-canary", "Fixed the parser.", "rule-canary", "task-canary")
        self.event(2, "Fix the parser")
        self.append(expected="ok")

    def test_parent_block_wins_over_allow_without_matching_sibling(self):
        self.call("policy", "block-topic", "--path", "Projects/Alpha/Restricted Area")
        self.event(1, "Fix the parser")
        blocked = "PROJECTS > Alpha > Restricted-Area > NewLeaf"
        self.assertFalse(self.check(blocked))
        original_rules = self.rules.read_bytes()
        self.append("--create-rule", "--task-id", "test-task", topic=blocked)
        self.event(1)
        self.assertEqual(self.rules.read_bytes(), original_rules)
        self.assert_absent("NewLeaf", "Fixed the parser.")
        self.event(2, "Fix the parser")
        self.append(topic="Projects/Alpha/Restricted Area Two", expected="ok")

    def test_implicit_and_explicit_secondary_categories_are_screened_before_save(self):
        self.call("policy", "block-topic", "--path", "Projects/Alpha/Restricted Area")
        for i, (body, options) in enumerate((
            ("Category: Projects/Alpha/Restricted Area\nFixed the parser.", []),
            ("Fixed the payroll parser.", []),
            ("Fixed the parser.", ["--title", "Payroll"]),
            ("Fixed the parser.", ["--files", "src/payroll.py"]),
            ("### Restricted Area\nFixed the parser.", ["--no-escape-headings"]),
        )):
            with self.subTest(i=i):
                self.event(i, "Fix the parser")
                self.append(*options, body=body)
                self.event(i)
        self.classifier.assert_not_called()
        self.assert_absent("Fixed the parser.", "Fixed the payroll parser.", "src/payroll.py")

    def test_identifying_metadata_and_private_prompts_leave_no_trace_or_reminder(self):
        marker = "canary@example.invalid"
        for i, flag in enumerate(("--title", "--agent", "--session", "--files", "--log-file", "--commit")):
            with self.subTest(flag=flag):
                self.event(i, "Fix the parser")
                self.append(flag, marker)
                self.event(i)
        self.event("mixed", "Fix the parser and check my email " + marker)
        self.append()
        self.event("mixed")
        self.event("body", "Fix the parser")
        self.append(body="Fixed the parser for " + marker)
        self.event("body")
        self.classifier.assert_not_called()
        self.assert_absent(marker, "Fixed the parser.")

    def test_blocked_session_stays_blocked_across_turns_without_blocking_the_project(self):
        self.event(1, "Fix the parser")
        self.call("policy", "block-session")
        self.assertFalse(self.check())
        self.append("--session", "other", "--task-id", "other-task")
        self.event(1)
        self.event(2, "Fix the parser")
        self.append()
        self.event(2)
        self.assert_absent(self.session, "Fixed the parser.")
        with patch.dict(os.environ, CODEX_THREAD_ID="another", CODEX_SESSION_ID="another"):
            self.event(3, "Fix the parser")
            self.append(expected="ok")

    def test_project_scope_uses_working_directory_not_shared_vault(self):
        other = self.project.with_name("project-two")
        other.mkdir()
        os.chdir(other)
        self.event(1, "Fix the parser")
        self.append()
        self.event(1)
        os.chdir(self.project)
        self.event(2, "Fix the parser")
        self.assertTrue(self.check())
        self.call("policy", "block-project", "--project", os.getcwd())
        self.assertFalse(self.check())
        self.append("--task-id", "other-task")
        self.event(2)
        self.classifier.assert_not_called()
        self.assert_absent("Fixed the parser.")

    def test_pause_applies_to_both_manual_and_automatic_recording(self):
        self.call("policy", "pause")
        self.event(1, "Fix the parser")
        self.append()
        self.event(1)
        with patch.dict(os.environ, CODEX_THREAD_ID="", CODEX_SESSION_ID=""):
            self.append()
            self.assert_absent("Fixed the parser.")
            self.call("policy", "resume")
            self.append(body="Manual notes.", expected="ok")
            self.call("policy", "block-topic", "--path", "Projects/Alpha")
            self.append()
            self.assert_absent("Fixed the parser.")

    def test_explicit_personal_only_in_separate_workspace(self):
        self.assertEqual(self.call("policy", "status")["mode"], "work")
        before = self.snapshot()
        self.call("init", "--mode", "personal", expected="error")
        self.assertEqual(before, self.snapshot())
        with patch.object(self, "vault", self.vault / "nested"):
            self.call("init", "--mode", "personal", expected="error")
            self.assertFalse(self.vault.exists())
        self.event("work", "가족 여행을 계획해줘")
        self.assertFalse(self.check())
        with patch.object(self, "vault", self.vault.with_name("personal")):
            self.assertEqual(self.call("init", "--mode", "personal")["mode"], "personal")
            self.assertEqual(self.call("init")["mode"], "personal")
            rules = (self.vault / "Classification_Rules.md").read_text(encoding="utf8")
            self.assertEqual(rules.count("| Personal | Interests |"), 1)
            self.call("init", "--mode", "work", expected="error")
            self.assertEqual(self.call("policy", "status")["mode"], "personal")
            self.event("not-allowed", "가족 여행을 계획해줘")
            self.assertFalse(self.check("Projects/Sample Project"))
            self.call("policy", "allow", "--project", os.getcwd(), "--path", "Personal/Daily Life")
            self.event("trip", "이번 휴가에 가족 여행을 어디로 가면 좋을까?")
            self.assertTrue(self.check("Personal/Daily Life"))
            res = self.append("--title", "여름 휴가", topic="Personal/Daily Life",
                              body="가족 여행 후보지는 바다와 산.", expected="ok")
            self.assertIn("가족 여행 후보지", (self.vault / res["log_path"]).read_text(encoding="utf8"))
            self.assert_absent("이번 휴가에 가족 여행", self.session)
            self.call("policy", "pause")
            self.assertFalse(self.check("Personal/Daily Life"))
        self.assert_absent("가족 여행 후보지")

    def test_personal_does_not_allow_credentials_transcripts_or_opt_out(self):
        with patch.object(self, "vault", self.vault.with_name("personal")):
            self.call("init", "--mode", "personal")
            topic = "Projects/Sample Project"
            self.call("policy", "allow", "--project", os.getcwd(), "--path", topic)
            for i, prompt in enumerate(("여행 계획은 기록하지 마", "My API_KEY=demo", "User: My diary",
                                        "가족 이메일 nobody@example.invalid", "Please do not log my vacation")):
                self.event(i, prompt)
                self.assertFalse(self.check(topic))
            for i, body in enumerate(("저녁 메뉴\n사용자: 추천", "가족 여행\n## 숨은 분류", "password=demo",
                                      "계정 nobody@example.invalid", "내 이름은 가상", "연락처 010-0000-0000")):
                self.event("write-" + str(i), "여행 계획을 정리해줘")
                self.assertTrue(self.check(topic))
                self.append(body=body, topic=topic)
            self.event("title", "가족 여행")
            self.append("--title", "token=demo", body="여행 경로를 정리함.", topic=topic)
            self.call("policy", "block-topic", "--path", topic)
            self.event("blocked", "가족 여행")
            self.assertFalse(self.check(topic))
            self.assertEqual(self.call("recover", "--dry-run")["pending"], 0)
            self.assert_absent("nobody@example.invalid", "숨은 분류", "password=demo", "token=demo")
        self.classifier.assert_not_called()

    def test_legacy_and_invalid_collection_modes(self):
        def change(value):
            with agent_cli.recording_queue.transaction(self.vault) as db:
                config = agent_cli.policy.read(db)
                if value is None:
                    config.pop("mode")
                else:
                    config["mode"] = value
                db.execute("UPDATE collection_policy SET data=?", (json.dumps(config),))
        change(None)
        self.assertEqual(self.call("policy", "status")["mode"], "work")
        self.event("legacy", "가족 여행 일정은 어떻게 하지?")
        self.assertFalse(self.check())
        change("invalid")
        self.call("policy", "status", expected="error")
        self.event("invalid", "Fix the parser")
        self.assertFalse(self.check())

    def test_explicit_init_work_preserves_legacy_manual_journals(self):
        with patch.object(self, "vault", self.vault.with_name("work")):
            self.assertFalse(self.call("init")["protected"])
            self.call("init", "--mode", "personal", expected="error")
            self.assertFalse(self.call("policy", "status")["protected"])
            self.assertTrue(self.call("init", "--mode", "work")["protected"])
            with patch.dict(os.environ, CODEX_THREAD_ID="", CODEX_SESSION_ID=""):
                self.append(topic="Projects/Sample Project", body="여행을 계획함.")
                self.append(topic="Projects/Sample Project", body="password=demo")
            self.assert_absent("여행을 계획함.", "password=demo")

    def queue_one(self, body):
        result = self.append(body=body, expected="busy")
        self.assertTrue(result["queued"])
        self.assertEqual(self.call("recover", "--dry-run")["pending"], 1)
        # Windows locks byte zero of the separate owner file until the writer exits.
        self.assertIn(body.encode(), self.queue_file().read_bytes())
        return result["task_id"]

    def queue_file(self):
        return self.vault / "scripts" / ".runtime" / "recordings" / "queue.sqlite3"

    def test_block_during_contention_immediately_erases_pending_body_without_retry(self):
        for i, (action, *options) in enumerate((
            ("block-session",), ("block-topic", "--path", "Projects/Alpha"),
            ("block-project", "--project", os.getcwd()),
        )):
            with self.subTest(action=action):
                self.event(i, "Fix the parser")
                marker = f"Fixed the transient parser {i}."
                with agent_cli.VaultProcessLock(str(self.vault), "another-writer"):
                    task = self.queue_one(marker)
                    self.call("policy", action, *options)
                    self.assertNotIn(marker.encode(), self.queue_file().read_bytes())
                    self.assertEqual(self.call("recover", "--dry-run")["pending"], 0)
                self.event(i)
                self.call("policy", "un" + action, *options)
                self.assertEqual(self.call("recover", "--task-id", task)["jobs"], [])
                self.assert_absent(marker)
        self.classifier.assert_not_called()

    def test_skip_turn_revokes_only_that_turn_and_keeps_next_turn_usable(self):
        self.event("skip", "Fix the parser")
        with agent_cli.VaultProcessLock(str(self.vault), "another-writer"):
            self.queue_one("Fixed the ephemeral parser.")
            self.call("policy", "skip-turn")
        self.assertFalse(self.check())
        self.append("--task-id", "new-task")
        self.event("skip")
        self.assertEqual(self.call("recover")["pending"], 0)
        self.assert_absent("Fixed the ephemeral parser.", "Fixed the parser.")
        self.event("next", "Fix the parser")
        self.append(expected="ok")
        self.classifier.assert_called_once()

    def test_block_between_reservation_and_markdown_write_wins(self):
        self.event(1, "Fix the parser")
        record = agent_cli._record

        def block_then_record(*args, **kwargs):
            self.assertEqual(self.call("recover", "--dry-run")["pending"], 1)
            self.call("policy", "block-session")
            return record(*args, **kwargs)

        with patch.object(agent_cli, "_record", side_effect=block_then_record) as writer:
            self.append(body="Fixed the race-condition parser.")
            writer.assert_called_once()
        self.event(1)
        self.assertEqual(self.call("recover")["pending"], 0)
        self.assert_absent("Fixed the race-condition parser.")
        self.classifier.assert_not_called()

    def test_saved_receipt_loses_metadata_and_block_stops_reindexing_without_deleting_source(self):
        self.event(1, "Fix the parser")
        with patch.object(agent_cli, "run_production_classifier", return_value={"ok": False}):
            saved = self.append("--title", "Parser milestone", "--files", "src/marker.py", expected="error")
        self.assertTrue(saved["queued"])
        log = self.vault / saved["log_path"]
        original = log.read_bytes()
        self.assertIn(b"Fixed the parser.", original)
        with agent_cli.recording_queue._database(self.vault) as db:
            row = db.execute("SELECT data FROM collection_origins WHERE source_id=?",
                             (saved["source_id"],)).fetchone()
            self.assertRegex(json.loads(row["data"])["session"], r"^[a-f0-9]{32}$")
        for path, data in self.snapshot().items():
            if "recordings" in path.parts:
                for marker in (b"Fixed the parser.", b"Parser milestone", b"src/marker.py", self.session.encode()):
                    self.assertNotIn(marker, data, str(path))
        self.call("policy", "block-session")
        self.event(1)
        self.assertEqual(self.call("recover")["pending"], 0)
        self.call("policy", "unblock-session")
        self.assertEqual(self.call("recover", "--task-id", saved["task_id"])["jobs"], [])
        self.classifier.assert_not_called()
        self.assertEqual(log.read_bytes(), original)

    def test_recovery_rechecks_new_keyword_classification_under_current_rules(self):
        self.call("policy", "block-topic", "--path", "Projects/Alpha/Restricted Area")
        self.event(1, "Fix the parser")
        marker = "Fixed the secondary parser."
        with agent_cli.VaultProcessLock(str(self.vault), "another-writer"):
            task = self.queue_one(marker)
        rules = self.rules.read_text(encoding="utf-8")
        self.rules.write_text(rules.replace("payroll", "payroll, secondary"), encoding="utf-8")
        self.assertEqual(self.call("recover", "--task-id", task)["pending"], 0)
        self.assert_absent(marker)
        self.classifier.assert_not_called()

    def test_damaged_policy_cannot_enable_append_or_echo_inputs(self):
        self.event(1, "Fix the parser")
        self.assertTrue(self.check())
        with agent_cli.recording_queue.transaction(self.vault) as db:
            db.execute("UPDATE collection_policy SET data='broken-json'")
        before = self.snapshot()
        self.assertFalse(self.check())
        self.append("--task-id", "broken-task-canary", body="Fixed the damaged guard.")
        self.event(1)
        self.event(2, "Fix the broken-prompt-canary")
        self.append()
        self.event(2)
        self.classifier.assert_not_called()
        self.assert_absent("broken-task-canary", "broken-prompt-canary", "Fixed the damaged guard.",
                           "Fixed the parser.")
        self.assertEqual(before, self.snapshot())

    def test_mixed_topic_prompt_and_implicit_opt_out_cannot_start_a_turn(self):
        self.call("policy", "block-topic", "--path", "Projects/Alpha/Restricted Area")
        for i, prompt in enumerate((
            "Fix the payroll parser and run tests.",
            "Fix the parser under Projects/Alpha/Restricted Area.",
            "Fix the parser. No need to record this.",
            "Fix the parser. I do not want this recorded.",
        )):
            self.event(i, prompt)
            self.assertFalse(self.check())
            self.append()
            self.event(i)
        self.assert_absent("Fixed the parser.")
        self.event("sibling", "Fix the parser for Restricted Area Two")
        self.append(topic="Projects/Alpha/Restricted Area Two", expected="ok")

    def test_denial_revokes_earlier_pending_summary_in_same_turn(self):
        self.event(1, "Fix the parser")
        with agent_cli.VaultProcessLock(str(self.vault), "another-writer"):
            self.queue_one("Fixed the short-lived parser.")
            self.append("--task-id", "second", body="Fixed it for me@example.invalid.")
        self.event(1)
        self.assertEqual(self.call("recover")["pending"], 0)
        self.assert_absent("short-lived", "me@example.invalid")

    def test_unrelated_append_cannot_republish_a_suspended_source(self):
        self.event(1, "Fix the parser")
        with patch.object(agent_cli, "run_production_classifier", return_value={"ok": False}):
            result = self.append(body="Fixed the withheld parser.", expected="error")
        self.call("policy", "block-session")
        with patch.dict(os.environ, CODEX_THREAD_ID="unrelated", CODEX_SESSION_ID="unrelated"):
            self.event(2, "Fix the parser")
            self.append(expected="ok")
            self.call("update")
        self.assertIn(b"withheld", (self.vault / result["log_path"]).read_bytes())
        for path, data in self.snapshot().items():
            if "Daily_Logs" not in path.parts:
                self.assertNotIn(b"withheld", data, str(path))

    def test_lost_store_does_not_reset_protection(self):
        self.call("policy", "pause")
        self.queue_file().unlink()
        self.assertFalse(self.check())
        self.append("--task-id", "canary-task")
        self.assertFalse(self.queue_file().exists())
        self.assert_absent("Fixed the parser.", "canary-task")

    def test_missing_session_does_not_bypass_policy_with_agent_flag_or_environment(self):
        with patch.dict(os.environ, CODEX_THREAD_ID="", CODEX_SESSION_ID=""):
            self.append("--agent", "demo")
            with patch.dict(os.environ, CODEX_CI="1"):
                self.append()
        self.assert_absent("Fixed the parser.")

    def test_invalid_append_leaves_no_origin(self):
        self.event(1, "Fix the parser")
        self.append("--supersedes", "missing", expected="error")
        with agent_cli.recording_queue._database(self.vault) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM collection_origins").fetchone()[0], 0)

    def test_legacy_pending_is_preserved_and_held_on_hook_upgrade(self):
        with patch.object(self, "vault", self.vault.with_name("legacy")):
            agent_cli.recording_queue.reserve(self.vault, "legacy", {"content": "legacy-marker"}, "2025-01-01")
            self.event(1, "Fix the parser")
            self.assertEqual(self.call("policy", "status")["held"], 1)
            self.assertEqual(self.call("recover")["pending"], 0)
            self.assertIn(b"legacy-marker", self.queue_file().read_bytes())
            self.call("policy", "pause")
            self.assertNotIn(b"legacy-marker", self.queue_file().read_bytes())

    def test_denied_turn_cannot_create_a_rule_or_reclassify(self):
        self.event(1, "Fix the parser")
        saved = self.append(expected="ok")
        self.call("policy", "block-session")
        rules = self.rules.read_bytes()
        self.call("rule-add", "--path", "Projects/Alpha/SkipCanary", expected="skipped")
        self.call("classify", "--source-id", saved["source_id"], "--path",
                  "Projects/Alpha/SkipCanary", expected="skipped")
        self.assertEqual(self.rules.read_bytes(), rules)
        self.assert_absent("SkipCanary")

    def test_crash_after_markdown_before_receipt_cannot_republish_cancelled_source(self):
        self.event(1, "Fix the parser")
        with patch.object(agent_cli.recording_queue, "mark_saved", side_effect=SystemExit):
            with self.assertRaises(SystemExit):
                self.append(body="Fixed the interrupted parser.")
        self.call("policy", "block-session")
        self.call("update")
        self.assertEqual(self.call("recover")["pending"], 0)
        for path, data in self.snapshot().items():
            if "Daily_Logs" not in path.parts:
                self.assertNotIn(b"interrupted parser", data, str(path))

    def test_direct_reservation_without_scope_cannot_write_to_protected_queue(self):
        with self.assertRaises(agent_cli.policy.Denied):
            agent_cli.recording_queue.reserve(
                self.vault, "untrusted", {"content": "direct-reserve-canary"}, "2025-01-01"
            )
        self.assert_absent("direct-reserve-canary", "untrusted")

    def test_allowing_another_project_does_not_reopen_a_blocked_topic_or_close_unrelated_turns(self):
        self.event(1, "Fix the parser")
        other = self.project.with_name("another")
        other.mkdir()
        self.call("policy", "block-project", "--project", str(other))
        self.assertTrue(self.check())
        self.call("policy", "block-topic", "--path", "Projects")
        self.allow()
        self.event(2, "Fix the parser")
        self.assertFalse(self.check())
        self.append()
        self.event(2)
        self.assert_absent("Fixed the parser.")

    def test_policy_change_during_classification_prevents_publication(self):
        import hierarchical_classifier
        self.event(1, "Fix the parser")
        classify = hierarchical_classifier.classify_unit

        def block_during_classification(*args, **kwargs):
            self.call("policy", "block-session")
            return classify(*args, **kwargs)

        with patch.object(hierarchical_classifier, "classify_unit", side_effect=block_during_classification):
            self.append(body="Fixed the race parser.", expected="skipped")
        self.assertEqual(self.call("recover")["pending"], 0)
        for path, data in self.snapshot().items():
            if "Daily_Logs" not in path.parts:
                self.assertNotIn(b"race parser", data, str(path))

    def test_protected_insertion_validates_the_new_entry_instead_of_the_final_topic(self):
        self.event(1, "Fix the parser")
        self.append("--title", "First", expected="ok")
        self.event(1)
        self.event(2, "Fix the parser")
        last = self.append("--title", "Other", topic="Projects/Alpha/Planning", expected="ok")
        self.event(2)
        self.call("policy", "block-topic", "--path", "Projects/Alpha/Planning")
        self.event(3, "Fix the parser")
        self.append("--title", "Later", expected="ok")
        text = (self.vault / last["log_path"]).read_text(encoding="utf-8")
        self.assertLess(text.index("###### Later"), text.index("### Planning"))
        self.assertEqual(text.count("### Testing"), 1)
        self.assertEqual(text.count("###### Other"), 1)

    def test_invalid_argument_does_not_quote_sensitive_input(self):
        marker = "rejected@example.invalid"
        with redirect_stderr(self.output), self.assertRaises(SystemExit):
            agent_cli.main(["--vault-dir", str(self.vault), "append", "--path", self.topic, "--state", marker])
        self.assert_absent(marker)

    def test_malformed_hook_closes_previous_authorization(self):
        self.event(1, "Fix the parser")
        self.assertTrue(self.check())
        self.assertEqual(self.call("codex-hook", stdin="broken-event-canary"), {})
        self.assertFalse(self.check())
        self.append()
        self.assert_absent("broken-event-canary", "Fixed the parser.")


if __name__ == "__main__":
    unittest.main()
