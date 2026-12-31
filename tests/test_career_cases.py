"""Exercise the CLI against real, disposable journals and the local viewer."""

from contextlib import redirect_stdout
from http.server import ThreadingHTTPServer
import io
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import urlopen

from test_agent_cli import RULES, agent_cli, inprocess_classifier
import career_cases
import recap_highlights
import recording_queue
import workspace_viewer


class HighlightTests(unittest.TestCase):
    def test_legacy_result_signals_and_plain_notes(self):
        body = "**목적**:\n- Test parser.\n**검증:**\n- Results match."
        self.assertEqual(recap_highlights.evidence_line(body), ("Results match.", True))
        self.assertEqual(recap_highlights.evidence_line("**Notes**\n- Summary."), ("Summary.", False))
        self.assertEqual(recap_highlights.evidence_line("- **결과:** Done."), ("Done.", True))
        result = {"entries": [
            dict(source_id=str(i), title=title, topic="Alpha", review_state="candidate",
                 state=None, date="2024-02-11")
            for i, title in enumerate(["Parser", "미해결", "Meeting", "Test plan"])]}
        entries = {str(i): {"primary_category": ["Alpha"], "search_text": body if i != 2 else "Notes"}
                   for i in range(4)}
        recap_highlights.arrange(result, entries)
        self.assertEqual(result["highlight_count"], 1)
        self.assertEqual(result["entries"][0]["selection_reasons"], ["result_section"])

    def test_project_cap_diversity_and_case_evidence(self):
        entries = {}
        result = {"entries": []}

        def add(sid, title, kind, subtopic, *, project="Alpha", review="candidate", sources=None):
            entries[sid] = {"primary_category": ["Projects", project, subtopic], "commit": "abcdef1"}
            result["entries"].append(dict(source_id=sid, title=title, kind=kind, topic="Projects/" + project,
                                          review_state=review, sources=sources or [sid], state=None,
                                          date="2024-02-10"))

        add("a", "Packaging", "release", "build")
        add("b", "Documentation", "report", "guide")
        add("c", "Verified upgrade", "verification", "build")
        add("d", "  VERIFIED   upgrade ", "verification", "build")
        add("e", "Testing", "note", "test", review="confirmed", sources=["e", "f"])
        add("f", "Released update", "release", "docs")
        add("g", "Verified format", "verification", "cli", project="Beta")
        add("h", "Fixed export", "bugfix", "cli", project="Beta", review="needs_review")
        add("i", "Release plan", "release", "cli", project="Beta")
        add("j", "기능 개선 진행 중", "change", "cli", project="Beta")
        add("k", "Minutes", "note", "cli", project="Gamma")
        recap_highlights.arrange(result, entries)
        self.assertEqual(result["project_count"], 3)
        self.assertEqual(result["highlight_count"], 4)
        self.assertEqual([r["source_id"] for r in result["entries"][:4]], ["e", "g", "d", "b"])
        self.assertEqual(result["entries"][0]["selection_reasons"], ["confirmed"])
        self.assertNotIn("selection_reasons", result["entries"][-1])
        self.assertEqual(len(result["entries"]), len(entries))


class MonthlyVault(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        self.index = self.root / "scripts" / "organizer_metadata.json"
        self.private = self.root / "Career" / "private"
        self.file = self.private / "monthly" / "2024-02.json"
        (self.root / "Classification_Rules.md").write_text(RULES, encoding="utf-8")
        for mock in (patch.dict(os.environ, {k: "" for k in os.environ if k.startswith(
                ("CODEX_", "PAGENT_", "AGENT2TOPIC_", "CLAUDE_CODE_", "OPENCODE_"))}),
                     patch.object(agent_cli, "run_production_classifier", side_effect=inprocess_classifier)):
            mock.start()
            self.addCleanup(mock.stop)
        self.sid = self.append()
        self.cli("privacy", "include", "--topic", "Projects")

    def cli(self, *args, code=0, fields=None):
        output = io.StringIO()
        with redirect_stdout(output), patch("sys.stdin", io.StringIO(json.dumps(fields))):
            actual = agent_cli.main(["--vault-dir", str(self.root), *args, "--json"])
        self.assertEqual(actual, code, output.getvalue()[:500])
        return json.loads(output.getvalue())

    def append(self, title="February fix", day="2024-02-29", *extra):
        return self.cli("append", "--path", "Projects/Alpha/Testing", "--date", day, "--title", title,
                        "--content", "Sample result.", *extra)["source_id"]

    def monthly(self, action="show", *args, code=0, fields=None):
        return self.cli("recap", action, "--period", "2024-02", *args, code=code, fields=fields)

    def review(self, sid, revision=0, state="draft", *args, fields=None, code=0):
        return self.monthly("review", "--id", sid, "--revision", str(revision), "--state", state,
                            "--stdin", *args, code=code, fields=fields or {})


class CareerTests(MonthlyVault):
    def test_missing_index_explains_recovery_without_local_paths(self):
        self.index.unlink()
        result = self.monthly("show", code=1)
        self.assertIn("a2t update", result["message"])
        self.assertNotIn(str(self.root), result["message"])
        self.assertFalse(self.index.exists())

    def test_explicit_exclusion_lookup_is_minimal_in_every_period(self):
        self.review(self.sid, state="excluded", fields={"outcome": "Do not display", "credit_period": "2025-04"})
        for label in ("2024-02", "2024-Q1", "2024", "2025-Q2", "2025"):
            with self.subTest(period=label):
                opts = ("recap", "show", "--period", label)
                self.assertFalse(self.cli(*opts)["entries"])
                requested = self.cli(*opts, "--id", self.sid, "--project", "Projects/Alpha")
                self.assertEqual(requested["entries"], [dict(source_id=self.sid, review_state="excluded", revision=1)])
                self.assertNotIn("Do not display", json.dumps(requested))
                self.assertNotIn("February fix", json.dumps(requested))
                self.assertFalse(self.cli(*opts, "--id", self.sid, "--project", "Projects/Other")["entries"])
        self.assertFalse(self.cli("recap", "show", "--period", "2024-Q2", "--id", self.sid)["entries"])
        self.cli("recap", "review", "--period", "2025", "--id", self.sid, "--revision", "1", "--state", "draft")
        self.assertEqual(self.monthly()["entries"][0]["review_state"], "draft")

    def test_hidden_linked_source_prevents_even_exclusion_lookup(self):
        secondary = self.append("Evidence")
        self.review(self.sid, 0, "excluded", "--add-id", secondary)
        self.cli("privacy", "exclude", "--id", secondary)
        for label in ("2024-02", "2024-Q1", "2024"):
            self.assertFalse(self.cli("recap", "show", "--period", label, "--id", self.sid)["entries"])

    def test_additional_editor_fields_do_not_invalidate_v1_monthly_drafts(self):
        with patch.object(career_cases, "FIELDS", career_cases.MONTHLY_FIELDS):
            self.monthly("refresh")
        before = self.file.read_bytes()
        self.assertIn("constraints", self.monthly()["review_fields"])
        self.assertFalse(self.monthly()["changed"])
        self.assertFalse(self.monthly("refresh")["drafts"][0]["written"])
        self.assertEqual(self.file.read_bytes(), before)

    def test_quarter_merges_monthly_highlights_without_saving_or_reclassifying(self):
        january = self.append("Verified January", "2024-01-08", "--kind", "verification")
        march = self.append("Released March", "2024-03-10", "--kind", "release")
        self.append("Outside quarter", "2024-04-01")
        self.review(self.sid, state="confirmed", fields=dict(my_role="I designed tests.", outcome="Passed."))
        excluded = self.append("Not a candidate")
        self.review(excluded, state="excluded")
        self.monthly("refresh")
        before = self.file.read_bytes()
        with patch.object(career_cases, "atomic_write_json", side_effect=AssertionError):
            data = career_cases.show(self.root, self.index, "2024-Q1", viewer=True, all_rows=True)
        self.assertEqual(self.file.read_bytes(), before)
        self.assertEqual(list(self.file.parent.iterdir()), [self.file])
        self.assertFalse(data["saved"] or data["written"])
        self.assertEqual(data["month_counts"], {"2024-01": 1, "2024-02": 2, "2024-03": 1})
        self.assertEqual((data["active_days"], data["confirmed_cases"]), (3, 1))
        self.assertEqual(data["project_counts"], {"Projects/Alpha": 3})
        self.assertEqual(data["highlight_count"], 3)
        self.assertEqual([r["source_id"] for r in data["entries"]], [march, self.sid, january])
        self.assertNotIn(excluded, json.dumps(data))
        self.assertNotIn("previous", data)
        self.assertEqual(self.cli("recap", "show", "--period", "2024-Q1")["portfolio"]["confirmed_count"], 1)

    def test_monthly_comparison_only_returns_eligible_counts_across_year_boundary(self):
        self.append("Start of year", "2024-01-03")
        december = self.append("Previous month", "2023-12-31")
        self.append("Same day", "2023-12-31")
        self.cli("append", "--path", "Projects/Beta", "--create-rule", "--date", "2023-12-12",
                 "--title", "Other project", "--content", "Other outcome.")

        def previous():
            return career_cases.show(self.root, self.index, "2024-01", viewer=True)["previous"]

        self.assertEqual(previous(), dict(period="2023-12", count=3, days=2,
                                          projects={"Projects/Alpha": dict(count=2, days=1)}))
        self.cli("privacy", "exclude", "--id", december)
        self.assertEqual(previous()["projects"], {"Projects/Alpha": dict(count=1, days=1)})
        self.assertNotIn("previous", self.monthly())

    def test_manual_no_rewrite_recent_changes_and_read_only_preview(self):
        self.assertFalse(self.monthly()["saved"])
        self.assertFalse(self.private.exists())
        result = self.monthly("refresh")["drafts"][0]
        self.assertTrue(result["written"])
        before = self.file.read_bytes()
        self.assertNotIn(b"Sample result.", before)
        self.cli("update")
        with patch.object(career_cases, "atomic_write_json", side_effect=AssertionError):
            self.assertFalse(self.monthly("refresh")["drafts"][0]["written"])
        self.assertEqual(self.file.read_bytes(), before)
        self.append("Late entry")
        self.assertTrue(self.monthly()["changed"])
        self.assertEqual(self.file.read_bytes(), before)
        self.assertEqual(self.monthly("refresh")["drafts"][0]["candidate_count"], 2)
        self.assertEqual((self.private / ".gitignore").read_bytes(), b"*\n")
        self.cli("recap", "refresh", "--period", "2024-Q5", code=1)
        self.assertEqual(self.monthly("show", "--project", "Projects/Alpha")["candidate_count"], 2)

    def test_confirm_exclude_persist_and_reject_conflicting_edits(self):
        secondary = self.append("Testing")
        skipped = self.append("Skip")
        fields = dict(my_role="I designed the test.", outcome="  측정 조건 확인\n두 번째 줄  ",
                      team_role="Implemented", ai_role="Generated fixtures", public_copy="For review")
        self.review(self.sid, state="confirmed", code=1)
        self.review(self.sid, 0, "confirmed", "--add-id", secondary, fields=fields)
        self.review(skipped, state="excluded")
        self.review(self.sid, fields=dict(my_role="Obsolete"), code=1)
        self.monthly("refresh")
        self.assertFalse(self.monthly("refresh")["drafts"][0]["written"])
        data = self.monthly()
        self.assertEqual(data["confirmed_cases"], 1)
        self.assertNotIn(skipped, json.dumps(data))
        case = self.monthly("show", "--id", self.sid)["entries"][0]
        self.assertEqual(case["fields"], fields)
        self.assertEqual(case["sources"], [self.sid, secondary])
        self.assertEqual(case["evidence_check"], "matched")
        self.assertEqual(self.monthly("show", "--id", skipped)["entries"][0]["revision"], 1)
        self.review(self.sid, 1, fields=dict(problem="Missing test"))
        revised = self.monthly("show", "--id", self.sid)["entries"][0]
        self.assertEqual(revised["fields"]["outcome"], fields["outcome"])
        self.assertEqual(revised["review_state"], "draft")
        self.assertEqual(len(list(self.private.rglob(self.sid + ".json"))), 1)
        self.review(skipped, 1)
        self.assertEqual(self.monthly()["candidate_count"], 3)

    def test_unverified_data_never_becomes_a_confirmed_claim(self):
        for i in range(4):
            self.append(f"Team result {i}")
        data = self.monthly()
        self.assertEqual((data["returned_entries"], data["candidate_count"]), (3, 5))
        self.assertEqual(data["confirmed_cases"], 0)
        self.assertTrue(all("fields" not in row for row in data["entries"]))
        self.assertEqual(len(self.monthly("show", "--all")["entries"]), 5)
        self.review(self.sid, fields={"outcome": "password=sample"}, code=1)
        self.review(self.sid, fields={"approved_revision": "1"}, code=1)
        self.review("ffffffff", code=1)

    def test_edit_invalidates_only_the_changed_month_and_excludes_private_text(self):
        self.append("March fix", "2024-03-01")
        self.cli("recap", "refresh", "--period", "2024-03")
        self.monthly("refresh")
        other = self.file.with_name("2024-03.json")
        stamp = other.stat().st_mtime_ns
        self.review(self.sid, fields={"outcome": "private chat"}, code=1)
        self.review(self.sid, state="excluded")
        self.assertFalse(self.file.exists())
        self.assertEqual(self.monthly("refresh")["drafts"][0]["candidate_count"], 0)
        self.assertEqual(other.stat().st_mtime_ns, stamp)
        self.assertEqual(self.monthly()["project_counts"], {})

    def test_recompute_if_index_changes_before_write(self):
        original = career_cases.Monthly.check
        calls = []

        def change(batch):
            if not calls:
                metadata = json.loads(self.index.read_bytes())
                metadata["entries"][self.sid]["state"] = "deferred"
                self.index.write_text(json.dumps(metadata), encoding="utf-8")
            calls.append(True)
            original(batch)

        with patch.object(career_cases.Monthly, "check", change):
            self.monthly("refresh")
        self.assertEqual(len(calls), 2)
        self.assertNotIn("February fix", self.file.read_text(encoding="utf-8"))

    def test_real_deletion_preserves_manual_file_but_denies_old_prose(self):
        self.review(self.sid, fields={"my_role": "Saved user prose"})
        self.monthly("refresh")
        self.append("Remaining record")
        preview = self.cli("privacy", "delete", "--id", self.sid)
        self.assertEqual(preview["private_cache_files"], 1)
        self.assertEqual(preview["preserved_private_files"], 1)
        self.cli("privacy", "delete", "--id", self.sid, "--confirm", preview["confirm"])
        self.assertFalse(self.file.exists())
        self.assertNotIn("Saved user prose", json.dumps(self.monthly()))
        self.assertTrue((self.private / "cases" / "2024-02" / (self.sid + ".json")).exists())

    def test_hidden_evidence_hides_complete_case_and_invalidates_draft(self):
        other = self.append("Hidden test")
        self.review(self.sid, 0, "confirmed", "--add-id", other,
                    fields={"my_role": "Designer", "outcome": "User prose"})
        self.monthly("refresh")
        self.cli("privacy", "exclude", "--id", other)
        self.assertFalse(self.file.exists())
        self.review(self.sid, 1, code=1)
        self.monthly("refresh")
        for data in (json.dumps(self.monthly()), self.file.read_text(encoding="utf-8")):
            for fragment in ("Hidden test", "User prose", other):
                self.assertNotIn(fragment, data)
        self.cli("privacy", "include", "--id", other)
        self.assertIn("User prose", json.dumps(self.monthly()))
        self.append("Correction", "2024-03-01", "--supersedes", self.sid)
        self.cli("recap", "refresh", "--period", "2024-03")
        self.assertNotIn("User prose", self.file.read_text(encoding="utf-8"))
        self.assertEqual(self.monthly()["confirmed_cases"], 0)

    def test_changed_original_and_reindexed_fingerprint(self):
        self.review(self.sid, state="confirmed", fields={"my_role": "Design", "outcome": "Saved"})
        source = next((self.root / "Daily_Logs").rglob("*.md"))
        raw = source.read_text(encoding="utf-8")
        source.write_text(raw.replace("Sample result.", "Revised result."), encoding="utf-8")
        self.review(self.sid, 1, code=1)
        self.cli("update")
        data = self.monthly()
        self.assertEqual(data["confirmed_cases"], 0)
        self.assertEqual(data["entries"][0]["review_state"], "needs_review")
        self.assertEqual(data["entries"][0]["fields"]["outcome"], "Saved")
        source.unlink()
        self.monthly("refresh", code=1)

    def test_pending_and_failure_preserve_original(self):
        recording_queue.reserve(self.root, "sample-task", {"raw_category_path": "Projects/Alpha/Testing",
                                "date_str": "2024-02-21", "content": "Pending work"}, "2024-02-21")
        self.assertEqual(self.monthly("refresh")["drafts"][0]["pending_in_scope"], 1)
        before = self.file.read_bytes()
        self.assertNotIn(b"Pending work", before)
        self.append("Another result")
        with patch("atomic_io.os.replace", side_effect=OSError):
            self.monthly("refresh", code=1)
        self.assertEqual(self.file.read_bytes(), before)
        self.assertTrue(self.monthly("refresh")["drafts"][0]["written"])
        self.file.write_text('{"edited":true}', encoding="utf-8")
        self.monthly("refresh", code=1)
        self.assertEqual(self.file.read_text(), '{"edited":true}')

    def test_private_http_view_rechecks_exclusions_and_blocks_files(self):
        pick = self.append("Verified update", "2024-02-20", "--kind", "verification")
        self.monthly("refresh")
        self.assertNotIn("Sample result.", self.file.read_text(encoding="utf-8"))
        self.assertNotIn("excerpt", self.monthly()["entries"][0])
        class Handler(workspace_viewer.WorkspaceViewerHandler):
            vault_dir = self.root

            def log_message(self, *args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

        def get(path):
            with urlopen(f"http://127.0.0.1:{server.server_port}" + path, timeout=4) as resp:
                self.assertEqual(resp.headers.get("Cache-Control"), "no-store")
                return json.load(resp)

        (self.private / "note.md").write_text("Saved prose")
        (self.private / "note.png").write_bytes(b"Saved image")
        for path in ("/api/file?path=Career/private/note.md", "/workspace/Career/private/note.png",
                     "/workspace/Career/private/monthly/2024-02.json", "/api/recap?period=../../private"):
            with self.assertRaises(HTTPError):
                get(path)
        url = "/api/recap?period=2024-02"
        with urlopen(f"http://127.0.0.1:{server.server_port}/recap?period=2024-02", timeout=4) as resp:
            page = resp.read()
            self.assertIn(b'<div id="recap"', page)
            for asset in ("a2t.svg", "recap.js", "recap.css", "wrapped.js", "wrapped.css"):
                self.assertIn(("/" + asset).encode(), page)
                with urlopen(f"http://127.0.0.1:{server.server_port}/" + asset, timeout=4) as resource:
                    self.assertEqual(resource.read(), (Path(workspace_viewer.STATIC_DIR) / asset).read_bytes())
        report = get(url)
        self.assertEqual(report["active_days"], 2)
        self.assertEqual(report["highlight_count"], 1)
        quarter = get("/api/recap?period=2024-Q1")
        self.assertEqual(quarter["entries"], report["entries"])
        self.assertEqual(quarter["month_counts"], {"2024-01": 0, "2024-02": 2, "2024-03": 0})
        self.assertEqual(quarter["visibility"], get("/api/visibility")["visibility"])
        annual = get("/api/recap?period=2024")
        self.assertEqual(annual["entries"], report["entries"])
        self.assertEqual(annual["annual"]["recorded_months"], 1)
        self.assertEqual(len(annual["annual"]["months"]), 12)
        for label in ("0000", "2024-Q5", "2024-Q1&period=", "2024-1"):
            with self.assertRaises(HTTPError):
                get("/api/recap?period=" + label)
        self.assertEqual(report["entries"][0]["source_id"], pick)
        self.assertEqual(report["entries"][0]["excerpt"], "Sample result.")
        self.assertNotIn("excerpt", report["entries"][1])
        with patch.object(career_cases.Monthly, "verified_unit", return_value=None):
            self.assertNotIn("excerpt", get(url)["entries"][0])
        old = get("/api/visibility")
        self.cli("privacy", "exclude", "--id", pick)
        report = get(url)
        self.assertEqual(report["highlight_count"], 0)
        self.assertEqual(report["active_days"], 1)
        self.assertNotIn(pick, json.dumps(report))
        self.assertNotIn(pick, json.dumps(get("/api/recap?period=2024-Q1")))
        self.assertNotIn(pick, json.dumps(get("/api/recap?period=2024")))
        self.cli("privacy", "exclude", "--id", self.sid)
        self.assertNotEqual(old, get("/api/visibility"))
        self.assertEqual(get(url)["entries"], [])
