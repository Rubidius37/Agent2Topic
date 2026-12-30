"""CLI preview, entry boundaries, and incremental/full output parity."""

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from test_agent_cli import RULES, agent_cli


class UpdateTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.rules = self.root / "Classification_Rules.md"
        self.rules.write_text(RULES, encoding="utf-8")
        self.log = self.root / "Daily_Logs" / "2025-01-02.md"
        self.log.parent.mkdir()
        self.index = self.root / "scripts" / "organizer_metadata.json"

    def cli(self, *args, fail=False, vault=None):
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = agent_cli.main(["--vault-dir", str(vault or self.root), *args, "--json"])
        self.assertEqual(rc != 0, fail, buf.getvalue()[:400])
        return json.loads(buf.getvalue())

    def append(self, name, *options, text="example", fail=False):
        return self.cli("append", "--date", self.log.stem, "--title", name, "--content", text,
                        "--path", "Projects/Alpha/Testing", *options, fail=fail)

    def snapshot(self):
        return {p.relative_to(self.root): p.read_bytes() for p in self.root.rglob("*") if p.is_file()}

    def test_preview_stats_are_current_without_creating_or_changing_files(self):
        missing = self.root / "uninitialized"
        self.cli("update", "--dry-run", vault=missing, fail=True)
        self.assertFalse(missing.exists())
        self.append("First")
        self.append("Second", "--no-update")
        before = self.snapshot()
        self.cli("update", "--dry-run", "--rebuild-ids", fail=True)
        result = self.cli("update", "--dry-run")
        self.assertEqual(result["stats"]["source_units"], 2)
        self.assertEqual(json.loads(self.index.read_bytes())["stats"]["source_units"], 1)
        self.assertEqual(before, self.snapshot())

    def test_reject_open_fences_and_embedded_real_markers(self):
        self.append("First")
        original = self.log.read_bytes()
        for text in ("~~~python\nexample", "<!-- research-notes-source-id: 12345678 -->\ntest"):
            self.append("Bad", text=text, fail=True)
            self.assertEqual(self.log.read_bytes(), original)
        self.log.write_bytes(original + b"\n~~~md\nexample\n")
        before = self.log.read_bytes()
        self.append("Next", fail=True)
        self.assertEqual(self.log.read_bytes(), before)

    def test_incremental_matches_full_after_edits_and_invalidates_changed_rules(self):
        first = self.append("First", "--files", ".env")
        second = self.append("Second", "--no-update", text="body 2")
        self.assertNotEqual(first["source_id"], second["source_id"])
        self.assertIn(second["source_id"], self.log.read_text(encoding="utf-8"))
        result = self.cli("update", "--incremental")
        self.assertIn("Reused classifications: 1", result["output"])
        self.log.write_text(self.log.read_text(encoding="utf-8").replace("body 2", "new body"), encoding="utf-8")
        self.assertIn("Reused classifications: 1", self.cli("update", "--incremental")["output"])
        expected = json.loads(self.index.read_bytes())["entries"]
        documents = {p: b for p, b in self.snapshot().items() if p.parts[0] in ("Subject", "Topic_Reviews")}
        self.assertEqual(expected[second["source_id"]]["search_text"], "new body")
        self.cli("update")
        self.assertEqual(expected, json.loads(self.index.read_bytes())["entries"])
        self.assertEqual(documents, {p: b for p, b in self.snapshot().items()
                                     if p.parts[0] in ("Subject", "Topic_Reviews")})
        self.rules.write_text(RULES.replace("alpha plan", "new body"), encoding="utf-8")
        self.assertIn("Reused classifications: 0", self.cli("update", "--incremental")["output"])

    def test_grouped_entries_keep_order_across_reindex_and_id_rebuild(self):
        self.append("First")
        self.cli("append", "--date", self.log.stem, "--title", "Middle", "--content", "example",
                 "--path", "Projects/Alpha/Planning")
        self.append("Last")
        content = self.log.read_text(encoding="utf-8")
        self.assertLess(content.index("###### Last"), content.index("###### Middle"))
        self.index.unlink()
        for args in ((), ("--rebuild-ids",), ("--incremental",)):
            self.cli("update", *args)
            latest = self.cli("search", "--sort", "latest", "--deep")["results"]
            self.assertEqual([e["title"] for e in latest], ["Last", "Middle", "First"])

    def test_rebuild_cannot_break_links_even_if_index_is_missing(self):
        old = self.append("Original", "--state", "active")["source_id"]
        new = self.append("Correction", "--supersedes", old)["source_id"]
        for fmt in ((), ("--compact",)):
            source = self.cli("source", "--id", old, *fmt)
            self.assertEqual(source["superseded_by"], new)
            self.assertEqual(source["state"], "superseded")
        self.index.unlink()
        original = self.log.read_bytes()
        self.assertIn("supersession", self.cli("update", "--rebuild-ids", fail=True)["output"])
        self.assertEqual(self.log.read_bytes(), original)
