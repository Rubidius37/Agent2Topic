"""Import boundaries, consent, privacy controls, and re-scanning."""
from contextlib import redirect_stdout
from datetime import datetime
import io
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import agent_cli as cli
import collection_policy as policy
import import_history as history
import recording_queue as queue


class HistoryTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        self.home = root / "profile"
        self.vault = root / "Workspace"
        self.project = root / "projects" / "Alpha"
        self.project.mkdir(parents=True)
        env = patch.dict(os.environ, {k: "" for k in os.environ if k.startswith(
            ("CODEX_", "CLAUDE_", "PAGENT_", "OPENCODE_", "AGENT2TOPIC_"))})
        env.start()
        self.addCleanup(env.stop)

    def call(self, *args, code=0):
        output = io.StringIO()
        with redirect_stdout(output):
            result = cli.main(["--vault-dir", str(self.vault), *args, "--json"])
        self.assertEqual(result, code, output.getvalue()[:400])
        return json.loads(output.getvalue())

    def session(self, sid="owner", *prompts, alias=None, project=None, archived=False, day=17):
        folder = "archived_sessions" if archived else "sessions"
        path = self.home / ".codex" / folder / f"rollout-{sid}.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        stamp = datetime(2024, 6, day, 12).astimezone().isoformat()
        events = [dict(type="session_meta", payload=dict(id=sid, session_id=alias, source="cli",
                                                         timestamp=stamp, cwd=str(project or self.project)))]
        for text in prompts or ("Fix the parser",):
            events.append(dict(type="event_msg", timestamp=stamp,
                               payload=dict(type="user_message", message=text)))
        path.write_text("\n".join(map(json.dumps, events)), encoding="utf-8")

    def allow(self):
        policy.initialize_mode(str(self.vault), "work")
        cli.ensure_workspace_initialized(str(self.vault))
        cli.add_rule_to_markdown(self.vault / "Classification_Rules.md", "Projects/Alpha")
        policy.configure(self.vault, "allow", project=str(self.project), path="Projects/Alpha")

    def preview(self, **kwargs):
        return history.Plan(self.vault, "work").scan(home=self.home, **kwargs)

    def test_source_isolation_fragments_dates_and_confirmation(self):
        self.session("first", "Fix the parser", "Fix parser twice", alias="thread")
        self.session("later", alias="thread", day=18)
        self.session("last", archived=True)
        opts = ("import", "--home", str(self.home), "--year", "2024")
        self.assertEqual(self.call(*opts, "--include-archived")["count"], 3)
        preview = self.call(*opts)
        self.assertEqual((preview["count"], preview["days"]), (2, 2))
        self.assertEqual(history.Plan(self.vault, "work", 2023).scan(home=self.home)["count"], 0)
        self.call(*opts, "--include-archived", "--confirm", preview["token"], code=1)
        empty = self.home / "empty"
        empty.mkdir()
        with patch.dict(os.environ, CODEX_HOME=str(self.home / ".codex")):
            self.assertEqual(self.call("import", "--home", str(empty))["count"], 0)
        self.assertFalse((self.vault / "Daily_Logs").exists())
        self.assertEqual(self.call(*opts, "--confirm", preview["token"])["count"], 2)
        self.assertEqual(self.preview(archived=True)["count"], 1)

    def test_work_and_opt_in_personal_are_isolated(self):
        self.session("travel", "Plan a family vacation")
        self.session("email", "Fix the parser for someone@example.org")
        self.assertEqual(self.preview()["count"], 0)
        plan = history.Plan(self.vault, "personal")
        view = plan.scan(home=self.home)
        self.assertEqual(view["count"], 1, view)
        self.assertTrue(view["topics"][0]["path"].startswith("Personal/"))
        self.assertEqual(plan.apply(view["token"])["status"], "ok")
        self.assertEqual(policy.status(self.vault)["mode"], "personal")
        with self.assertRaises(ValueError):
            self.preview()

    def test_policy_rechecked_and_alias_blocked(self):
        self.allow()
        self.session("first", alias="thread")
        self.session("later", alias="thread", day=18)
        plan = history.Plan(self.vault, "work")
        view = plan.scan(home=self.home)
        self.assertEqual(view["count"], 2)
        policy.configure(self.vault, "block-session", session_ref=policy.key("later"))
        with self.assertRaises(ValueError):
            plan.apply(view["token"])
        self.assertEqual(self.preview()["count"], 0)
        self.assertFalse(list((self.vault / "Daily_Logs").rglob("*.md")))

    def test_sync_needs_authorization_and_skips_other_projects(self):
        self.session()
        self.session("other", project=self.project.parent / "Beta")
        args = ("import", "--codex-home", str(self.home / ".codex"), "--sync")
        with patch.object(history.Plan, "scan", side_effect=AssertionError("Unexpected scan")):
            self.call(*args, code=1)
        self.allow()
        self.assertEqual(self.call(*args)["count"], 1)
        self.assertEqual(self.call(*args)["count"], 0)
        self.session("new", day=18)
        self.assertEqual(self.call(*args)["count"], 1)
        policy.configure(self.vault, "block-topic", path="Projects/Alpha")
        self.session("blocked", day=19)
        self.assertEqual(self.call(*args)["count"], 0)
        self.assertNotIn("Beta", (self.vault / "Classification_Rules.md").read_text(encoding="utf-8"))

    def test_deletion_preserves_only_receipt(self):
        self.session()
        plan = history.Plan(self.vault, "work")
        plan.apply(plan.scan(home=self.home)["token"])
        with queue._database(self.vault) as db:
            sid, = db.execute("SELECT source_id FROM history_imports").fetchone()
        args = ("privacy", "delete", "--id", sid)
        self.call(*args, "--confirm", self.call(*args)["confirm"])
        with queue._database(self.vault) as db:
            row = db.execute("SELECT source_id, origin FROM history_imports").fetchone()
            self.assertEqual(tuple(row), (None, None))
            self.assertEqual(db.execute("SELECT count(*) FROM history_scan_cache").fetchone()[0], 0)
        self.assertEqual(self.preview()["count"], 0)

    def test_existing_journal_entry_invalidates_preview_and_covers_that_session_day(self):
        self.session()
        self.session("other", day=18)
        cli.ensure_workspace_initialized(str(self.vault))
        cli.add_rule_to_markdown(self.vault / "Classification_Rules.md", "Projects/Alpha/Parsing", "parser")
        plan = history.Plan(self.vault, "work")
        view = plan.scan(home=self.home)
        self.assertEqual(view["topics"], [dict(path="Projects/Alpha/Parsing", count=2)])
        self.call("append", "--path", "Projects/Alpha/Parsing", "--title", "Parser",
                  "--content", "Fixed parser warnings.", "--session", "owner",
                  "--agent", "codex", "--date", "2024-06-17")
        with self.assertRaises(ValueError):
            plan.apply(view["token"])
        fresh = self.preview()
        self.assertEqual((fresh["count"], fresh["skipped"].get("duplicate")), (1, 1))

    def test_retry_after_interrupted_batch_reuses_the_first_day(self):
        self.session()
        self.session("other", day=18)
        plan = history.Plan(self.vault, "work")
        token = plan.scan(home=self.home)["token"]
        original = cli.atomic_write_text

        def interrupt(path, data):
            if Path(path).name == "2024-06-18.md":
                raise OSError("Interrupted")
            return original(path, data)

        with patch.object(cli, "atomic_write_text", side_effect=interrupt), self.assertRaises(OSError):
            plan.apply(token)
        retry = history.Plan(self.vault, "work")
        view = retry.scan(home=self.home)
        self.assertEqual(retry.apply(view["token"])["status"], "ok")
        files = list((self.vault / "Daily_Logs").rglob("*.md"))
        self.assertEqual(len(files), 2)
        for path in files:
            self.assertEqual(path.read_text(encoding="utf-8").count("###### "), 1)
        self.assertEqual(self.preview()["count"], 0)

    def test_dashboard_never_accepts_a_path_or_reuses_a_token(self):
        server = SimpleNamespace(history_lock=threading.Lock(), history_plan=None)
        opts = dict(mode="work", year=None, archived=False)
        preview = (server, self.vault, "/api/history/preview")
        apply = (server, self.vault, "/api/history/apply")
        with self.assertRaises(ValueError):
            history.dashboard(*preview, {**opts, "home": str(self.home)})
        self.session()
        with patch.object(Path, "home", return_value=self.home):
            token = history.dashboard(*preview, opts)["token"]
        self.assertTrue(token)
        with self.assertRaises(ValueError):
            history.dashboard(*apply, {"token": "stale"})
        with self.assertRaises(ValueError):
            history.dashboard(*apply, {"token": token})

    def test_invalid_timestamps_are_rejected(self):
        for value in (float("nan"), float("inf"), False, "bad", None, 0):
            with self.subTest(value=value), self.assertRaises(ValueError):
                history._local_time(value)


if __name__ == "__main__":
    unittest.main()
