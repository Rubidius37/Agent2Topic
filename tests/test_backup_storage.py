"""Only generated snapshots in disposable workspaces are used here."""
from contextlib import redirect_stdout
from datetime import date, timedelta
import gzip
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from test_agent_cli import RULES, agent_cli, inprocess_classifier
import backup_storage as storage
import recording_queue
import visibility


class BackupStorageTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.base = self.root / "scripts/source_id_backups"
        self.cfg = self.root / "scripts/.runtime/backup_retention.json"
        (self.root / "Classification_Rules.md").write_text(RULES, encoding="utf-8")
        self.note = ("## Note\r\n\r\n" + "Testing " * 92).encode()

    def snapshot(self, index, *, age=8, name="2024-01-01.md", data=None, category="automatic",
                 flat=False, batch=None):
        when = date.today() - timedelta(days=age)
        stamp = batch or when.strftime("%Y%m%d") + f"_010000_{index:06d}"
        path = self.base / category / stamp / "Daily_Logs"
        if not flat:
            path /= name[:7]
        path /= name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data if data is not None else self.note + str(index).encode())
        return path

    def run_plan(self, **options):
        plan = storage.preview(self.root, **options)
        result = storage.apply(self.root, plan["token"], **options)
        self.assertEqual(result, plan)
        return result

    def total(self):
        return sum(p.stat().st_size for p in self.base.rglob("*") if p.is_file())

    def test_preview_no_changes_calendar_retention_and_idempotence(self):
        old = self.snapshot(1, age=7)
        keep = self.snapshot(2, age=7)
        others = [self.snapshot(1, name="2024-01-02.md", age=7), self.snapshot(1, flat=True),
                  self.snapshot(1, age=9)]
        untouched = [self.snapshot(1, age=6), self.snapshot(2, age=6), self.snapshot(2, age=-1),
                     self.snapshot(2, category="rebuild"), self.snapshot(2, category="classification_review"),
                     self.snapshot(2, batch="unknown"), self.snapshot(2, name="2024-01-bad.md"),
                     self.snapshot(2, name="2024-01-03.md", data=b"short")]
        initial = {p: p.read_bytes() for p in self.base.rglob("*.md")}
        total = self.total()
        plan = storage.preview(self.root)
        self.assertEqual(initial, {p: p.read_bytes() for p in self.base.rglob("*.md")})
        self.assertFalse(self.cfg.parent.exists())
        self.assertEqual((plan["remove_count"], plan["compress_count"]), (1, 4))
        self.assertNotIn("2024-01", json.dumps(plan))
        self.assertEqual(plan, self.run_plan())
        self.assertEqual(plan["reclaim_bytes"], total - self.total())
        self.assertFalse(old.exists())
        self.assertFalse(self.cfg.exists())
        for path in [keep, *others]:
            self.assertFalse(path.exists())
            self.assertEqual(gzip.decompress(path.with_suffix(".md.gz").read_bytes()), initial[path])
        for path in untouched:
            self.assertEqual(path.read_bytes(), initial[path])
        self.assertEqual(storage.preview(self.root)["reclaim_bytes"], 0)

    def test_stale_content_vault_or_policy_cannot_be_confirmed(self):
        old = self.snapshot(1)
        keep = self.snapshot(2)
        token = storage.preview(self.root)["token"]
        for changed in (dict(days=8), dict(automatic=True), dict(automatic=False)):
            with self.assertRaises(ValueError):
                storage.apply(self.root, token, **changed)
        keep.write_bytes(self.note + b"z")
        with self.assertRaises(ValueError):
            storage.apply(self.root, token)
        self.assertTrue(old.exists())
        self.assertTrue(keep.exists())
        self.assertFalse(self.cfg.exists())
        for options in [dict(days=0), dict(days=True), dict(automatic="on"), dict(days=3651)]:
            with self.assertRaises(ValueError):
                storage.preview(self.root, **options)

    def test_failures_keep_all_originals(self):
        old, keep = self.snapshot(1), self.snapshot(2)
        token = storage.preview(self.root)["token"]
        dest = keep.with_suffix(".md.gz")
        for target, effect in (("os.replace", OSError("storage full")), ("_unpack", ValueError("corrupt"))):
            with patch.object(storage.os if target.startswith("os.") else storage,
                              target.split(".")[-1], side_effect=effect):
                with self.assertRaises((ValueError, OSError)):
                    storage.apply(self.root, token)
            self.assertEqual(old.read_bytes(), self.note + b"1")
            self.assertEqual(keep.read_bytes(), self.note + b"2")
            self.assertFalse(dest.exists())
            self.assertFalse(list(keep.parent.glob("*.gz")))
        dest.write_bytes(gzip.compress(self.note))
        with self.assertRaises(ValueError):
            storage.preview(self.root)
        dest.write_bytes(gzip.compress(keep.read_bytes()))
        self.assertEqual(self.run_plan()["remove_count"], 2)
        self.assertEqual(gzip.decompress(dest.read_bytes()), self.note + b"2")

    def test_invalid_archive_stops_before_pruning(self):
        old, keep = self.snapshot(1), self.snapshot(2)
        damaged = self.snapshot(3, age=9, name="2024-01-02.md.gz")
        for blob in (b"not gzip", gzip.compress(b"abc")[:-3], b""):
            damaged.write_bytes(blob)
            with self.assertRaises(ValueError):
                storage.preview(self.root)
            self.assertTrue(old.exists())
            self.assertTrue(keep.exists())

    def test_second_archive_failure_leaves_all_originals_and_skips_empty_latest(self):
        previous = self.snapshot(1, age=10)
        blanks = self.snapshot(2, age=10, data=b"\r\n")
        first = self.snapshot(1, age=9)
        second = self.snapshot(1, age=8)
        original = storage.write_gzip

        def fail_second(path, data):
            if path == second.with_suffix(".md.gz"):
                raise OSError("Out of space")
            original(path, data)

        view = storage.preview(self.root)
        self.assertEqual(view["compress_count"], 2)
        with patch.object(storage, "write_gzip", side_effect=fail_second), self.assertRaises(OSError):
            storage.apply(self.root, view["token"])
        self.assertTrue(first.with_suffix(".md.gz").exists())
        self.assertTrue(all(p.exists() for p in (first, second, previous, blanks)))
        self.run_plan()
        self.assertTrue(previous.exists() and blanks.exists())
        self.assertFalse(first.exists() or second.exists())
        self.assertEqual(storage.preview(self.root)["reclaim_bytes"], 0)

    def test_no_automatic_cleanup_until_enabled_daily_or_after_disable(self):
        old = self.snapshot(1)
        self.assertIsNone(storage.maintain(str(self.root)))
        self.assertTrue(old.exists())
        self.assertFalse(self.cfg.exists())
        self.run_plan(days=2, automatic=True)
        self.assertEqual(storage.settings(self.root), dict(automatic=True, days=2))
        stale = self.snapshot(1, age=3)
        self.assertIsNone(storage.maintain(str(self.root)))
        self.assertTrue(stale.exists())
        cfg = json.loads(self.cfg.read_bytes())
        cfg.update(last_run=(date.today() - timedelta(days=1)).isoformat())
        self.cfg.write_text(json.dumps(cfg), encoding="utf-8")
        self.assertEqual(storage.maintain(str(self.root))["compress_count"], 1)
        self.assertFalse(stale.exists())
        stale = self.snapshot(2, age=4)
        self.assertFalse(storage.disable(self.root)["automatic"])
        self.assertTrue(stale.exists())
        self.assertIsNone(storage.maintain(self.root))
        self.assertTrue(stale.exists())

    def test_hardlinked_snapshots_are_not_managed(self):
        old, keep = self.snapshot(1), self.snapshot(2)
        external = self.root / "other.md"
        try:
            os.link(keep, external)
        except OSError:
            self.skipTest("Hard links unsupported")
        with self.assertRaises(ValueError):
            storage.preview(self.root)
        self.assertEqual(keep.read_bytes(), external.read_bytes())
        self.assertTrue(old.exists())

    def call(self, *args):
        out = io.StringIO()
        with redirect_stdout(out):
            rc = agent_cli.main(["--vault-dir", str(self.root), *args, "--json"])
        self.assertEqual(rc, 0, out.getvalue()[:500])
        return json.loads(out.getvalue())

    def test_privacy_delete_resumes_with_gzip_and_purges_scan_cache(self):
        for mock in (patch.dict(os.environ, {k: "" for k in os.environ if k.startswith(
                ("CODEX_", "PAGENT_", "AGENT2TOPIC_", "CLAUDE_CODE_", "OPENCODE_"))}),
                patch.object(agent_cli, "run_production_classifier", side_effect=inprocess_classifier)):
            mock.start()
            self.addCleanup(mock.stop)
        for title in ("Erase", "Retain"):
            self.call("append", "--path", "Projects/Alpha/Testing", "--title", title,
                      "--date", "2024-01-01", "--content", title + " evidence. " * 32)
        daily, = (self.root / "Daily_Logs").rglob("*.md")
        entries = json.loads((self.root / "scripts/organizer_metadata.json").read_bytes())["entries"]
        sid = next(s for s, r in entries.items() if r["source_heading"] == "Erase")
        gz = self.snapshot(1, data=daily.read_bytes()).with_suffix(".md.gz")
        self.run_plan(automatic=True)
        self.assertIn("Erase", storage.read_gzip(gz))
        with recording_queue.transaction(self.root) as db:
            db.execute("CREATE TABLE history_scan_cache(key TEXT)")
            db.execute("INSERT INTO history_scan_cache VALUES('old')")
        args = ("privacy", "delete", "--id", sid)
        plan = self.call(*args)
        self.assertEqual(plan["backup_files"], 1)
        with patch.object(storage, "write_gzip", side_effect=SystemExit), self.assertRaises(SystemExit):
            self.call(*args, "--confirm", plan["confirm"])
        with self.assertRaises(ValueError):
            storage.preview(self.root)
        with recording_queue._database(self.root) as db:
            self.assertTrue(visibility.get(db, "job"))
            self.assertEqual(db.execute("SELECT count(*) FROM history_scan_cache").fetchone()[0], 0)
        self.assertEqual(self.call("privacy", "resume")["status"], "ok")
        for text in (storage.read_gzip(gz), daily.read_text(encoding="utf-8")):
            self.assertNotIn(sid, text)
            self.assertNotIn("Erase", text)
            self.assertIn("Retain", text)


if __name__ == "__main__":
    unittest.main()
