"""All adapters submit to one policy, journal, index and reporting pipeline."""

from contextlib import redirect_stdout, redirect_stderr
import io
import json
import os
from pathlib import Path
import re
import tempfile
import unittest
from unittest.mock import patch

from test_agent_cli import RULES, agent_cli, inprocess_classifier
import career_cases


class SharedJournalTests(unittest.TestCase):
    topic = "Projects/Alpha/Testing"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cwd = Path(tmp.name).resolve()
        self.vault = self.cwd / "demo journal"
        self.vault.mkdir()
        (self.vault / "Classification_Rules.md").write_text(RULES, encoding="utf-8")
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.cwd)
        env = patch.dict(os.environ, {k: "" for k in os.environ if k.startswith(
            ("CODEX_", "CLAUDE", "GEMINI_", "PAGENT_", "AGENT2TOPIC_", "OPENCODE"))})
        env.start()
        self.addCleanup(env.stop)
        run = patch.object(agent_cli, "run_production_classifier", side_effect=inprocess_classifier)
        run.start()
        self.addCleanup(run.stop)
        self.cli("policy", "allow", "--project", ".", "--path", "Projects/Alpha")

    def cli(self, *args, stdin=""):
        out = io.StringIO()
        with patch("sys.stdin", io.StringIO(stdin)), redirect_stdout(out), redirect_stderr(io.StringIO()):
            rc = agent_cli.main(["--vault-dir", str(self.vault), *args,
                                 *([] if args[0].endswith("-hook") else ["--json"])])
        self.assertEqual(rc, 0, out.getvalue()[:300])
        return json.loads(out.getvalue())

    def send(self, agent, name="UserPromptSubmit", **changes):
        event = dict(hook_event_name=name, session_id="same-test-session", turn_id="same-test-turn",
                     prompt="Implement the new parser.", cwd=str(self.cwd))
        if agent in ("gemini", "claude"):
            event.pop("turn_id")
        if agent == "gemini":
            event["hook_event_name"] = {"UserPromptSubmit":"BeforeAgent", "Stop":"AfterAgent"}.get(name, name)
            event["prompt_response"] = "Fixed the parser."
        else:
            event["last_assistant_message"] = "Fixed the parser."
        event.update(changes)
        cmd = ([agent + "-hook"] if agent in ("codex", "claude", "gemini")
               else ["agent-hook", "--agent", agent])
        return self.cli(*cmd, stdin=json.dumps(event))

    def start(self, agent):
        reply = self.send(agent)
        if agent == "codex":
            self.assertEqual(reply, {})
            return []
        context = reply["hookSpecificOutput"]["additionalContext"]
        self.assertNotIn("same-test-session", context)
        self.assertNotIn("Implement the new parser", context)
        key, = set(re.findall(r"--binding ([\w-]+)", context))
        self.assertTrue(key.startswith(agent + "-"))
        return ["--binding", key]

    def check(self, binding):
        return self.cli("policy", "check", *binding, "--path", self.topic)["allowed"]

    def record(self, binding):
        return self.cli("append", *binding, "--path", self.topic, "--stdin", "--date", "2024-06-03",
                        stdin="Fixed and tested the parser.")

    def test_combined_history_and_recap_count_each_receipt_once(self):
        agents = ("codex", "claude", "gemini", "editor-x", "other-cli")
        ids = set()
        for agent in agents:
            with self.subTest(agent=agent), patch.dict(os.environ,
                    CODEX_THREAD_ID="same-test-session" if agent == "codex" else ""):
                binding = self.start(agent)
                self.assertTrue(self.check(binding))
                result = self.record(binding)
                self.assertEqual(result["status"], "ok")
                ids.add(result["source_id"])
                self.assertTrue(self.record(binding)["duplicate"])
                self.assertEqual(self.send(agent, "Stop"), {})
                self.assertFalse(self.check(binding))
                self.assertEqual(self.cli("search", "--agent", agent)["results"][0]["source_id"],
                                 result["source_id"])
        self.assertEqual(len(ids), len(agents))
        log, = (self.vault / "Daily_Logs").rglob("*.md")
        journal = log.read_text(encoding="utf-8")
        self.assertNotIn("same-test-session", journal)
        self.assertNotIn("Implement the new parser", journal)
        self.assertEqual(journal.count("Fixed and tested the parser."), len(agents))
        self.assertTrue(any("Fixed and tested the parser." in f.read_text(encoding="utf-8")
                            for f in (self.vault / "Subject").rglob("*.md")))
        index, = self.vault.rglob("organizer_metadata.json")
        for period in ("2024-06", "2024-Q2", "2024"):
            report = career_cases.show(self.vault, index, period, viewer=True, all_rows=True)
            self.assertEqual(report["agent_counts"], dict.fromkeys(agents, 1))
            self.assertEqual(report["record_count"], len(agents))
            self.assertEqual({row["source_id"] for row in report["entries"]}, ids)

    def test_new_project_does_not_match_template_and_old_keyword_conflict_fails_preflight(self):
        self.topic = "Projects/Alpha/Testing/Functional Test"
        rules = self.vault / "Classification_Rules.md"
        rules.write_text(agent_cli.DEFAULT_RULES_TEMPLATE, encoding="utf-8")
        self.cli("rule-add", "--path", self.topic)
        binding = self.start("editor")
        self.assertTrue(self.check(binding))
        self.assertEqual(self.record(binding)["status"], "ok")
        self.cli("rule-add", "--path", "Projects/Sample Project/Testing/Functional Test",
                 "--keywords", "functional test")
        self.assertFalse(self.check(binding))

    def test_scope_is_bound_to_directory_session_and_live_turn(self):
        first = self.start("claude")
        second = self.start("gemini")
        self.assertTrue(self.check(first))
        self.assertTrue(self.check(second))
        with patch.dict(os.environ, CLAUDE_CODE_SESSION_ID="same-test-session"):
            self.assertFalse(self.check(second))
            self.assertTrue(self.check(first))
            with patch.dict(os.environ, GEMINI_CLI="true"):
                self.assertFalse(self.check([]))
                self.assertFalse(self.check(first))
        with patch.dict(os.environ, GEMINI_CLI="true"):
            self.assertFalse(self.check(first))
            self.assertTrue(self.check(second))
        os.chdir(self.vault)
        self.assertFalse(self.check(first))
        os.chdir(self.cwd)
        self.cli("policy", "block-session", *first)
        self.assertFalse(self.check(first))
        self.assertTrue(self.check(second))
        self.assertEqual(self.send("claude"), {})
        self.assertEqual(self.record(first)["status"], "skipped")
        self.send("gemini", "SessionEnd")
        self.assertFalse(self.check(second))
        self.assertEqual(self.send("other", prompt="Do not record. Fix the parser."), {})
        self.assertFalse((self.vault / "Daily_Logs").exists())

    def test_hooks_do_not_record_raw_replies_or_loop(self):
        for agent in ("claude", "gemini", "custom"):
            binding = self.start(agent)
            reply = self.send(agent, "Stop")
            self.assertEqual(reply["decision"], "deny" if agent == "gemini" else "block")
            self.assertIn(binding[1], reply["reason"])
            self.assertEqual(self.send(agent, "Stop", stop_hook_active=True), {})
            self.assertFalse(self.check(binding))
        self.assertFalse((self.vault / "Daily_Logs").exists())

    def test_malformed_event_cannot_cancel_another_adapter_and_receipt_cannot_split(self):
        with patch.dict(os.environ, CODEX_THREAD_ID="same-test-session"):
            native = self.start("codex")
            self.assertEqual(self.send("claude", session_id=None), {})
            self.assertEqual(self.cli("gemini-hook", stdin="{"), {})
            self.assertTrue(self.check(native))
        binding = self.start("editor")
        self.assertEqual(self.record(binding)["status"], "ok")
        self.assertEqual(self.record([*binding, "--task-id", "other-task"])["status"], "skipped")
        self.assertEqual(self.cli("recap", "--period", "2024")["record_count"], 1)

    def test_reminder_can_resume_under_new_turn_with_original_binding(self):
        for agent in ("claude", "gemini", "custom"):
            binding = self.start(agent)
            reply = self.send(agent, "Stop")
            self.assertEqual(self.send(agent, prompt=reply["reason"], turn_id="continuation"), {})
            self.assertTrue(self.check(binding))
            self.assertEqual(self.record(binding)["status"], "ok")
            self.assertEqual(self.send(agent, "Stop", turn_id="continuation", stop_hook_active=True), {})
            self.assertFalse(self.check(binding))
