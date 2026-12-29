"""Exact value and unit constraints for searches with synthetic measurements."""

import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import agent_cli
from document_utils import SEARCH_TEXT_INDEX_LIMIT
from retrieval import Query
from test_agent_cli import RULES, inprocess_classifier


def find(query, text, heading=""):
    meta = dict(files=[], kind=None, commit=None, agent=None, session=None, search_text=text)
    return query.match(heading, [("Projects", "Alpha")], meta)


class QuantityTests(unittest.TestCase):
    def test_match_number_and_unit_without_fractional_or_signed_substrings(self):
        query = Query(None, quantity="42 pF")
        for text in ("42pF", "C = 42.00 pF", "42.0\u00a0pF임", "4.2e1 pF", "+42\tpF"):
            with self.subTest(text=text):
                self.assertEqual(find(query, text), (4, "text"))
        for text in ("142pF", "0.42 pF", "-42pF", "−42pF", "1,042pF", "1e-42 pF",
                     "42.001 pF", "42pF2", "42pF/s", "42pf", "42PF", "42pFextra", "42 pF²"):
            with self.subTest(text=text):
                self.assertIsNone(find(query, text))
        self.assertTrue(find(Query("", quantity="-42pF"), "−42.0 pF"))

    def test_case_sensitive_units_and_micro_prefix_variants(self):
        for expected, text in (("1.5 µH", "1.50μH"), ("1uF", "1 µF"), ("47 kΩ", "47 kΩ"),
                               ("25 °C", "25°C"), ("50%", "50 %"), ("6 V/µs", "6.0V/us")):
            with self.subTest(quantity=expected):
                self.assertTrue(find(Query(None, quantity=expected), text))
        self.assertIsNone(find(Query("", quantity="1 mHz"), "1 MHz"))
        self.assertIsNone(find(Query("", quantity="1.0 mV"), "1.00000000000000001 mV"))

    def test_text_terms_and_quantity_can_match_different_fields(self):
        query = Query("Alpha sample", quantity="42pF")
        text = "sample 142pF " + ("extra " * 32) + "42.0 pF" + (" detail" * 26)
        self.assertIsNotNone(find(query, text))
        self.assertIn("42.0 pF", query.excerpt(text, 42))
        self.assertEqual(find(query, "42pF", "sample")[1], "title+text+topic")
        self.assertIsNone(find(query, "42pF"))
        self.assertIsNone(find(query, "142pF", "sample"))

    def test_invalid_quantity_is_rejected(self):
        for invalid in ("", "42", "pF", "42 pF or 79 pF", "1.2.3 V"):
            with self.subTest(quantity=invalid), self.assertRaisesRegex(ValueError, "--quantity"):
                Query("", quantity=invalid)

    def test_search_confirms_unit_boundary_and_finds_hit_beyond_index(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(
            agent_cli, "run_production_classifier", side_effect=inprocess_classifier
        ):
            root = Path(folder)
            (root / "Classification_Rules.md").write_text(RULES, encoding="utf-8")
            daily = root / "Daily_Logs"
            daily.mkdir()
            edge = ("x" * (SEARCH_TEXT_INDEX_LIMIT - len(" 42 pF"))) + " 42 pF"
            (daily / "2025-01-01.md").write_text(
                f"# Projects\n## Alpha\n### Testing\n###### Other\n{edge}/s\n"
                f"###### Target\n{'x' * SEARCH_TEXT_INDEX_LIMIT} 42.0 pF found\n",
                encoding="utf-8",
            )
            common = ["--vault-dir", folder]
            with redirect_stdout(io.StringIO()):
                self.assertEqual(agent_cli.main([*common, "update", "--json"]), 0)
            out = io.StringIO()
            with redirect_stdout(out):
                code = agent_cli.main([*common, "search", "--compact", "--quantity", "42pF"])
            self.assertEqual(code, 0, out.getvalue())
            result = json.loads(out.getvalue())
            self.assertEqual(result["total_matches"], 1)
            self.assertEqual(result["results"][0]["title"], "Target")
            self.assertIn("42.0 pF", result["results"][0]["hint"])
