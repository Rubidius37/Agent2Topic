"""Calendar recap contracts against disposable indexes, queues and Markdown."""

from contextlib import redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from test_agent_cli import RULES, agent_cli, inprocess_classifier
from document_utils import source_date_key
from hierarchical_classifier import METADATA_SCHEMA_VERSION
import recording_queue
import visibility


class RecapTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.index = self.root / "scripts" / "organizer_metadata.json"
        self.index.parent.mkdir()
        self.entries = {}
        self.write()
        env = patch.dict(os.environ, {k: "" for k in os.environ if k.startswith(
            ("CODEX_", "PAGENT_", "AGENT2TOPIC_", "CLAUDE_CODE_", "OPENCODE_"))})
        env.start()
        self.addCleanup(env.stop)

    def call(self, *args, code=0):
        output = io.StringIO()
        with redirect_stdout(output):
            actual = agent_cli.main(["--vault-dir", str(self.root), *args])
        self.assertEqual(actual, code, output.getvalue()[:500])
        return output.getvalue().rstrip("\r\n")

    def recap(self, period="2026", *args, code=0):
        output = self.call("recap", "--period", period, "--compact", *args, code=code)
        if "--max-chars" not in args:
            self.assertLessEqual(len(output), 1200)
        result = json.loads(output)
        self.assertEqual(result["status"], "error" if code else "ok")
        return result

    def write(self, **changes):
        data = dict(entries=self.entries, schema_version=METADATA_SCHEMA_VERSION)
        self.index.write_text(json.dumps({**data, **changes}, ensure_ascii=False), encoding="utf-8")

    def add(self, day, topic="Projects/Alpha", *, secondary=(), **fields):
        sid = f"{len(self.entries) + 1:016x}"
        path = f"Daily_Logs/{day}.md"
        entry = dict(date=source_date_key(path), source_path=path, source_line=len(self.entries) + 1,
                     source_heading="Sample", primary_category=topic.split("/"),
                     matched_categories=[dict(path=p.split("/")) for p in (topic, *secondary)])
        self.entries[sid] = {**entry, **fields}
        return sid

    def rule(self, kind="topic", scope="Projects", choice="include"):
        if kind == "topic":
            scope = visibility.topic_keys(scope.split("/"))[-1]
        if kind == "session":
            scope = agent_cli.policy.key(scope)
        with recording_queue.transaction(self.root) as db:
            visibility.initialize(db)
            db.execute("INSERT OR REPLACE INTO privacy_rules VALUES (?,?,?)", (kind, scope, choice))

    def test_calendar_boundaries_and_invalid_source_dates(self):
        self.rule()
        for day in ("2023-12-31", "2024-01-01", "2024-02-29", "2024-03-31", "2024-04-01",
                    "2024-12-31", "2025-01-01", "2023-02-29", "undated"):
            self.add(day)
        self.write()
        for period, count in (("2024-02", 1), ("2024-Q1", 3), ("2024-Q2", 1),
                              ("2024", 5), ("2025", 1), ("2023", 1), ("2024-Q3", 0)):
            with self.subTest(period=period):
                r = self.recap(period)
                self.assertEqual(r["record_count"], count)
                self.assertEqual(sum(r["month_counts"].values()), count)
                self.assertEqual(r["undated_in_scope"], 2)
        self.assertEqual(self.recap("2024-Q2")["month_counts"], {"2024-04": 1, "2024-05": 0, "2024-06": 0})
        self.assertEqual(len(self.recap("2024")["month_counts"]), 12)

    def test_invalid_period_and_pagination(self):
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            self.call("recap", "--compact")
        for p in ("", "0000", "202", "10000", "2026-00", "2026-13", "2026-4", "2026-02-01",
                  "2026-Q0", "2026-Q5", "2026-q1", "2026-Q01", " 2026", "２０２６"):
            with self.subTest(p=p):
                self.recap(p, code=1)
        for flag, value in (("--limit", "0"), ("--offset", "-1"), ("--max-chars", "0"), ("--topic", "/")):
            self.recap("2026", flag, value, code=1)
        error = io.StringIO()
        with redirect_stderr(error):
            self.assertEqual(self.call("recap", "--period", "2026", "--compact", "--max-chars", "1", code=1), "")
        self.assertIn("--max-chars", error.getvalue())

    def test_no_data_is_not_corruption(self):
        self.assertEqual(self.recap()["entries"], [])
        self.assertIn("No eligible candidates", self.call("recap", "--period", "2026"))
        self.index.unlink()
        self.recap(code=1)
        self.assertFalse(self.index.exists())
        for data in ("{", "[]", "{}", '{"entries":{}}', '{"entries":{},"schema_version":1}',
                     '{"entries":{"bad":[]}}'):
            self.index.write_text(data, encoding="utf-8")
            self.recap(code=1)

    def test_duplicate_keys_malformed_entry_and_stale_index(self):
        sid = self.add("2026-01-01")
        self.write()
        raw = self.index.read_text(encoding="utf-8")
        self.index.write_text(raw.replace(f'"{sid}":', f'"{sid}": {{}}, "{sid}":'), encoding="utf-8")
        self.recap(code=1)
        for bad in (dict(source_line=0), dict(source_heading=None), dict(matched_categories=[None]),
                    dict(date="2026-13-11"), dict(session=[]), dict(supersedes=[sid]), dict(state="invented")):
            self.write(entries={sid: {**self.entries[sid], **bad}})
            self.recap(code=1)
        self.write(visibility="obsolete")
        self.recap(code=1)
        self.write(stats={"source_units": 123})
        self.recap(code=1)
        self.add("2026-01-01", source_line=1)
        self.write()
        self.recap(code=1)

    def test_unique_sources_primary_owner_and_secondary_filter(self):
        self.rule()
        sid = self.add("2026-04-01", "Projects/Beta/Build",
                       secondary=["Projects/Alpha/A", "Projects/Alpha/B"], commit="abc")
        other = self.add("2026-04-01", "Projects/Alpha/A", commit="abc")
        self.add("2026-04-01", "Projects/AlphaBeta")
        self.add("2026-04-01", "Projects")
        self.write()
        r = self.recap("2026-Q2", "--topic", "projects > ALPHA")
        self.assertEqual(r["project_counts"], {"Projects/Alpha": 1, "Projects/Beta": 1})
        self.assertEqual([e["source_id"] for e in r["entries"]], [other, sid])
        self.assertEqual(r["record_count"], 2)
        self.assertEqual(self.recap()["project_counts"]["Projects"], 1)
        self.assertEqual(self.recap("2026", "--topic", "Unknown")["total_entries"], 0)

    def test_global_corrections_lifecycle_and_privacy(self):
        self.rule()
        old = self.add("2026-03-31")
        new = self.add("2026-04-01", supersedes=old, state="completed")
        active = self.add("2026-03-01", state="active")
        unknown = self.add("2026-03-02")
        self.add("2026-03-03", kind="recap")
        for state in ("deferred", "rejected", "superseded"):
            self.add("2026-03-04", state=state)
        self.write()
        r = self.recap("2026-Q1")
        self.assertEqual((r["record_count"], r["total_entries"]), (7, 2))
        self.assertEqual([e["source_id"] for e in r["entries"]], [unknown, active])
        self.assertIsNone(r["entries"][0]["state"])
        self.assertEqual(r["corrections"], [dict(source_id=old, superseded_by=new, date="2026-04-01")])
        self.assertEqual(self.recap("2026-Q2")["entries"][0]["source_id"], new)
        self.rule("source", new, "exclude")
        r = self.recap()
        self.assertEqual((r["record_count"], r["total_entries"]), (7, 2))
        self.assertNotIn(new, json.dumps(r))

    def test_replacement_conflicts_outside_requested_period_are_errors(self):
        first = self.add("2023-05-01")
        second = self.add("2023-06-01", supersedes=first)
        self.entries[first]["supersedes"] = second
        self.write()
        self.recap(code=1)
        self.entries[first].pop("supersedes")
        self.add("2023-07-01", supersedes=first)
        self.write()
        self.recap("2026-01", "--topic", "Unknown", code=1)

    def test_all_counts_require_permission_including_unknown_dates(self):
        sid = self.add("2026-02-28")
        self.add("2026-03-01", session="hidden", source_heading="Hidden title")
        self.add("unknown", session="hidden")
        self.add("unknown2", secondary=["Projects/Private"])
        self.add("2026-04-01", "Projects/Private")
        self.add("unknown3")
        self.write()
        self.assertEqual(self.recap()["record_count"], 0)
        self.rule()
        self.rule("session", "hidden", "exclude")
        self.rule("topic", "Projects/Private", "exclude")
        r = self.recap()
        self.assertEqual((r["record_count"], r["undated_in_scope"]), (1, 1))
        self.assertEqual(r["entries"][0]["source_id"], sid)
        self.assertNotIn("Hidden", json.dumps(r))

    def test_rotation_ties_and_stable_pages(self):
        self.rule()
        a = self.add("2026-06-20", "Projects/Alpha", source_line=8, source_order=1)
        b = self.add("2026-06-20", "Projects/Alpha", source_line=3, source_order=2)
        c = self.add("2026-06-20", "Projects/Beta", source_line=13)
        d = self.add("2026-06-01", "Projects/Beta")
        e = self.add("2026-06-21", "Projects/Z")
        f = self.add("2026-05-05", "Projects/C")
        self.write()
        r = self.recap()
        self.assertEqual([x["source_id"] for x in r["entries"]], [e, b, c, f, a])
        self.assertEqual(r["next_offset"], 5)
        self.assertFalse(r["budget_truncated"])
        self.entries = dict(reversed(self.entries.items()))
        self.write()
        self.assertEqual(r, self.recap())
        last = self.recap("2026", "--offset", "5")
        self.assertEqual([x["source_id"] for x in last["entries"]], [d])
        self.assertFalse(last["has_more"])
        self.assertIsNone(last["next_offset"])
        self.assertEqual(self.recap("2026", "--offset", "8")["entries"], [])

    def test_small_budget_full_json_length_and_unicode(self):
        self.rule()
        for i in range(15):
            self.add("2026-04-30", f"Projects/주제 {i}", source_heading='한글 "긴 제목" 😀' * 300)
        self.write()
        for mode, limit in (("--compact", 490), ("--json", 620)):
            offset = 0
            found = []
            while True:
                output = self.call("recap", "--period", "2026-04", mode, "--offset", str(offset),
                                   "--max-chars", str(limit))
                self.assertLessEqual(len(output), limit)
                page = json.loads(output)
                self.assertTrue(page["budget_truncated"])
                self.assertTrue(all(row["date"] and row["topic"] and row["title"] for row in page["entries"]))
                found.extend(row["source_id"] for row in page["entries"])
                if page["next_offset"] is None:
                    break
                self.assertGreater(page["next_offset"], offset)
                offset = page["next_offset"]
            self.assertCountEqual(found, self.entries)
        r = self.recap("2026-04", "--max-chars", "285", code=1)
        self.assertIn("--max-chars", r["message"])

    def test_3001_indexed_records_no_source_io_and_no_updates(self):
        self.rule()
        for i in range(3001):
            self.add(f"2026-{i % 12 + 1:02d}-01", f"Projects/Topic {i % 41}",
                     source_heading=f"테스트 {i}", search_text="private test data")
        self.write()
        original = self.index.read_bytes()
        opened = []
        real_open = open

        def index_only(path, *args, **kwargs):
            opened.append(Path(path))
            self.assertEqual(Path(path), self.index)
            return real_open(path, *args, **kwargs)

        with patch("builtins.open", side_effect=index_only), patch("io.open", side_effect=index_only), \
                patch.object(agent_cli, "run_production_classifier", side_effect=AssertionError), \
                patch.object(agent_cli, "_recover", side_effect=AssertionError):
            r = self.recap()
        self.assertEqual(opened, [self.index])
        self.assertEqual(self.index.read_bytes(), original)
        self.assertEqual((r["record_count"], r["total_entries"], r["project_count"]), (3001, 3001, 41))
        self.assertEqual(len({entry["topic"] for entry in r["entries"]}), 5)
        self.assertNotIn("private test data", json.dumps(r))

    def test_pending_scope_never_reads_bodies_into_results(self):
        self.rule()
        self.rule("session", "private", "exclude")
        secret = "queue-canary"
        jobs = [
            dict(raw_category_path="Projects/Alpha/A"),
            dict(raw_category_path="Projects/Alpha", log_file="2026-03/2026-03-31.md"),
            dict(raw_category_path="Projects/Alpha", session="private"),
            dict(raw_category_path="Projects/Other"),
        ]
        for i, args in enumerate(jobs):
            recording_queue.reserve(self.root, f"task{i}", dict(args, content=secret), "2026-04-01")
        recording_queue.reserve(self.root, "saved", {}, "2026-03-31")
        recording_queue.mark_saved(self.root, "saved", dict(log_path="Daily_Logs/2026-04-01.md",
                                                          category_path=["Projects", "Alpha"]))
        recording_queue.reserve(self.root, "excluded", {}, "2026-04-01")
        recording_queue.mark_saved(self.root, "excluded", dict(log_path="Daily_Logs/2026-04-01.md",
                                                             category_path=["Projects", "Alpha"], session="private"))
        with recording_queue._database(self.root) as db:
            self.assertNotIn(secret, str([dict(row) for row in recording_queue.pending_scopes(db)]))
        r = self.recap("2026-Q2", "--topic", "Projects/Alpha")
        self.assertEqual(r["pending_in_scope"], 2)
        self.assertEqual(r["record_count"], 0)
        self.assertNotIn(secret, json.dumps(r))
        self.assertEqual(self.recap("2026-Q1")["pending_in_scope"], 1)
        self.assertEqual(recording_queue.pending(self.root)[0], 6)
        recording_queue.mark_done(self.root, "excluded")
        with recording_queue._database(self.root) as db:
            receipt = db.execute("SELECT data FROM recordings WHERE task='excluded'").fetchone()[0]
        self.assertNotIn("session_ref", receipt)

    def test_legacy_saved_receipt_without_session_is_not_disclosed_under_session_exclusion(self):
        self.rule()
        self.rule("session", "private", "exclude")
        with recording_queue.transaction(self.root) as db:
            receipt = dict(log_path="Daily_Logs/2026-04-01.md", category_path=["Projects", "Alpha"])
            db.execute("INSERT INTO recordings VALUES ('legacy','hash','12345678','saved',?,0,NULL)",
                       (json.dumps(receipt),))
        self.assertEqual(self.recap()["pending_in_scope"], 0)
        self.assertEqual(recording_queue.pending(self.root)[0], 1)

    def test_blocked_or_excluded_scope_never_leaks_replacement_target_in_errors(self):
        self.rule()
        sid = self.add("2026-04-03", "Projects/Private")
        self.rule("topic", "Projects/Private", "exclude")
        self.add("2026-04-04", supersedes=sid)
        self.add("2026-04-05", supersedes=sid)
        self.write()
        self.assertNotIn(sid, json.dumps(self.recap(code=1)))

    def test_compiled_vault_blocked_correction_and_unchanged_files(self):
        (self.root / "Classification_Rules.md").write_text(RULES, encoding="utf-8")
        with patch.object(agent_cli, "run_production_classifier", side_effect=inprocess_classifier):
            def append(topic, day, title, *args):
                result = self.call("append", "--compact", "--path", "Projects/Alpha/" + topic, "--date", day,
                                   "--title", title, "--content", "Checked sample.", *args)
                return json.loads(result)["source_id"]

            before = append("Testing", "2026-03-30", "Initial")
            after = append("Planning", "2026-04-01", "Hidden correction", "--supersedes", before)
            completed = append("Testing", "2026-03-31", "Delivered", "--state", "completed")
            self.call("privacy", "include", "--topic", "Projects")
            self.call("privacy", "block", "--topic", "Projects/Alpha/Planning")

        def files():
            return {p: (p.stat().st_mtime_ns, p.read_bytes()) for p in self.root.rglob("*") if p.is_file()}

        baseline = files()
        result = self.recap("2026-Q1")
        self.assertEqual((result["record_count"], result["total_entries"]), (2, 1))
        self.assertEqual(result["entries"][0]["source_id"], completed)
        self.assertNotIn(after, json.dumps(result))
        self.assertNotIn("Hidden correction", json.dumps(result))
        self.assertEqual(self.recap("2026-Q2")["record_count"], 0)
        self.assertEqual(files(), baseline)

    def test_protected_new_work_and_queue_follow_the_same_exclusions(self):
        (self.root / "Classification_Rules.md").write_text(RULES, encoding="utf-8")
        topic = "Projects/Alpha/Testing"
        self.call("policy", "allow", "--project", os.getcwd(), "--path", "Projects")
        with patch.object(agent_cli, "run_production_classifier", side_effect=inprocess_classifier):
            recorded = self.call("append", "--compact", "--date", "2026-04-01", "--path", topic,
                                 "--content", "Verified a change.", "--task-id", "protected1")
            sid = json.loads(recorded)["source_id"]
            origin = agent_cli.policy.preflight(self.root, topic)[0]
            recording_queue.reserve(self.root, "protected2", dict(raw_category_path=topic),
                                    "2026-04-02", origin=origin)
            result = self.recap("2026-04")
            self.assertEqual(result["pending_in_scope"], 1)
            self.assertEqual([e["source_id"] for e in result["entries"]], [sid])
            self.call("privacy", "exclude", "--topic", topic)
            result = self.recap("2026-04")
            self.assertEqual((result["record_count"], result["pending_in_scope"]), (0, 0))
            self.assertEqual(recording_queue.pending(self.root)[0], 1)
            self.call("privacy", "include", "--topic", topic)
            self.assertEqual(self.recap("2026-04")["total_entries"], 1)

    def test_unfinished_cleanup_and_missing_policy_fail_closed(self):
        self.add("2026-02-01")
        self.write()
        self.rule()
        with recording_queue.transaction(self.root) as db:
            visibility.put(db, "job", {"action": "delete"})
        self.recap(code=1)
        (self.root / "scripts" / ".runtime" / "recordings" / "queue.sqlite3").unlink()
        self.recap(code=1)

    def test_no_queue_or_vault_created_on_read(self):
        self.add("2026-01-01")
        self.write()
        self.assertEqual(self.recap()["record_count"], 0)
        self.assertEqual(list(self.root.rglob("*")), [self.index.parent, self.index])
        self.root = self.root / "missing"
        self.recap(code=1)
        self.assertFalse(self.root.exists())
