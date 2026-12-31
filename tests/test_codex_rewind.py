"""Synthetic Codex exports only. No access to the user's sessions or opening history."""

from datetime import date, datetime
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import agent_cli
import codex_rewind as codex
import collection_policy as policy
import recording_queue
import rewind_preview as preview
import visibility


class CodexRewindTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.vault = self.home / "vault"
        self.vault.mkdir()
        self.storage = self.home / "receipts"
        self.app = preview.Preview(self.home, self.vault, "2024", storage=self.storage)
        clock = patch.object(preview, "date")
        self.today = clock.start().today
        self.today.return_value = date(2024, 12, 31)
        self.addCleanup(clock.stop)

    def log(self, name="one", day="2024-01-01", folder="Azalea", archived=False, **meta):
        directory = self.home / ("archived_sessions" if archived else "sessions/2024/01/01")
        directory.mkdir(parents=True, exist_ok=True)
        stamp = datetime.fromisoformat(day + "T12:00:00").astimezone().isoformat()
        header = dict(id="session-" + name, cwd=str(self.home / "private-parent" / folder),
                      timestamp=stamp, source="vscode", base_instructions="private-instructions")
        header.update(meta)
        path = directory / ("rollout-" + name + ".jsonl")
        path.write_text(json.dumps(dict(type="session_meta", payload=header)) +
                        '\n{"type":"response_item","payload":"never-import-this"}\n', encoding="utf8")
        return path

    def choose(self):
        return dict(projects=[p["key"] for p in self.app.catalog("2024")["projects"]],
                    year="2024", anonymous=True, auto_language=False, language="en")

    def movie(self, selection):
        raw = self.app.play(selection).decode()
        for token in ("private-instructions", "never-import-this", "session-one", "private-parent"):
            self.assertNotIn(token, raw)
        return json.loads(raw.rsplit("\nplayRewind(", 1)[1].split(");</script>")[0])

    def test_cli_without_vault_and_no_implicit_archive(self):
        with patch.object(preview, "main", return_value=0) as launch:
            self.assertEqual(agent_cli.main(["rewind", "--codex-home", str(self.home), "--no-browser"]), 0)
            options = launch.call_args.args[0]
            self.assertTrue(options.no_browser)
            self.assertEqual(options.port, 0)
            self.assertFalse(options.include_archived)
            self.assertEqual(Path(options.codex_home), self.home)
        for value in (None, 2024, "0000", "../2", "２０２４"):
            with self.assertRaises(ValueError):
                preview.checked_year(value)

    def test_filter_dedup_and_local_calendar(self):
        stamp = "2024-12-31T22:30:00Z"
        self.log(timestamp=stamp, session_id="alias")
        self.log("second", timestamp=stamp, session_id="alias", source="cli")
        self.log("child", source={"subagent": {}})
        self.log("fork", forked_from_id="parent")
        self.log("batch", source="exec")
        self.log("child2", agent_path="worker")
        self.log("past", archived=True)
        rows, counts = codex.scan(self.home)
        self.assertEqual(counts, dict(files=6, duplicate=1, noninteractive=4))
        self.assertEqual([s.day for s in rows], [datetime.fromisoformat(stamp[:-1] + "+00:00")
                                                .astimezone().date().isoformat()])
        self.assertIn(policy.key("alias"), rows[0].refs)
        self.assertEqual(len(codex.scan(self.home, True)[0]), 2)

    def test_skip_bad_or_overlong_headers_never_search_chat(self):
        path = self.log()
        path.write_bytes(b'{"type":"response_item"}\n' + path.read_bytes())
        self.log("bad").write_bytes(b"{")
        self.log("long").write_bytes(b" " * (codex.HEADER_LIMIT + 1))
        self.log("relative", cwd="../secrets")
        self.log("network", cwd=r"\\host\share\other")
        self.log("naive", timestamp="2024-01-01")
        self.assertEqual(codex.scan(self.home), ([], dict(files=6, invalid=6)))

    def test_compression_optional_and_skips_reported(self):
        path = self.log()
        zpath = path.with_suffix(".jsonl.zst")
        zpath.write_bytes(b"invalid")
        with patch.object(codex, "zstd", None):
            self.assertEqual(codex.scan(self.home)[1], dict(files=2, compressed=1))
        if codex.zstd:
            self.assertEqual(codex.scan(self.home)[1]["invalid"], 1)
            zpath.write_bytes(codex.zstd.compress(path.read_bytes()))
            self.assertEqual(codex.scan(self.home)[1], dict(files=2, duplicate=1))

    def test_no_symlink_following(self):
        path = self.log()
        with patch.object(codex, "_linked", side_effect=lambda p: p == path):
            self.assertEqual(codex.scan(self.home)[0], [])
        with patch.object(codex, "_linked", side_effect=lambda p: p.name == "2024"):
            self.assertEqual(codex.scan(self.home)[1], {})

    def test_catalog_names_are_safe_and_unique(self):
        self.log()
        self.log("other", folder="nested/Azalea")
        self.log("user", folder="Users/FakeUser")
        self.log("markup", folder="<script>")
        catalog = self.app.catalog("2024")
        names = [p["name"] for p in catalog["projects"]]
        self.assertCountEqual(names, ["Azalea", "Azalea (2)", None, None])
        for token in ("FakeUser", "private-parent", "session-one", "never-import-this", "script>"):
            self.assertNotIn(token, json.dumps(catalog))
        self.assertFalse(self.storage.exists())
        self.assertFalse(any(self.vault.iterdir()))

    def test_december_window_annual_totals_and_replay(self):
        original = self.log(day="2024-12-20")
        before = original.read_bytes()
        self.log("late", day="2024-12-31")
        self.today.return_value = date(2024, 12, 19)
        payload = self.choose()
        self.assertEqual(len(self.app.catalog("2024")["projects"][0]["dates"]), 2)
        with self.assertRaises(preview.ReviewError):
            self.app.play(payload)
        self.assertFalse(self.storage.exists())
        self.today.return_value = date(2024, 12, 20)
        movie = self.movie(payload)
        self.assertTrue(movie["codex"])
        self.assertEqual(movie["calendar_days"], ["2024-12-20"])
        self.assertEqual(movie["record_count"], 1)
        self.assertNotIn("Azalea", str(movie))
        self.assertEqual(movie["book_pages"]["Project 01"][0]["branch"], "2024-12")
        self.today.return_value = date(2025, 1, 1)
        self.assertEqual(self.app.state("2024")["status"], "opened")
        self.assertEqual(self.movie(dict(payload, anonymous=False))["leaders"][0]["topic"], "Azalea")
        self.assertEqual(json.loads((self.storage / "2024.json").read_text()), {"2024": "2024-12-20"})
        self.assertEqual(before, original.read_bytes())
        self.assertFalse(any(self.vault.iterdir()))

    def test_read_only_receipt_keeps_playback_until_server_exit(self):
        self.log()
        payload = self.choose()
        with patch.object(preview, "atomic_write_json", side_effect=PermissionError):
            self.assertEqual(self.movie(payload)["record_count"], 1)
        self.assertTrue(self.app.catalog("2024")["temporary"])
        self.today.return_value = date(2025, 1, 1)
        self.assertEqual(self.app.state("2024")["status"], "opened")
        fresh = preview.Preview(self.home, self.vault, "2024", storage=self.storage)
        self.assertEqual(fresh.state("2024")["status"], "locked")

    def test_bad_selection_or_post_cutoff_only_does_not_open(self):
        self.log(day="2024-12-21")
        payload = self.choose()
        for changes in ({}, {"projects": []}, {"projects": payload["projects"] * 2},
                        {"projects": ["stale"]}, {"anonymous": 1}, {"language": "xx"}, {"raw": True}):
            with self.assertRaises((ValueError, preview.ReviewError)):
                self.app.play(dict(payload, **changes))
        self.assertFalse(self.storage.exists())

    def test_recheck_selected_sessions_and_scopes(self):
        self.log()
        self.log("two")
        payload = self.choose()
        with recording_queue.transaction(self.vault) as db:
            policy.configure(self.vault, "block-session", session_ref=policy.key("session-one"), db=db)
        with self.assertRaises(preview.ReviewError) as err:
            self.app.play(payload)
        self.assertEqual(err.exception.status, 409)
        self.assertFalse(self.storage.exists())
        self.assertEqual(len(self.app.catalog("2024")["projects"][0]["dates"]), 1)
        with recording_queue.transaction(self.vault) as db:
            visibility.initialize(db)
            db.execute("INSERT INTO privacy_rules VALUES ('topic', ?, 'exclude')",
                       (visibility.topic_keys(["Projects", "Azalea"])[-1],))
        self.assertEqual(self.app.catalog("2024")["projects"], [])

    def test_allow_project_pause_and_block_parent(self):
        folder = self.home / "private-parent" / "Azalea"
        folder.mkdir(parents=True)
        self.log()
        self.log("two", folder="Magnolia")
        policy.configure(self.vault, "allow", project=folder, path="Projects/Azalea")
        self.assertEqual([p["name"] for p in self.app.catalog("2024")["projects"]], ["Azalea"])
        policy.configure(self.vault, "pause")
        self.assertEqual(self.app.catalog("2024")["projects"], [])
        with recording_queue.transaction(self.vault) as db:
            policy.configure(self.vault, "resume", db=db)
            policy.configure(self.vault, "block-project", project=folder.parent, db=db)
        self.assertEqual(self.app.catalog("2024")["projects"], [])

    def test_loopback_routes_are_isolated(self):
        self.log()
        with ThreadingHTTPServer(("127.0.0.1", 0), preview.PreviewHandler) as server:
            server.preview = self.app
            thread = threading.Thread(target=server.serve_forever, kwargs=dict(poll_interval=.01))
            thread.start()

            def request(path, status, headers=None):
                conn = HTTPConnection(*server.server_address, timeout=4)
                try:
                    if headers is None:
                        conn.request("GET", path)
                    else:
                        conn.request("POST", path, "{}", {"Content-Type": "application/json", **headers})
                    response = conn.getresponse()
                    self.assertEqual(response.status, status)
                    self.assertNotIn(b"never-import-this", response.read())
                    if status == 200 and path == "/catalog":
                        self.assertEqual(response.getheader("Cache-Control"), "no-store")
                finally:
                    conn.close()

            try:
                safe = {"X-A2T-Rewind": "codex"}
                request("/", 200)
                request("/api/file", 404)
                request("/catalog", 404)
                request("/catalog", 403, {})
                request("/catalog", 403, {**safe, "Host": "example.com"})
                request("/catalog", 403, {**safe, "Origin": "http://127.0.0.1:1"})
                request("/catalog", 403, {**safe, "Sec-Fetch-Site": "cross-site"})
                request("/catalog", 200, safe)
                request("/api/update", 404, safe)
                request("/play", 400, safe)
            finally:
                server.shutdown()
                thread.join()
