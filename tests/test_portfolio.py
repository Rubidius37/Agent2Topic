"""Quarterly portfolios use synthetic records, no personal vault or scheduled task."""

import json
from unittest.mock import patch

import career_cases
from test_career_cases import MonthlyVault


class PortfolioTests(MonthlyVault):
    def setUp(self):
        super().setUp()
        self.april = self.append("Stabilized build", "2024-04-02", "--kind", "implementation")
        self.june = [self.append(f"Check {i}", f"2024-06-0{i}", "--kind", "verification")
                     for i in range(1, 5)]
        self.draft = self.private / "quarterly/2024-Q2.json"
        self.case = self.private / "cases/2024-04" / (self.april + ".json")
        self.fields = dict(my_role="Designed checks", outcome="Observed stable builds", problem="Flaky build",
                           constraints="Offline", decision="Repeat tests", action="Ran fixture",
                           before="four", after="zero", limitations="One runner", evidence="Local report",
                           verification="Tested", credit_period="2024-04", verified_on="2024-06-04")

    def quarter(self, action="show", *args, label="2024-Q2", **kwargs):
        return self.cli("recap", action, "--period", label, *args, **kwargs)

    def link(self):
        args = [x for sid in self.june for x in ("--add-id", sid)]
        self.quarter("review", "--id", self.april, "--revision", "0", "--state", "confirmed",
                     "--stdin", *args, fields=self.fields)

    def test_one_case_with_five_sources_and_role_specific_views(self):
        self.assertFalse(self.quarter()["saved"])
        self.assertFalse(self.private.exists())
        self.link()
        summary = self.quarter("refresh")["drafts"][0]
        self.assertEqual((summary["case_count"], summary["evidence_count"], summary["credited_count"]), (1, 5, 1))
        self.assertFalse((self.private / "monthly").exists())
        before = self.draft.read_bytes()
        self.assertFalse(self.quarter("refresh")["drafts"][0]["written"])
        self.assertEqual(before, self.draft.read_bytes())
        data = self.quarter("show", "--all")
        self.assertEqual(data["candidate_count"], 5)
        self.assertEqual(data["highlight_count"], 1)
        self.assertEqual(data["portfolio"]["case_count"], 1)
        entry, = data["entries"]
        self.assertEqual(entry["confirmed_outcome"], self.fields["outcome"])
        self.assertEqual(entry["sources"], [self.april, *self.june])
        self.assertEqual([x["section"] for x in entry["document"]][:4],
                         ["problem", "constraints", "decision", "action"])
        view = self.quarter("show", "--id", self.april, "--focus", "validation")["entries"][0]
        self.assertEqual(view["document"][0]["section"], "before")
        self.assertEqual(entry["sources"], view["sources"])
        self.assertEqual(self.draft.read_bytes(), before)
        self.assertNotIn("deployed", str(view).lower())
        self.assertNotIn("third party", str(view).lower())

    def test_prior_credit_and_verification_change_never_count_twice(self):
        self.link()
        self.quarter("refresh")
        july = self.append("New check", "2024-07-10", "--kind", "verification")
        self.quarter("review", "--id", self.april, "--revision", "1", "--state", "confirmed", "--add-id",
                     july, "--stdin", fields={"verification": "Repeated", "verified_on": "2024-07-10"})
        self.assertFalse(self.draft.exists())
        data = self.quarter(label="2024-Q3")
        case, = data["entries"]
        self.assertEqual(data["portfolio"]["credited_count"], 0)
        self.assertEqual(case["credit_quarter"], "2024-Q2")
        self.assertEqual(case["change"], "verification_changed")
        self.assertEqual(case["previous_verification"], "Tested")
        self.assertEqual(case["new_evidence"], [july])
        self.assertEqual(self.quarter()["portfolio"]["credited_count"], 1)
        self.quarter("review", "--id", self.april, "--revision", "2",
                     "--stdin", label="2024-Q3", fields={"outcome": "Proposed correction"})
        item = self.quarter(label="2024-Q3")["entries"][0]
        self.assertEqual(item["previous_outcome"], self.fields["outcome"])
        self.assertIsNone(item["confirmed_outcome"])
        self.assertEqual(item["fields"]["outcome"], "Proposed correction")

    def test_split_preserves_history_and_overlapping_credit_is_rejected(self):
        self.link()
        other = self.june[-1]
        self.quarter("review", "--id", other, "--revision", "0", code=1)
        self.quarter("review", "--id", self.april, "--revision", "1", "--remove-id", other)
        self.quarter("review", "--id", other, "--revision", "0", "--state", "confirmed",
                     "--stdin", fields={"my_role": "Test", "outcome": "Observed"})
        old = json.loads(self.case.read_bytes())
        self.assertEqual(old["history"][0]["fields"], self.fields)
        self.assertIn(other, old["history"][0]["sources"])
        self.assertNotIn(other, old["sources"])
        data = self.quarter()["portfolio"]
        self.assertEqual((data["case_count"], data["evidence_count"], data["credited_count"]), (2, 5, 0))
        self.assertEqual(data["unassigned_count"], 1)
        self.quarter("review", "--id", self.april, "--revision", "1", code=1)
        self.quarter("review", "--id", self.april, "--revision", "2", "--remove-id", self.april, code=1)

    def test_edited_document_is_preserved_and_draft_failure_is_recoverable(self):
        self.link()
        self.quarter("refresh")
        author = self.case.read_bytes()
        saved = self.draft.read_bytes()
        self.append("Late fix", "2024-05-01")
        self.assertTrue(self.quarter()["changed"])
        with patch("atomic_io.os.replace", side_effect=OSError):
            self.quarter("refresh", code=1)
        self.assertEqual(self.draft.read_bytes(), saved)
        self.assertTrue(self.quarter("refresh")["drafts"][0]["written"])
        self.draft.write_text('{"custom":"Hand-edited"}', encoding="utf-8")
        self.quarter("refresh", code=1)
        self.assertEqual(self.draft.read_text(), '{"custom":"Hand-edited"}')
        self.assertEqual(self.case.read_bytes(), author)

    def test_evidence_recheck_then_exclusion_removes_prose_and_cached_draft(self):
        self.link()
        self.quarter("refresh")
        path = next((self.root / "Daily_Logs").rglob("2024-06-01.md"))
        path.write_text(path.read_text(encoding="utf-8").replace("Sample result.", "Different."), encoding="utf-8")
        self.cli("update")
        data = self.quarter()
        self.assertEqual(data["portfolio"]["credited_count"], 0)
        self.assertEqual(data["entries"][0]["change"], "needs_review")
        self.assertEqual(data["entries"][0]["changed_sources"], [self.june[0]])
        self.cli("privacy", "exclude", "--id", self.june[0])
        self.assertFalse(self.draft.exists())
        self.quarter("refresh")
        for text in [self.draft.read_text(encoding="utf-8"), json.dumps(self.quarter()),
                     json.dumps(career_cases.show(self.root, self.index, "2024-Q2", all_rows=True, viewer=True))]:
            self.assertNotIn(self.june[0], text)
            self.assertNotIn(self.fields["outcome"], text)
        self.assertTrue(self.case.exists())

    def test_quarter_only_candidates_and_superseded_evidence(self):
        self.link()
        new = self.append("Correction", "2024-07-01", "--supersedes", self.june[0])
        self.assertNotIn(self.fields["outcome"], json.dumps(self.quarter()))
        self.assertEqual(self.quarter()["portfolio"]["credited_count"], 0)
        self.assertEqual(self.quarter(label="2023-Q4")["portfolio"]["case_count"], 0)
        self.quarter("review", "--id", self.sid, "--revision", "0", code=1)
        self.quarter("show", label="2024-Q0", code=1)
        self.quarter("review", "--id", self.april, "--revision", "1", "--remove-id", self.june[0],
                     "--add-id", new)
        case = self.quarter()["entries"][0]
        self.assertEqual(case["case_id"], self.april)
        self.assertIn(new, case["sources"])
        self.assertNotIn(self.june[0], case["sources"])
        self.assertEqual(case["review_state"], "draft")
        self.assertIn(self.june[0], json.loads(self.case.read_bytes())["history"][0]["sources"])

    def test_hidden_source_cannot_be_detached_to_restore_hidden_prose(self):
        self.link()
        self.cli("privacy", "exclude", "--id", self.june[0])
        self.quarter("review", "--id", self.april, "--revision", "1", "--remove-id", self.june[0], code=1)
        self.assertNotIn(self.fields["outcome"], json.dumps(self.quarter()))

    def test_excluding_a_linked_record_invalidates_prior_and_later_quarter(self):
        self.link()
        new = self.append("Later verification", "2024-07-09")
        self.quarter("review", "--id", self.april, "--revision", "1", "--add-id", new)
        self.quarter("refresh")
        self.quarter("refresh", label="2024-Q3")
        self.quarter("review", "--id", self.june[1], "--revision", "0", "--state", "excluded")
        self.assertFalse(self.draft.exists())
        self.assertFalse(self.draft.with_name("2024-Q3.json").exists())
        self.assertNotIn(self.fields["outcome"], json.dumps(self.quarter(label="2024-Q3")))
