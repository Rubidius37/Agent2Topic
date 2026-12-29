"""Regression tests for permanent IDs, isolated from the user's workspace."""

import io
import json
from contextlib import redirect_stdout
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from test_agent_cli import RULES, agent_cli, hierarchical_classifier as classifier
import review_ops


HEADINGS = "# Projects\n## Alpha\n### Testing\n"
FIRST = "###### First\nFirst body\n"
SECOND = "###### Second\nSecond body\n"


class IdentitySafetyTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.day = self.root / "Daily_Logs" / "2025-06-15.md"
        self.day.parent.mkdir()
        self.day.write_text(HEADINGS + FIRST + SECOND, encoding="utf-8")
        self.rules = self.root / "Classification_Rules.md"
        self.rules.write_text(RULES, encoding="utf-8")
        self.metadata = self.root / "scripts" / "organizer_metadata.json"
        self.args = ["--vault-dir", str(self.root), "--production", "--output-dir", "Subject",
                     "--review-dir", "Topic_Reviews", "--metadata-file", "organizer_metadata.json"]

    def update(self, *options):
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = classifier.main([*self.args, *options])
        self.assertEqual(code, 0, buf.getvalue())
        entries = json.loads(self.metadata.read_text(encoding="utf-8"))["entries"]
        return {entry["source_heading"]: sid for sid, entry in entries.items()}

    def call(self, *args, fail=False):
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = agent_cli.main(["--vault-dir", str(self.root), *args, "--json"])
        self.assertEqual(code != 0, fail, buf.getvalue()[:300])
        result = json.loads(buf.getvalue())
        self.assertEqual(result["status"], "error" if fail else "ok")
        return result

    def test_removed_entry_cannot_read_or_reclassify_the_next_one(self):
        old = self.update()
        original = self.day.read_text(encoding="utf-8")
        self.day.write_text(HEADINGS + original[original.index("###### Second"):], encoding="utf-8")
        before = self.day.read_bytes()
        self.call("source", "--id", old["First"], fail=True)
        self.call("classify", "--source-id", old["First"], "--path", "Knowledge/Architecture", fail=True)
        self.assertEqual(before, self.day.read_bytes())
        self.assertIn("Second body", self.call("source", "--id", old["Second"])["content"])

    def test_deletion_followed_by_update_and_replacement_does_not_recycle_id(self):
        old = self.update()
        first = self.day.read_text(encoding="utf-8").split("###### Second")[0]
        self.day.write_text(first, encoding="utf-8")
        self.assertEqual(self.update(), {"First": old["First"]})
        self.day.write_text(first + "###### Second\nDifferent evidence\n", encoding="utf-8")
        new = self.update()
        self.assertNotIn(old["Second"], new.values())
        self.assertEqual(new["First"], old["First"])
        self.call("source", "--id", old["Second"], fail=True)

    def test_inserting_in_the_middle_reserves_later_ids(self):
        old = self.update()
        original = self.day.read_text(encoding="utf-8")
        self.day.write_text(original.replace("###### Second", "###### New\nAdded\n###### Second"),
                            encoding="utf-8")
        with patch.object(classifier.secrets, "token_hex", side_effect=[old["Second"], "12345678abcdef01"]):
            new = self.update()
        self.assertEqual(new, {**old, "New": "12345678abcdef01"})
        self.assertEqual(self.update(), new)

    def test_marker_in_a_quote_or_code_sample_is_not_an_owner(self):
        self.day.write_text(HEADINGS + FIRST + "x" * 4400 + "\n" + SECOND, encoding="utf-8")
        ids = self.update()
        marker = classifier.source_id_comment(ids["First"])
        example = f"> {marker}\n\n~~~markdown\n{marker}\n~~~\n"
        with self.day.open("a", encoding="utf-8") as f:
            f.write(example)
        self.assertEqual(self.update(), ids)
        self.assertIn("First body", self.call("source", "--id", ids["First"])["content"])
        self.assertEqual(self.call("search", "--compact", "-q", "unmatched")["total_matches"], 0)
        self.assertEqual(review_ops.clean_source_preview(marker + "\n" + example), example.strip())

    def test_stale_markerless_content_is_not_a_fallback(self):
        ids = self.update("--no-persist-source-ids")
        self.assertIn("First body", self.call("source", "--id", ids["First"])["content"])
        self.day.write_text(HEADINGS + FIRST.replace("First body", "Replacement") + SECOND,
                            encoding="utf-8")
        self.call("source", "--id", ids["First"], fail=True)
        new = self.update("--no-persist-source-ids")
        self.assertNotEqual(new["First"], ids["First"])
        self.assertEqual(new["Second"], ids["Second"])
        self.assertEqual(new, self.update("--no-persist-source-ids"))

    def test_legacy_heading_migration_does_not_reactivate_for_current_schema(self):
        legacy_id = "faaa23456789bcde"
        legacy = {"schema_version": 4, "entries": {legacy_id: {
            "source_path": "Daily_Logs/2025-06-15.md", "source_heading": "First",
        }}}
        self.metadata.parent.mkdir()
        self.metadata.write_text(json.dumps(legacy), encoding="utf-8")
        self.assertEqual(self.update()["First"], legacy_id)
        self.day.write_text(HEADINGS + FIRST + SECOND, encoding="utf-8")
        self.assertNotEqual(self.update()["First"], legacy_id)

    def test_duplicate_marker_is_rejected_before_refresh(self):
        ids = self.update()
        with self.day.open("a", encoding="utf-8") as f:
            f.write(classifier.source_id_comment(ids["First"]) + "\n")
        self.call("source", "--id", ids["First"], fail=True)
        self.call("source", "--id", ids["Second"], fail=True)

    def test_empty_event_does_not_give_its_marker_to_next_event(self):
        marker = classifier.source_id_comment("aaabbbcc")
        self.day.write_text(HEADINGS + "###### First\n" + marker + "\n" + SECOND, encoding="utf-8")
        self.assertNotEqual(self.update()["Second"], "aaabbbcc")

    def test_dry_run_rebuild_is_rejected_without_writing_any_files(self):
        self.day.write_text(HEADINGS + FIRST + classifier.source_id_comment("ab12cd34"), encoding="utf-8")

        def snapshot():
            return {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}

        before = snapshot()
        with redirect_stdout(io.StringIO()):
            self.assertNotEqual(classifier.main([*self.args, "--dry-run", "--rebuild-source-ids"]), 0)
            self.assertEqual(classifier.main([*self.args, "--dry-run"]), 0)
        self.assertEqual(before, snapshot())

    def test_status_only_parses_each_file_once(self):
        self.day.write_text("# Projects\n" + FIRST + SECOND, encoding="utf-8")
        self.update()
        with patch.object(review_ops, "parse_markdown_into_units",
                          wraps=review_ops.parse_markdown_into_units) as parse:
            self.assertEqual(self.call("status")["needs_review_count"], 2)
        self.assertEqual(parse.call_count, 1)


if __name__ == "__main__":
    unittest.main()
