"""Offline tests with synthetic work history in a disposable vault."""

import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import agent_cli
import review_ops
from atomic_io import write_generated_text
from retrieval import Query, source_window
from test_agent_cli import RULES, inprocess_classifier


class RetrievalTests(unittest.TestCase):
    def setUp(self):
        vault = tempfile.TemporaryDirectory()
        self.addCleanup(vault.cleanup)
        self.root = Path(vault.name)
        self.day = self.root / "Daily_Logs" / "2025-02" / "2025-02-01.md"
        self.day.parent.mkdir(parents=True)
        (self.root / "scripts").mkdir()
        (self.root / "Classification_Rules.md").write_text(RULES, encoding="utf-8")
        runner = patch.object(agent_cli, "run_production_classifier", side_effect=inprocess_classifier)
        self.rebuild = runner.start()
        self.addCleanup(runner.stop)
        entries = [
            ("배포설정 cache", 'A "quote" 😀\n' * 400 + "targetphrase final", "lib/bootstrap.py"),
            ("Later change", "배포 설정 cache warmup", "lib/cache.py"),
            ("Title", "The module references cache.", "lib/tool.py"),
        ] + [(f"Sample {i}", "Unrelated detail", f"lib/{i}.py") for i in range(7)]
        for title, body, path in entries:
            self.call("append", "--json", "--path", "Projects/Alpha/Testing", "--title", title,
                      "--content", body, "--files", path, "--no-update",
                      "--log-file", "2025-02/2025-02-01.md")
        self.call("update", "--json")
        self.rebuild.reset_mock()

    def call(self, *args, fail=False):
        output = io.StringIO()
        with redirect_stdout(output):
            rc = agent_cli.main(["--vault-dir", str(self.root), *args])
        raw = output.getvalue().strip()
        self.assertEqual(rc != 0, fail, raw[:150])
        if "--max-chars" in args:
            self.assertLessEqual(len(raw), int(args[args.index("--max-chars") + 1]))
        elif "--compact" in args:
            self.assertLessEqual(len(raw), 1200)
        return json.loads(raw)

    def test_relevance_spacing_and_latest_override(self):
        query = ("search", "--compact", "--query", "배포설정")
        hits = self.call(*query)
        self.assertEqual(hits["total_matches"], 2)
        self.assertEqual(hits["results"][0]["match"], "title")
        self.assertEqual(self.call(*query, "--sort", "latest")["results"][0]["title"], "Later change")
        legacy = self.call("search", "--json", "--query", "배포설정")
        self.assertEqual(legacy["total_matches"], 1)
        alias = self.call("search", "--compact", "-q", "storage", "--alias", "storage=cache")
        self.assertEqual(alias["results"][0]["title"], "배포설정 cache")
        self.assertEqual(self.call("search", "--compact", "-q", "storage")["total_matches"], 0)
        self.call("search", "--compact", "--alias", "bad", fail=True)

    def test_file_and_topic_ranking_and_match_excerpt(self):
        hits = self.call("search", "--compact", "--file", "cache.py")
        self.assertEqual(hits["results"][0]["match"], "file")
        hits = self.call("search", "--compact", "-q", "targetphrase")
        self.assertIn("targetphrase", hits["results"][0]["hint"])
        with patch.object(agent_cli, "_find_review_path_for_category") as find:
            hits = self.call("search", "--compact", "-q", "Testing")
            find.assert_not_called()
            self.assertEqual(hits["results"][0]["match"], "topic")
            self.assertEqual(hits["returned_entries"], 5)
        with patch.object(agent_cli, "_find_review_path_for_category", return_value=None) as find:
            self.call("search", "--json", "-q", "Testing")
            self.assertEqual(find.call_count, 1)

    def test_pages_advance_or_report_an_error(self):
        for args, field in [
            (("search", "--compact"), "results"),
            (("context", "--compact", "--topic", "Projects/Alpha"), "entries"),
            (("search", "--json"), "results"),
            (("context", "--json", "--topic", "Projects/Alpha", "--mode", "review"), "entries"),
        ]:
            ids = []
            for _ in range(10):
                result = self.call(*args, "--max-chars", "500", "--offset", str(len(ids)))
                self.assertGreater(result["returned_entries"], 0)
                ids.extend(r["source_id"] for r in result[field])
                if not result["has_more"]:
                    self.assertIsNone(result["next_offset"])
                    break
                self.assertEqual(result["next_offset"], len(ids))
            self.assertEqual(len(ids), 10)
            self.assertEqual(len(set(ids)), 10)
        for size in ("1", "20", "100"):
            self.call("search", "--compact", "--max-chars", size, fail=True)
        self.call("search", "--compact", "--limit", "0", fail=True)
        self.call("search", "--compact", "--offset", "-1", fail=True)
        self.call("search", "--compact", "--max-entry-chars", "-1", fail=True)

    def test_lazy_context_and_shared_parse(self):
        context = ("context", "--compact", "--topic", "Projects/Alpha")
        with patch.object(agent_cli, "locate_source_unit", wraps=agent_cli.locate_source_unit) as locate:
            self.assertEqual(self.call(*context)["mode"], "index")
            locate.assert_not_called()
            self.call(*context, "--mode", "entries", "--offset", "6", "--limit", "1")
            self.assertEqual(locate.call_count, 1)
        parse = review_ops.parse_markdown_into_units
        with patch.object(review_ops, "parse_markdown_into_units", wraps=parse) as reader:
            self.call(*context, "--mode", "entries")
            self.assertEqual(reader.call_count, 1)
            self.call("search", "--compact", "--deep", "-q", "targetphrase")
            self.assertEqual(reader.call_count, 2)

    def test_unavailable_source_does_not_look_like_an_empty_success(self):
        self.day.unlink()
        error = self.call("context", "--compact", "--topic", "Projects", "--mode", "entries", fail=True)
        self.assertEqual(error["status"], "error")
        self.call("search", "--compact", "-q", "targetphrase", fail=True)
        self.assertEqual(self.call("context", "--compact", "--topic", "Projects")["total_entries"], 10)

    def test_source_page_and_literal_window(self):
        hit = self.call("search", "--compact", "--file", "bootstrap.py")["results"][0]
        args = ("source", "--id", hit["source_id"])
        full = self.call(*args, "--json")["content"]
        for fmt in ("--compact", "--json"):
            page = self.call(*args, fmt, "--max-chars", "500", "--around", "TARGETPHRASE")
            self.assertIn("targetphrase", page["content"])
            self.assertEqual(page["hit"], full.index("targetphrase"))
            self.assertNotIn("search_text", page)
            self.assertNotIn("generated_paths", page)
        self.call(*args, "--compact", "--around", "nonexistent", fail=True)
        self.call(*args, "--compact", "--offset", str(len(full) + 1), fail=True)
        text = ""
        while True:
            page = self.call(*args, "--compact", "--offset", str(len(text)), "--max-chars", "650")
            self.assertEqual(page["start"], len(text))
            text += page["content"]
            if page["next_offset"] is None:
                break
            self.assertTrue(page["content"])
            self.assertEqual(page["next_offset"], len(text))
        self.assertEqual(text, full)

    def test_monthly_rule_rebuild_and_leaf_discovery(self):
        path = "Projects/Alpha/Extra"
        response = self.call("rule-add", "--json", "--path", path)
        self.assertTrue(response["rebuilt"])
        self.rebuild.assert_called_once()
        topics = self.call("rules", "--compact", "-q", "alpha extra")
        self.assertEqual(topics["categories"], [{"path": path}])
        skipped = self.call("rule-add", "--json", "--path", path, "--no-update")
        self.assertFalse(skipped["rebuilt"])
        self.rebuild.assert_called_once()
        self.rebuild.side_effect = None
        self.rebuild.return_value = {"ok": False}
        error = self.call("rule-add", "--json", "--path", path, fail=True)
        self.assertEqual(error["status"], "error")


class UnitTests(unittest.TestCase):
    def test_unchanged_generated_bytes_are_not_replaced(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "generated.md"
            write_generated_text(path, "line\n")
            with patch("atomic_io.os.replace", wraps=os.replace) as replace:
                write_generated_text(path, "line\n")
                replace.assert_not_called()
                write_generated_text(path, "line")
                replace.assert_called_once()
                self.assertEqual(path.read_bytes(), b"line")

    def test_word_matches_do_not_cross_files(self):
        meta = dict(kind=None, commit=None, agent=None, session=None,
                    files=["one", "two"], search_text="")
        self.assertIsNone(Query("onetwo").match("", [], meta))

    def test_source_window_rejects_a_budget_too_small_for_the_hit(self):
        with self.assertRaises(ValueError):
            source_window("id", {"source_path": "example.md"}, "x" * 500, 300, around="x" * 250)
