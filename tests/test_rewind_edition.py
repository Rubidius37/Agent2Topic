"""Rewind is explicitly opened, local to a workspace, and independent of annual totals."""

from datetime import date
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
import json
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from test_career_cases import MonthlyVault
import career_cases
import dashboard_launcher
import recording_queue
import rewind_edition
import visibility
import workspace_viewer


class Calendar(date):
    now = date(2024, 12, 19)

    @classmethod
    def today(cls):
        return cls.now


class EditionTests(MonthlyVault):
    def setUp(self):
        super().setUp()
        Calendar.now = date(2024, 12, 19)
        for module in (career_cases, rewind_edition):
            mock = patch.object(module, "date", Calendar)
            mock.start()
            self.addCleanup(mock.stop)

    def report(self, opening=False):
        return career_cases.show(self.root, self.index, "2024", all_rows=True, viewer=True, opening=opening)

    def test_book_contents_only_include_eligible_project_metadata(self):
        topic = "Projects/Atlas"
        rows = [dict(topic=topic, source_id=str(i), date="2024-04-" + day)
                for i, day in enumerate(("03", "01", "01", "02"))]
        entries = {str(i): dict(primary_category=["Projects", "Atlas", "Test", "Print"],
                                title="private title") for i in range(3)}
        entries["3"] = dict(primary_category=["Projects", "Other", "Unrelated"])
        entries["4"] = dict(primary_category=["Projects", "Atlas", "Blocked"])
        result = rewind_edition._contents(rows, entries, [topic])
        self.assertEqual(result, {topic: [
            dict(branch="Test / Print", records=3, days=2, start="2024-04-01", end="2024-04-03"),
            dict(branch="", records=1, days=1, start="2024-04-02", end="2024-04-02"),
        ]})

    def test_window_archive_and_malformed_history(self):
        def status(day, year="2024"):
            return rewind_edition.state(self.root, year, today=day)["status"]

        self.assertEqual(status(date(2024, 12, 19)), "locked")
        for day in (20, 25, 31):
            self.assertEqual(status(date(2024, 12, day)), "ready")
        self.assertEqual(status(date(2025, 1, 1)), "locked")
        self.assertEqual(status(date(2025, 12, 20)), "ready")
        self.assertEqual(status(date(2025, 12, 31), "2026"), "locked")
        with recording_queue.transaction(self.root) as db:
            visibility.put(db, "rewind_opened", {"2024": "2024-12-19"})
        self.assertEqual(status(date(2024, 12, 20)), "unavailable")
        self.assertNotIn("rewind_counts", self.report(opening=True))
        self.assertEqual(self.report()["record_count"], 1)

    def test_cutoff_does_not_move_with_full_year_or_later_edits(self):
        Calendar.now = date(2024, 12, 20)
        for d in (18, 19, 20):
            self.append("Delivered update", f"2024-12-{d}")
        self.assertNotIn("wrapped_stories", self.report())
        before = self.report(opening=True)
        self.assertEqual(before["rewind_counts"]["active_days"], 4)
        self.assertEqual(before["rewind_counts"]["month_counts"]["2024-12"], 3)
        self.assertEqual(before["wrapped_stories"][0]["days"], 3)
        counts = before["rewind_counts"]
        player = rewind_edition.personal_edition(dict(counts, wrapped_stories=before["wrapped_stories"]))
        self.assertEqual(player["calendar_days"][-1], "2024-12-20")
        self.assertEqual(len(player["calendar_days"]), 4)
        self.assertEqual(player["record_count"], 4)
        self.assertEqual(player["stories"][0]["evidence"]["start"], "2024-12-18")
        self.assertEqual(player["stories"][0]["evidence"]["end"], "2024-12-20")
        self.assertNotRegex(json.dumps(player), "examples|source_id|Delivered update|" + self.sid)
        for d in (21, 22, 31):
            self.append("Delivered update", f"2024-12-{d}")
        Calendar.now = date(2024, 12, 31)
        after = self.report(opening=True)
        self.assertEqual(after["record_count"], 7)
        self.assertEqual(after["month_counts"]["2024-12"], 6)
        for name in ("rewind_counts", "wrapped_stories"):
            self.assertEqual(before[name], after[name])
        self.cli("privacy", "exclude", "--id", self.sid)
        with self.assertRaises(ValueError):
            rewind_edition.remember(self.root, "2024", after["visibility"])
        self.assertEqual(self.report()["edition"]["status"], "ready")

    def test_only_explicit_open_and_nonempty_receipts(self):
        class Handler(workspace_viewer.WorkspaceViewerHandler):
            vault_dir = self.root

            def log_message(self, *args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, daemon=True).start()

        def request(status, payload=None, action="open", header=True):
            conn = HTTPConnection(*server.server_address, timeout=5)
            path = "/api/recap/activity" if action == "activity" else "/api/rewind/" + action
            try:
                headers = {"Content-Type": "application/json"}
                if header:
                    headers["X-A2T-Rewind"] = "open"
                body = json.dumps(payload) if payload else None
                conn.request("POST" if payload else "GET", path, body, headers)
                response = conn.getresponse()
                data = response.read()
                self.assertEqual(response.status, status, data[:120])
                if status == 200:
                    return json.loads(data)
            finally:
                conn.close()

        year = {"year": "2024"}
        revision = self.report()["visibility"]
        self.assertEqual(request(200, action="edition?year=2024")["days_left"], 1)
        request(403, year)
        Calendar.now = date(2024, 12, 20)
        empty = request(200, action="edition?year=2023")
        self.assertEqual(empty["status"], "empty")
        self.assertEqual(empty["opened_years"], [])
        ready = request(200, action="edition?year=2024")
        self.assertEqual(ready["status"], "ready")
        self.assertNotIn(self.sid, json.dumps(ready))
        self.assertNotIn("rewind_counts", ready)
        self.assertNotIn("wrapped_stories", ready)
        request(403, year, header=False)
        request(400, dict(year, today="2024-12-20"))
        request(403, {"period": "2024", "visibility": revision}, "activity")
        request(403, {"period": "2024", "visibility": revision, "interactive": True,
                      "personal": True, "presentation": "rewind"}, "activity")
        self.assertEqual(request(200, {"year": "2023"})["status"], "empty")
        self.assertEqual(request(200, action="edition?year=2024")["opened_years"], [])
        self.assertEqual(request(200, year)["status"], "opened")
        Calendar.now = date(2025, 1, 1)
        self.assertEqual(request(200, year)["status"], "opened")
        with recording_queue._database(self.root) as db:
            self.assertEqual(visibility.get(db, "rewind_opened"), {"2024": "2024-12-20"})
        self.cli("privacy", "exclude", "--id", self.sid)
        self.assertEqual(request(200, year)["status"], "empty")
        self.assertEqual(request(200, action="edition?year=2024")["opened_years"], ["2024"])
        self.assertEqual(self.report()["rewind_counts"]["active_days"], 0)

    def test_no_invitation_for_excluded_or_post_cutoff_activity(self):
        Calendar.now = date(2024, 12, 31)
        self.cli("privacy", "exclude", "--id", self.sid)
        self.assertEqual(self.report()["edition"]["status"], "empty")
        self.append("Later work", "2024-12-31")
        report = self.report()
        self.assertEqual(report["edition"]["status"], "empty")
        self.assertEqual(report["record_count"], 1)
        self.assertNotIn("wrapped_stories", report)
        self.append("Earlier work", "2024-12-20")
        self.assertEqual(self.report()["edition"]["status"], "ready")

    @unittest.skipUnless(dashboard_launcher.sys.platform == "win32", "Windows shortcuts")
    def test_shortcut_does_not_overwrite_existing_files(self):
        link = self.root / "Test.lnk"
        link.write_bytes(b"unchanged")
        with self.assertRaises(ValueError):
            dashboard_launcher.launch(self.root, SimpleNamespace(output=link, subcommand="shortcut"))
        self.assertEqual(link.read_bytes(), b"unchanged")
