"""Year-end drafts from synthetic journals, with and without monthly review."""

from datetime import datetime, timezone
import json
from unittest.mock import patch

import career_cases
import recording_queue as queue
from test_career_cases import MonthlyVault


class AnnualTests(MonthlyVault):
    def setUp(self):
        super().setUp()
        self.year_file = self.private / "annual/2024.json"

    def year(self, action="show", *args, year="2024", **kwargs):
        return self.cli("recap", action, "--period", year, *args, **kwargs)

    def confirm(self, sid, month, *args, revision=0, **fields):
        values = dict(my_role="Measured", outcome="Verified the build", credit_period=month, **fields)
        return self.year("review", "--id", sid, "--revision", str(revision), "--state", "confirmed",
                         "--stdin", *args, fields=values)

    def annotate(self, fields, revision=0, **kwargs):
        return self.year("annotate", "--revision", str(revision), "--stdin", fields=fields, **kwargs)

    def test_first_review_from_index_and_calendar_only(self):
        march = self.append("March result", "2024-03-03", "--kind", "verification")
        self.append("December result", "2024-12-31", "--kind", "release")
        self.append("Next year", "2025-01-01")
        self.append("Previous year", "2023-12-31")
        before = self.year()
        self.assertFalse(self.private.exists())
        report = before["annual"]
        self.assertEqual(len(report["months"]), 12)
        self.assertEqual(report["months"][0]["status"], "unknown")
        self.assertEqual(report["months"][1]["status"], "unreviewed")
        self.assertEqual(report["recorded_months"], 3)
        self.assertIn(march, report["representative_ids"])
        self.assertEqual(report["top_projects"], [dict(topic="Projects/Alpha", candidates=3)])
        self.assertEqual((report["credited_count"], report["statements"]), (0, []))
        self.assertEqual(before["record_count"], 3)
        self.assertTrue(self.year("refresh")["drafts"][0]["written"])
        self.assertEqual(self.year()["annual"], report)
        self.assertFalse((self.private / "monthly").exists())
        self.assertFalse((self.private / "quarterly").exists())
        self.assertNotIn("Next year", self.year_file.read_text(encoding="utf-8"))
        self.assertEqual(self.year("show", "--id", march)["entries"][0]["source_id"], march)
        self.assertFalse(self.year("show", "--project", "Projects/Other")["entries"])
        self.assertTrue(self.year(year="2023")["annual"]["change"])
        self.assertEqual(len(self.year(year="2022")["annual"]["unknown_months"]), 12)

    def test_no_results_is_explicit_and_expires_when_new_work_arrives(self):
        self.annotate(dict(no_results=["2024-02", "2024-03"]))
        self.assertEqual(self.year()["annual"]["months"][1]["status"], "no_results")
        self.annotate(dict(no_results=[]), code=1)
        self.append("Late evidence", "2024-02-20")
        data = self.year()["annual"]
        self.assertEqual(data["months"][1]["status"], "unreviewed")
        self.assertEqual(data["months"][2]["status"], "no_results")
        self.confirm(self.sid, "2024-02")
        self.annotate(dict(no_results=["2024-02"]), revision=1, code=1)
        self.assertEqual(self.year()["annual"]["months"][1]["status"], "credited")
        self.annotate(dict(no_results=["2023-01"]), revision=1, code=1)

    def test_changed_manual_sources_require_another_review_only_in_affected_month(self):
        item = dict(date="2024-04-22", source="Bench report", topic="Projects/Alpha/Testing")
        self.annotate(dict(no_results=["2024-04", "2024-05"]))
        self.annotate(dict(sources=[item]), revision=1)
        data = self.year()["annual"]
        self.assertEqual(data["months"][3]["status"], "unreviewed")
        self.assertEqual(data["no_result_months"], 1)
        self.annotate(dict(no_results=["2024-04", "2024-05"]), revision=2)
        self.assertEqual(self.year()["annual"]["no_result_months"], 2)

    def test_manual_references_are_scoped_labels_only(self):
        item = dict(date="2024-04-22", source="Bench report", topic="Projects/Alpha/Testing")
        self.year("refresh")
        self.annotate(dict(sources=[item, item]))
        self.assertFalse(self.year_file.exists())
        data = self.year()
        self.assertEqual(data["annual"]["manual_sources"], [item])
        self.assertEqual(data["annual"]["months"][3]["status"], "unreviewed")
        self.assertEqual(data["annual"]["manual_source_count"], 1)
        self.assertEqual(data["record_count"], 1)
        self.assertFalse(data["annual"]["credited_count"])
        for bad in (dict(source="https://example.com"), dict(content="Extra content"),
                    dict(date="2024-02-30"), dict(source="password=sample"), dict(date="2025-01-01"),
                    dict(topic="Knowledge/Architecture"), dict(topic="Projects/Unknown")):
            self.annotate(dict(sources=[dict(item, **bad)]), revision=1, code=1)
        self.assertNotIn(item["source"], json.dumps(self.year("show", "--project", "Projects/Other")))
        receipt = self.year("refresh")["drafts"][0]
        self.assertEqual(receipt["evidence_count"], data["annual"]["evidence_count"])
        self.cli("privacy", "exclude", "--topic", "Projects/Alpha")
        self.assertFalse(self.year_file.exists())
        self.assertNotIn(item["source"], json.dumps(self.year()))
        self.year("refresh")
        self.assertNotIn(item["source"], self.year_file.read_text(encoding="utf-8"))
        self.annotate(dict(sources=[]), revision=1)
        self.assertEqual(self.year()["annual"]["annotations_revision"], 2)

    def test_credit_once_after_cross_quarter_and_year_validation(self):
        april = self.append("Repeat", "2024-04-14", "--kind", "verification")
        later = self.append("Regression", "2025-01-01", "--kind", "verification")
        self.review(self.sid, 0, "confirmed", "--add-id", april, "--add-id", later,
                    fields=dict(credit_period="2024-02", my_role="Reviewed", outcome="Tested",
                                turning_point="Measured variance", decision="Changed fixture",
                                career_statement="Designed and checked fixture", verified_on="2025-01-01"))
        self.monthly("refresh")
        self.cli("recap", "refresh", "--period", "2024-Q1")
        self.year("refresh")
        before = self.year_file.read_bytes()
        report = self.year()
        self.assertEqual(report["portfolio"]["case_count"], 1)
        self.assertEqual(report["annual"]["evidence_count"], 3)
        self.assertEqual(report["annual"]["credited_count"], 1)
        statement, = report["annual"]["statements"]
        self.assertEqual(statement["turning_point"], "Measured variance")
        self.assertEqual(statement["sources"], [self.sid, april, later])
        self.assertFalse(self.year("refresh")["drafts"][0]["written"])
        self.assertEqual(before, self.year_file.read_bytes())
        next_year = self.year(year="2025")
        self.assertEqual(next_year["annual"]["credited_count"], 0)
        self.assertEqual(next_year["entries"][0]["change"], "updated")
        self.assertFalse(next_year["annual"]["statements"])
        self.year("refresh", year="2025")
        self.review(self.sid, 1, fields={"outcome": "Changed"})
        self.assertFalse(self.year_file.exists())
        self.assertFalse(self.year_file.with_name("2025.json").exists())
        self.assertEqual(self.year()["annual"]["credited_count"], 0)

    def test_matching_additive_metrics_only_and_reproducible_outputs(self):
        conditions = dict(unit="min", metric="Test runtime", aggregation="sum", conditions="Cold",
                          baseline="Manual", before="2.50", after="0.10")
        self.confirm(self.sid, "2024-02", **conditions)
        others = [dict(before="0.50", after="0.20"), dict(unit="s"), dict(baseline="Other"),
                  dict(conditions="Warm"), dict(aggregation=""), dict(after="unknown"), dict(metric="Startup"),
                  dict(sample_size="Other"), dict(exclusions="First day"), dict(unit="%"), dict(unit="%")]
        for i, override in enumerate(others, 1):
            sid = self.append("Measurement " + str(i), f"2024-04-{i:02d}")
            self.confirm(sid, "2024-04", **{**conditions, **override})
        self.year("refresh")
        first = self.year()["annual"]
        self.assertEqual(len(first["statements"]), 3)
        self.assertEqual(first["more"]["statements"], len(others) - 2)
        self.assertEqual(len(self.year("show", "--all")["annual"]["statements"]), len(others) + 1)
        self.assertFalse(self.year("show", "--id", self.sid)["annual"]["metrics"])
        self.assertFalse(self.year("show", "--project", "Projects/Other")["annual"]["statements"])
        metric, = first["metrics"]
        self.assertEqual((metric["before"], metric["after"], metric["unit"]), ("3.00", "0.30", "min"))
        self.assertEqual(len(metric["case_ids"]), 2)
        self.cli("update")
        self.assertFalse(self.year("refresh")["drafts"][0]["written"])
        self.assertEqual(first, self.year()["annual"])
        self.year("review", "--id", self.sid, "--revision", "1", "--stdin", fields={"aggregation": "scale"}, code=1)

    def test_changed_corrected_and_hidden_sources_invalidate_claims(self):
        self.confirm(self.sid, "2024-02", career_statement="Original result")
        source = next((self.root / "Daily_Logs").rglob("*.md"))
        text = source.read_text(encoding="utf-8")
        source.write_text(text.replace("Sample result.", "Changed result."), encoding="utf-8")
        self.cli("update")
        item = self.year()
        self.assertFalse(item["annual"]["statements"])
        self.assertEqual(item["entries"][0]["change"], "needs_review")
        corrected = self.append("Correction", "2025-01-02", "--supersedes", self.sid)
        data = self.year()
        self.assertNotIn("Original result", json.dumps(data))
        self.assertEqual(data["annual"]["corrections"][0]["superseded_by"], corrected)
        self.cli("privacy", "exclude", "--id", corrected)
        self.assertFalse(self.year()["annual"]["corrections"])
        self.assertNotIn("Original result", json.dumps(self.year()))

    def test_future_and_pending_periods_and_draft_safety(self):
        queue.reserve(self.root, "pending", {"raw_category_path": "Projects/Alpha/Testing",
                      "date_str": "2024-02-21", "content": "Pending work"}, "2024-02-21")
        with queue.transaction(self.root) as db:
            batch = career_cases.Monthly(self.root, self.index, db, now=datetime(2024, 2, 27, tzinfo=timezone.utc))
            result = batch.annual("2024")
        self.assertEqual(result["record_count"], 0)
        self.assertEqual(result["annual"]["months"][1]["status"], "pending")
        self.assertEqual(result["annual"]["months"][2]["status"], "future")
        self.year("refresh")
        saved = self.year_file.read_bytes()
        self.append("New work")
        with patch("atomic_io.os.replace", side_effect=OSError):
            self.year("refresh", code=1)
        self.assertEqual(saved, self.year_file.read_bytes())
        self.year_file.write_text('{"edited":true}', encoding="utf-8")
        self.year("refresh", code=1)
        self.assertEqual(self.year_file.read_text(), '{"edited":true}')
