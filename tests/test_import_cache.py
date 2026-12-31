"""Incremental history reads must not create a second copy of the history."""
from datetime import datetime
import io
import json
import os
from contextlib import redirect_stdout
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import agent_cli as cli
import collection_policy as policy
import import_history as history
import recording_queue as queue


class ImportCacheTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.vault = self.home / "journal"
        self.project = self.home / "Alpha"
        self.project.mkdir()

    def write(self, relative, *rows):
        path = self.home / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(json.dumps(row) for row in rows), encoding="utf-8")
        return path

    def codex(self, name="hidden-session", day=17, alias=None, prompt="Fix the parser"):
        stamp = datetime(2024, 6, day, 12).astimezone().isoformat()
        return self.write(f".codex/sessions/rollout-{name}.jsonl",
                          dict(type="session_meta", payload=dict(id=name, session_id=alias, source="cli",
                                                                  timestamp=stamp, cwd=str(self.project))),
                          dict(type="event_msg", timestamp=stamp, payload=dict(type="user_message", message=prompt)))

    def scan(self, year=None, save=False):
        plan = history.Plan(self.vault, "work", year)
        result = plan.scan(home=self.home)
        if save:
            self.assertEqual(plan.apply(result["token"])["status"], "ok")
        return result

    def cache(self):
        with queue._database(self.vault) as db:
            if not policy._table(db, "history_scan_cache"):
                return []
            return [tuple(row) for row in db.execute("SELECT * FROM history_scan_cache")]

    def test_confirmed_scan_is_opaque_and_prereview_is_read_only(self):
        path = self.codex()
        self.assertEqual(self.scan()["unchanged_files"], 0)
        self.assertFalse(self.vault.exists())
        self.scan(save=True)
        previous = self.cache()
        self.assertEqual(len(previous), 1)
        for field in previous[0][:2]:
            self.assertRegex(field, r"^[0-9a-f]{64}$")
        self.assertEqual(previous[0][2:], (1, 0))
        with patch.object(history, "_native_events", side_effect=AssertionError("reread body")):
            retry = self.scan()
        self.assertEqual(retry["unchanged_files"], 1)
        self.assertEqual(retry["unchanged_bytes"], path.stat().st_size)
        self.assertEqual(retry["skipped"], {"duplicate": 1})
        self.assertEqual(retry["count"], 0)
        self.assertEqual(self.scan(year=2024)["unchanged_files"], 0)
        self.codex(day=18)
        self.assertEqual(self.scan()["count"], 1)
        self.assertEqual(self.cache(), previous)

    def test_new_fragment_rereads_only_its_own_group(self):
        self.codex("first", alias="linked")
        self.codex("second")
        self.scan(save=True)
        self.codex("continued", day=18, alias="linked")
        with patch.object(history, "_native_events", wraps=history._native_events) as reads:
            result = self.scan(save=True)
        self.assertEqual(reads.call_count, 2)
        self.assertEqual((result["unchanged_files"], result["count"]), (1, 1))
        self.assertEqual(result["skipped"], {"duplicate": 2})
        retry = self.scan()
        self.assertEqual((retry["unchanged_files"], retry["skipped"]), (3, {"duplicate": 3}))

    def test_new_keyword_invalidates_previous_file(self):
        self.codex()
        self.scan(save=True)
        cli.add_rule_to_markdown(self.vault / "Classification_Rules.md", "Projects/Alpha/Parsing", "parser")
        result = self.scan()
        self.assertEqual(result["unchanged_files"], 0)
        self.assertEqual(result["topics"], [{"path": "Projects/Alpha/Parsing", "count": 1}])

    def test_new_journal_coverage_only_invalidates_its_session(self):
        self.codex("unrelated")
        self.codex("latest")
        self.scan(save=True)
        env = {key: "" for key in os.environ if key.startswith(
            ("CODEX_", "CLAUDE_", "PAGENT_", "OPENCODE_", "AGENT2TOPIC_"))}
        with patch.dict(os.environ, env), redirect_stdout(io.StringIO()):
            code = cli.main(["--vault-dir", str(self.vault), "append", "--path", "Projects/Alpha/Debugging",
                             "--title", "Parser", "--content", "Fixed parser warnings.", "--session",
                             "latest", "--agent", "codex", "--date", "2024-06-17", "--json"])
        self.assertEqual(code, 0)
        with patch.object(history, "_native_events", wraps=history._native_events) as reads:
            result = self.scan()
        self.assertEqual([c.args[0].source.stem for c in reads.call_args_list], ["rollout-latest"])
        self.assertEqual(result["unchanged_files"], 1)
        self.assertEqual(result["skipped"], {"duplicate": 2})

    def test_folder_metadata_invalidates_store(self):
        folder = ".grok/sessions/projects/test/"
        self.write(folder + "summary.json", {"info": {"id": "session", "cwd": str(self.project)}})
        self.write(folder + "updates.jsonl", {
            "method": "session/update", "params": {
                "sessionId": "session", "_meta": {"agentTimestampMs": 1718600000000},
                "update": {"sessionUpdate": "user_message_chunk", "_meta": {"promptIndex": 1},
                           "content": {"type": "text", "text": "Fix the parser"}}}})
        self.scan(save=True)
        self.assertEqual(self.scan()["unchanged_files"], 2)
        self.write(folder + "summary.json", {"parent_session_id": "parent"})
        result = self.scan()
        self.assertEqual((result["unchanged_files"], result["skipped"], result["count"]), (0, {}, 0))

    def test_sync_warms_legacy_vault_and_rechecks_blocks(self):
        self.codex()
        policy.initialize_mode(str(self.vault), "work")
        cli.ensure_workspace_initialized(str(self.vault))
        cli.add_rule_to_markdown(self.vault / "Classification_Rules.md", "Projects/Alpha")
        policy.configure(self.vault, "allow", project=str(self.project), path="Projects/Alpha")
        self.scan(save=True)
        with queue.transaction(self.vault) as db:
            db.execute("DROP TABLE history_scan_cache")
        plan = history.Plan(self.vault, "work")
        self.assertEqual(plan.scan(home=self.home)["count"], 0)
        plan.warm_cache()
        self.assertEqual(self.scan()["unchanged_files"], 1)
        policy.configure(self.vault, "block-session", session_ref=policy.key("hidden-session"))
        result = self.scan()
        self.assertEqual(result["unchanged_files"], 0)
        self.assertEqual(result["skipped"], {"policy": 1})

    def test_changed_during_read_and_date_warnings_are_not_cached(self):
        self.codex()
        self.codex("stable")
        read = history._native_events

        def changing(session, warn):
            yield from read(session, warn)
            if session.source.stem == "rollout-hidden-session":
                self.codex(day=19, prompt="Fix this parser error")

        with patch.object(history, "_native_events", side_effect=changing):
            self.scan(save=True)
        self.assertEqual(len(self.cache()), 1)
        result = self.scan()
        self.assertEqual((result["unchanged_files"], result["count"]), (1, 1))
        with patch.object(history, "_local_time", side_effect=ValueError):
            self.assertEqual(self.scan()["warnings"], {"missing_date": 1})


if __name__ == "__main__":
    unittest.main()
