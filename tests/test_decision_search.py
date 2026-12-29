"""Decision and source retrieval through the CLI with disposable Markdown logs."""

from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from test_agent_cli import RULES, agent_cli, inprocess_classifier


class DecisionSearchTests(unittest.TestCase):
    topic = "Projects/Alpha/Testing"

    def setUp(self):
        vault = tempfile.TemporaryDirectory()
        self.addCleanup(vault.cleanup)
        self.root = Path(vault.name)
        self.log = self.root / "Daily_Logs" / "2025-02-01.md"
        self.log.parent.mkdir()
        (self.root / "scripts").mkdir()
        (self.root / "Classification_Rules.md").write_text(RULES, encoding="utf-8")
        runner = patch.object(agent_cli, "run_production_classifier", side_effect=inprocess_classifier)
        runner.start()
        self.addCleanup(runner.stop)

    def cli(self, *args, fail=False):
        output = io.StringIO()
        with redirect_stdout(output):
            status = agent_cli.main(["--vault-dir", str(self.root), *args, "--json"])
        raw = output.getvalue().strip()
        self.assertEqual(status != 0, fail, raw[:300])
        result = json.loads(raw)
        self.assertEqual(result["status"], "error" if fail else "ok")
        return result

    def append(self, title, *args, body="Set timeout to 200 ms.", fail=False):
        return self.cli("append", "--path", self.topic, "--title", title,
                        "--date", self.log.stem, "--content", body, *args, fail=fail)

    def search(self, *args):
        return self.cli("search", "--compact", *args)["results"]

    def test_replacement_updates_effective_state_without_rewriting_original(self):
        old = self.append("Timeout", "--kind", "decision", "--state", "active")["source_id"]
        original = self.log.read_bytes()
        new = self.append("Correction", "--kind", "decision", "--supersedes", old,
                          body="Use timeout of 300 ms.")["source_id"]
        self.assertTrue(self.log.read_bytes().startswith(original))
        for options in ((), ("--deep",)):
            current, = self.search("--state", "active", *options)
            self.assertEqual(current["source_id"], new)
            self.assertEqual(current["supersedes"], old)
            previous, = self.search("--state", "superseded", *options)
            self.assertEqual(previous["source_id"], old)
            self.assertEqual(previous["superseded_by"], new)
        historical, = self.search("--sort", "decision", "--state", "superseded")
        self.assertEqual(historical["source_id"], old)
        self.assertEqual([r["source_id"] for r in self.search("--sort", "decision")], [new])

    def test_missing_and_ambiguous_replacements_leave_the_log_unchanged(self):
        old = self.append("A")["source_id"]
        self.append("B", "--supersedes", old)
        original = self.log.read_bytes()
        for target in ("deadbeefdeadbeef", old):
            with self.subTest(target=target):
                self.append("C", "--supersedes", target, fail=True)
                self.assertEqual(self.log.read_bytes(), original)

    def test_replacement_must_update_index_and_target_a_current_entry(self):
        active = self.append("Current", "--state", "active")["source_id"]
        old = self.append("Retired", "--state", "superseded")["source_id"]
        for options in (("--supersedes", active, "--no-update"),
                        ("--supersedes", active, "--state", "rejected"),
                        ("--supersedes", old)):
            with self.subTest(options=options):
                original = self.log.read_bytes()
                self.append("Replacement", *options, fail=True)
                self.assertEqual(self.log.read_bytes(), original)

    def test_body_cannot_override_or_inject_lifecycle_metadata(self):
        old = self.append("Existing")["source_id"]
        for field in ("**State**: rejected", f"**Supersedes**: `{old}`"):
            with self.subTest(field=field):
                original = self.log.read_bytes()
                self.append("Replacement", "--state", "active",
                            body=f"{field}\n\nAnother record.", fail=True)
                self.assertEqual(self.log.read_bytes(), original)

    def test_fenced_state_and_supersession_examples_are_ordinary_content(self):
        old = self.append("Existing")["source_id"]
        self.append("Example", body=f"```md\n**State**: rejected\n**Supersedes**: `{old}`\n```")
        self.assertEqual(self.search("--state", "rejected"), [])
        self.assertEqual(self.search("--state", "superseded"), [])

    def test_decision_order_preserves_unknowns_and_skips_inactive_results(self):
        for i in range(5):
            self.append(f"Alpha timeout experiment {i}", "--kind", "experiment", "--no-update")
        self.append("First decision", "--kind", "decision", "--no-update")
        self.append("Latest correction", "--kind", "decision", "--no-update")
        self.append("Later trial", "--kind", "experiment", "--no-update")
        self.append("Postponed", "--kind", "decision", "--state", "deferred")
        rows = self.search("--sort", "decision", "--query", "Alpha timeout")
        self.assertEqual([r["title"] for r in rows[:2]], ["Latest correction", "First decision"])
        self.assertNotIn("Postponed", [r["title"] for r in rows])
        self.assertNotIn("state", rows[0])
        self.assertEqual(self.search("--state", "active"), [])
        self.assertEqual(self.search("--state", "deferred")[0]["title"], "Postponed")

    def test_compact_status_reads_only_indexed_counts(self):
        self.assertFalse(self.cli("status", "--compact")["indexed"])
        self.log.write_text("# Projects\n\n###### Pending\n\nReview this.\n", encoding="utf-8")
        self.cli("update")
        with patch.object(agent_cli, "build_review_items") as items, \
                patch.object(agent_cli, "locate_source_unit") as locate:
            summary = self.cli("status", "--compact")
            items.assert_not_called()
            locate.assert_not_called()
        self.assertTrue(summary["indexed"])
        self.assertEqual(summary["stats"]["source_units"], 1)
        self.assertEqual(summary["needs_review_count"], 1)
        self.assertNotIn("needs_review", summary)

    def test_dotfiles_survive_append_index_and_file_filter(self):
        self.append("Settings", "--files", "./.env,.github/workflows/ci.yml", "--no-update")
        self.append("Utility", "--files", "env_helper.py")
        text = self.log.read_text(encoding="utf-8")
        self.assertIn("`.env`", text)
        self.assertIn("`.github/workflows/ci.yml`", text)
        for flag, value in (("--query", ".env"), ("--file", ".env"),
                            ("--file", "./.github/workflows/ci.yml")):
            with self.subTest(flag=flag, value=value):
                row, = self.search(flag, value)
                self.assertEqual(row["title"], "Settings")

    def test_compact_entries_hint_uses_body_not_long_metadata(self):
        self.append("Policy", "--kind", "decision", "--state", "active",
                    "--files", "src/a_very_long_path_to_a_module_implementing_the_policy.py")
        context = self.cli("context", "--topic", self.topic, "--compact", "--mode", "entries")
        self.assertEqual(context["entries"][0]["hint"], "Set timeout to 200 ms.")

    def test_deep_search_uses_edited_title_and_kind_before_filtering(self):
        self.append("Provisional", "--kind", "experiment")
        original = self.log.read_text(encoding="utf-8")
        edited = original.replace("###### Provisional", "###### Settled").replace(
            "**Kind**: experiment", "**Kind**: decision")
        self.log.write_text(edited, encoding="utf-8")
        self.assertEqual(self.search("--deep", "--query", "Provisional"), [])
        self.assertEqual(self.search("--deep", "--kind", "experiment"), [])
        fresh, = self.search("--deep", "--query", "Settled", "--kind", "decision")
        self.assertEqual(fresh["title"], "Settled")
        self.assertEqual(fresh["match"], "title")


if __name__ == "__main__":
    unittest.main()
