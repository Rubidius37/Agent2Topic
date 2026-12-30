"""Virtual clock and task adapter. Never register anything on the test host."""

from datetime import datetime, timezone
import os
from pathlib import Path
import subprocess
from unittest.mock import Mock, patch

from test_career_cases import MonthlyVault
from test_agent_cli import agent_cli
import career_cases
import recap_schedule as schedule
from process_lock import ProcessLockUnavailable, VaultProcessLock


class ScheduleTests(MonthlyVault):
    def setUp(self):
        super().setUp()
        self.task = Mock(side_effect=self.windows)
        self.fire = None

    def windows(self, vault, operation, fire):
        self.assertEqual(vault, self.root)
        if operation == "register":
            self.assertIsNotNone(fire)
            self.fire = fire
        elif operation == "remove":
            self.fire = None
        else:
            self.assertEqual(operation, "check")
        return "registered" if self.fire else "absent"

    def action(self, when, name, *options):
        args = agent_cli.build_parser().parse_args(["recap", "schedule", name, *options])
        instant = datetime.fromisoformat(when).replace(tzinfo=timezone.utc)
        return schedule.execute(self.root, self.index, args, now=instant, task=self.task)

    def test_month_ends_leap_year_timezone_and_explicit_enrollment(self):
        for year, day in ((2023, 28), (2024, 29)):
            with self.subTest(year=year):
                self.action(f"{year}-02-01", "enable", "--at", "18:30", "--timezone", "+09:00")
                self.assertEqual(self.fire, datetime(year, 2, day, 9, 30, tzinfo=timezone.utc))
                self.assertFalse(self.action(f"{year}-02-{day}T09:29", "run")["drafts"])
                result = self.action(f"{year}-02-{day}T09:30", "run")
                self.assertEqual(result["last_success"], f"{year}-02-{day}T18:30:00+09:00")
                self.assertEqual(result["next_run"], f"{year}-03-31T18:30:00+09:00")
                self.action(f"{year}-03-01", "disable")
        self.assertEqual(self.action("2024-12-31T18:05", "enable", "--timezone", "UTC")["next_period"],
                         "2025-01")
        for opt in (("--timezone", "Invalid/Zone"), ("--at", "24:00"), ("--at", "18:60")):
            with self.assertRaises(ValueError):
                self.action("2024-12-31", "enable", *opt)

    def test_annual_only_enrollment_catch_up_and_year_boundary(self):
        options = ("--cycle", "annual")
        config = self.action("2023-12-31T09:00", "enable", *options, "--timezone", "+09:00")
        self.assertEqual(config["next_period"], "2024")
        self.assertEqual(config["next_run"], "2024-12-31T18:00:00+09:00")
        self.assertFalse(self.action("2024-12-31T08:59", "run")["drafts"])
        run = self.action("2026-01-02", "run", *options)
        self.assertEqual([r["period"] for r in run["drafts"]], ["2024", "2025"])
        self.assertEqual(run["next_period"], "2026")
        self.assertFalse((self.private / "monthly").exists())
        self.assertFalse((self.private / "quarterly").exists())
        self.assertTrue((self.private / "annual/2024.json").exists())
        self.assertFalse(self.action("2026-01-03", "run")["drafts"])
        self.action("2026-02-10", "pause", *options)
        self.assertIsNone(self.fire)
        self.assertEqual(self.action("2027-02-10", "resume", *options)["next_period"], "2027")
        self.action("2027-02-11", "disable", *options)
        self.assertIsNone(self.fire)

    def test_three_cycles_share_one_index_and_one_notification(self):
        for cycle in ("annual", "monthly", "quarterly"):
            self.action("2024-12-01", "enable", "--cycle", cycle, "--timezone", "UTC", "--notify")
        with patch.object(schedule, "notify") as signal, patch.object(
                career_cases.hc, "load_metadata", wraps=career_cases.hc.load_metadata) as load:
            result = self.action("2024-12-31T18:00", "run")
            self.assertEqual([r["period"] for r in result["drafts"]], ["2024-12", "2024-Q4", "2024"])
            signal.assert_called_once_with()
            load.assert_called_once()
            self.assertFalse(self.action("2024-12-31T18:01", "run")["drafts"])
        self.assertEqual(self.fire.month, 1)
        self.action("2025-01-01", "pause-all")
        self.assertIsNone(self.fire)
        config = self.action("2026-01-02", "resume-all")
        self.assertEqual(config["schedules"]["annual"]["next_period"], "2026")
        self.assertEqual(config["schedules"]["quarterly"]["next_period"], "2026-Q1")

    def test_quarter_only_catch_up_restart_and_year_boundary(self):
        q = ("--cycle", "quarterly")
        enabled = self.action("2024-03-31T09:01", "enable", *q, "--timezone", "+09:00")
        self.assertEqual(enabled["next_period"], "2024-Q2")
        self.assertEqual(enabled["next_run"], "2024-06-30T18:00:00+09:00")
        self.assertFalse(enabled["schedules"]["monthly"]["enabled"])
        done = self.action("2025-01-02", "run")
        self.assertEqual([row["period"] for row in done["drafts"]], ["2024-Q2", "2024-Q3", "2024-Q4"])
        self.assertEqual(done["schedules"]["quarterly"]["next_period"], "2025-Q1")
        self.assertFalse((self.private / "monthly").exists())
        self.assertEqual(len(list((self.private / "quarterly").glob("*.json"))), 3)
        self.assertFalse(self.action("2025-01-02", "run")["drafts"])
        self.append("Late June", "2024-06-15", "--kind", "verification")
        updated = self.action("2025-03-31T09:00", "run")["drafts"]
        self.assertEqual([row["period"] for row in updated], ["2024-Q2", "2025-Q1"])
        self.assertEqual(updated[0]["case_count"], 1)
        self.action("2025-04-12", "pause", *q)
        self.assertIsNone(self.fire)
        self.assertEqual(self.action("2025-10-02", "resume", *q)["next_period"], "2025-Q4")

    def test_shared_deadline_one_read_one_notice_and_independent_controls(self):
        q = ("--cycle", "quarterly")
        self.action("2024-12-02", "enable", "--timezone", "UTC", "--notify")
        self.action("2024-12-02", "enable", *q, "--timezone", "UTC", "--notify")
        with patch.object(schedule, "notify") as signal, patch.object(
                career_cases.hc, "load_metadata", wraps=career_cases.hc.load_metadata) as load:
            done = self.action("2024-12-31T18:00", "run")
            self.assertEqual([row["period"] for row in done["drafts"]], ["2024-12", "2024-Q4"])
            signal.assert_called_once_with()
            load.assert_called_once()
        self.assertEqual(self.fire.month, 1)
        self.action("2025-01-02", "pause")
        self.assertEqual(self.fire.month, 3)
        self.action("2025-01-06", "pause-all")
        self.assertIsNone(self.fire)
        self.action("2025-04-03", "resume-all")
        self.assertEqual(self.fire.month, 6)
        self.action("2025-04-03", "resume")
        self.assertEqual(self.fire.month, 4)
        self.action("2025-04-03", "disable", *q)
        self.assertEqual(self.fire.month, 4)
        self.assertFalse(self.action("2025-04-03", "status", *q)["enabled"])

    def test_distinct_deadlines_and_retry_do_not_advance_failed_quarter(self):
        q = ("--cycle", "quarterly")
        self.action("2024-03-01", "enable", "--timezone", "UTC", "--at", "18:10")
        self.action("2024-03-01", "enable", *q, "--timezone", "UTC")
        with patch.object(career_cases.Monthly, "quarter", side_effect=OSError):
            failure = self.action("2024-03-31T18:00", "run", *q)
        self.assertEqual(failure["status"], "error")
        self.assertEqual(failure["next_period"], "2024-Q1")
        self.assertEqual(self.fire.minute, 10)
        done = self.action("2024-03-31T18:10", "run")
        self.assertEqual([r["period"] for r in done["drafts"]], ["2024-03"])
        self.assertEqual(self.fire.minute, 15)
        retry = self.action("2024-03-31T18:15", "run", *q)
        self.assertEqual(retry["drafts"][0]["period"], "2024-Q1")
        self.assertFalse(retry["incomplete"])
        self.assertEqual(self.fire.month, 4)

    def test_a_problem_in_one_cycle_does_not_block_the_other(self):
        q = ("--cycle", "quarterly")
        self.action("2024-03-01", "enable", "--timezone", "UTC")
        self.action("2024-03-01", "enable", *q, "--timezone", "UTC")
        with patch.object(career_cases.Monthly, "draft", side_effect=ValueError):
            result = self.action("2024-03-31T18:00", "run")
        self.assertEqual(result["status"], "error")
        self.assertEqual(result["schedules"]["quarterly"]["status"], "ok")
        self.assertEqual(result["schedules"]["quarterly"]["next_period"], "2024-Q2")
        self.assertEqual(result["schedules"]["monthly"]["next_period"], "2024-03")
        self.assertTrue((self.private / "quarterly/2024-Q1.json").exists())
        self.assertEqual([r["period"] for r in self.action("2024-03-31T18:15", "run")["drafts"]], ["2024-03"])

    def test_catch_up_exactly_once_then_include_late_entries(self):
        self.assertFalse(self.cli("recap", "schedule", "status")["enabled"])
        self.action("2024-01-31T19:00", "enable", "--timezone", "UTC", "--notify")
        with patch.object(schedule, "notify") as notify, patch.object(
                career_cases.hc, "load_metadata", wraps=career_cases.hc.load_metadata) as load:
            done = self.action("2024-05-01", "run")
            self.assertEqual([r["period"] for r in done["drafts"]], ["2024-02", "2024-03", "2024-04"])
            self.assertEqual(load.call_count, 1)
            self.assertFalse(self.action("2024-05-01", "run")["drafts"])
            notify.assert_called_once_with()
        self.assertFalse(self.monthly("refresh")["drafts"][0]["written"])
        self.append("Backdated result")
        with patch.object(schedule, "notify"):
            done = self.action("2024-05-31T18:00", "run")
        self.assertEqual([r["period"] for r in done["drafts"]], ["2024-02", "2024-05"])
        self.assertEqual(len(list(self.file.parent.glob("*.json"))), 4)
        self.assertEqual(self.monthly()["candidate_count"], 2)

    def test_preview_cutoff_and_overdue_status_after_lock(self):
        with schedule.queue.transaction(self.root) as db:
            preview = career_cases.Monthly(self.root, self.index, db,
                                           now=datetime(2024, 2, 28, tzinfo=timezone.utc))
            self.assertEqual(preview.draft("2024-02")["record_count"], 0)
        self.action("2024-02-01", "enable", "--timezone", "UTC")
        status = self.action("2024-03-01", "status")
        self.assertTrue(status["incomplete"])
        self.assertEqual(status["next_period"], "2024-02")
        self.assertFalse(self.file.exists())
        self.assertEqual(self.action("2024-03-01", "run")["drafts"][0]["candidate_count"], 1)

    def test_independent_pause_resume_disable_and_no_backfill(self):
        self.action("2024-02-10", "enable", "--timezone", "UTC")
        self.action("2024-02-11", "pause")
        self.append("Still allowed")
        self.assertIsNone(self.fire)
        self.action("2024-04-08", "resume")
        self.assertEqual(self.fire.month, 4)
        self.action("2024-04-09", "pause-all")
        self.assertTrue(self.cli("policy", "status")["paused"])
        result = self.cli("append", "--path", "Projects/Alpha/Testing", "--title", "Skip",
                          "--content", "Pause test.")
        self.assertEqual(result["status"], "skipped")
        self.assertFalse(self.action("2024-05-01", "run")["drafts"])
        self.action("2024-05-02", "resume-all")
        self.append("Allowed again")
        self.cli("policy", "pause")
        with patch.object(schedule, "notify", side_effect=AssertionError):
            done = self.action("2024-06-03", "run")
        self.assertEqual([row["period"] for row in done["drafts"]], ["2024-05"])
        self.action("2024-06-04", "disable")
        self.assertIsNone(self.fire)
        self.assertFalse(self.action("2024-12-31", "run")["drafts"])
        self.assertFalse(self.file.exists())

    def test_failure_and_lock_keep_due_cursor_until_success(self):
        self.action("2024-02-15", "enable", "--timezone", "UTC")
        with VaultProcessLock(self.root, "testing"):
            with self.assertRaises(ProcessLockUnavailable):
                self.action("2024-02-29T18:00", "run")
        before = self.index.read_bytes()
        self.index.write_text("{}")
        failed = self.action("2024-02-29T18:01", "run")
        self.assertTrue(failed["incomplete"])
        self.assertIsNone(failed["last_success"])
        self.assertEqual(failed["next_run"], "2024-02-29T18:16:00+00:00")
        self.assertFalse(self.file.exists())
        self.index.write_bytes(before)
        self.assertTrue(self.action("2024-02-29T18:16", "run")["drafts"][0]["written"])
        self.fire = None
        status = self.action("2024-03-01", "status")
        self.assertEqual(status["registration"], "absent")
        self.assertTrue(status["last_success"])
        self.assertIn("recap refresh", status["recovery"])

    def test_task_failure_does_not_claim_registration(self):
        self.task.side_effect = RuntimeError("Unavailable")
        with self.assertRaises(RuntimeError):
            self.action("2024-01-01", "enable")
        self.assertFalse(self.action("2024-01-01", "status")["enabled"])
        self.task.side_effect = self.windows
        self.action("2024-01-01", "enable")
        self.task.side_effect = RuntimeError("Unavailable")
        self.assertEqual(self.action("2024-01-02", "pause")["status"], "error")
        self.assertFalse(self.action("2024-02-01", "run")["drafts"])
        self.assertEqual(self.action("2024-02-01", "disable")["status"], "error")
        self.assertEqual(self.action("2024-02-02", "status")["registration"], "unknown")
        self.task.side_effect = self.windows
        self.assertEqual(self.action("2024-02-02", "disable")["registration"], "absent")

    def test_windows_adapter_uses_static_program_and_opaque_task_name(self):
        if os.name != "nt":
            self.skipTest("Windows command adapter")
        with patch.object(schedule, "_powershell", return_value="registered") as shell:
            schedule.windows_task(self.root, "register", datetime(2024, 2, 29, 9, tzinfo=timezone.utc))
        script = shell.call_args.args[0]
        args = shell.call_args.kwargs
        self.assertNotIn(str(self.root), script + args["A2T_ARGS"])
        self.assertIn("recap schedule run", args["A2T_ARGS"])
        self.assertEqual(args["A2T_DIR"], str(self.root))
        self.assertEqual(args["A2T_DUE"], "2024-02-29T09:00:00Z")
        self.assertIn("StartWhenAvailable", script)
        self.assertNotIn("February fix", repr(args))
        self.assertTrue(Path(args["A2T_EXE"]).is_file())
        with patch("subprocess.run", side_effect=subprocess.TimeoutExpired("test", 25)):
            with self.assertRaises(RuntimeError):
                schedule.windows_task(self.root, "check", None)
