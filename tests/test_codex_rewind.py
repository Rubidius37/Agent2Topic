"""Synthetic Codex exports only. No access to the user's sessions or opening history."""

from datetime import date, datetime
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import agent_cli
import agent_rewind as codex
import collection_policy as policy
import recording_queue
import rewind_preview as preview
import visibility


class CodexRewindTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        env = patch.dict(os.environ, CODEX_HOME=str(self.home), CLAUDE_CONFIG_DIR=str(self.home / ".claude"),
                         AGENT2TOPIC_LANGUAGE="en")
        env.start()
        self.addCleanup(env.stop)
        home = patch.object(Path, "home", return_value=self.home)
        home.start()
        self.addCleanup(home.stop)
        self.vault = self.home / "vault"
        self.vault.mkdir()
        self.storage = self.home / "receipts"
        self.app = preview.Preview(self.home, self.vault, "2024", storage=self.storage, mode="work")
        clock = patch.object(preview, "date")
        self.today = clock.start().today
        self.today.return_value = date(2024, 12, 31)
        self.addCleanup(clock.stop)

    def log(self, name="one", day="2024-01-01", folder="Azalea", archived=False,
            prompt="Fix the parser", **meta):
        directory = self.home / ("archived_sessions" if archived else "sessions/2024/01/01")
        directory.mkdir(parents=True, exist_ok=True)
        stamp = datetime.fromisoformat(day + "T12:00:00").astimezone().isoformat()
        header = dict(id="session-" + name, cwd=str(self.home / "private-parent" / folder),
                      timestamp=stamp, source="vscode", base_instructions="private-instructions")
        header.update(meta)
        path = directory / ("rollout-" + name + ".jsonl")
        event = dict(type="event_msg", payload=dict(type="user_message", message=prompt))
        path.write_text(json.dumps(dict(type="session_meta", payload=header)) +
                        '\n{"type":"response_item","payload":"never-import-this"}\n' +
                        json.dumps(event) + "\n", encoding="utf8")
        return path

    def choose(self):
        return dict(projects=[p["key"] for p in self.app.catalog("2024")["projects"]],
                    year="2024", mode="work", auto_language=False, language="en")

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
        self.assertTrue(movie["sessions"])
        self.assertNotIn("agent", movie)
        self.assertEqual(movie["calendar_days"], ["2024-12-20"])
        self.assertEqual(movie["record_count"], 1)
        self.assertNotIn("Fix the parser", str(movie))
        self.assertEqual(movie["book_pages"]["Azalea"][0]["branch"], "2024-12")
        self.today.return_value = date(2025, 1, 1)
        self.assertEqual(self.app.state("2024")["status"], "opened")
        self.assertEqual(self.movie(payload)["leaders"][0]["topic"], "Azalea")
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
        folder = self.home / "private-parent" / "Azalea"
        folder.mkdir(parents=True)
        policy.configure(self.vault, "allow", project=folder, path="Projects/Azalea")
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

    def test_no_scan_until_choice_and_separate_personal_receipt(self):
        self.log()
        self.log("two", folder="Orchid", prompt="가족 여행 일정을 추천해줘")
        app = preview.Preview(self.home, None, "2024", storage=self.storage)
        with patch.object(codex, "scan") as scan:
            self.assertIsNone(app.options()["mode"])
            with self.assertRaises(preview.ReviewError):
                app.catalog("2024")
            for invalid in ("private", None, 1, [], "Personal"):
                with self.assertRaises(preview.ReviewError):
                    app.profile(invalid)
            scan.assert_not_called()
        personal = app.profile("personal")
        projects = personal.catalog("2024")["projects"]
        self.assertEqual({p["name"] for p in projects}, {"Orchid", "Azalea"})
        work = app.profile("work")
        visible = work.catalog("2024")["projects"]
        self.assertEqual([p["name"] for p in visible], ["Azalea"])
        request = dict(self.choose(), projects=[p["key"] for p in projects], mode="personal")
        with self.assertRaises(preview.ReviewError):
            work.play(request)
        with self.assertRaises(preview.ReviewError):
            work.play(dict(request, mode="work"))
        with patch.object(self, "app", personal):
            self.assertNotIn("가족 여행", str(self.movie(request)))
        self.assertEqual(personal.state("2024")["status"], "opened")
        self.assertEqual(work.state("2024")["status"], "ready")
        self.assertEqual(json.loads((self.storage / "personal/2024.json").read_text()), {"2024": "2024-12-31"})

    def test_prompt_events_only_no_attachments_or_injected_context(self):
        def append(path, *events):
            with path.open("a", encoding="utf8") as f:
                for event in events:
                    print(json.dumps(event), file=f)

        def message(text, *extra):
            parts = [dict(type="text", text=text), *extra]
            return dict(type="event_msg", payload=dict(type="item_completed",
                        item=dict(type="UserMessage", content=parts)))

        self.log("private", prompt="Build API for contact@example.invalid")
        self.log("secret", prompt="Fix api_key=marker")
        self.log("optout", prompt="Fix code but do not record this")
        self.log("injected", prompt="# AGENTS.md\nFix the tests")
        append(self.log("role", prompt=None), dict(type="response_item", payload=dict(
            role="user", content=[dict(type="input_text", text="Fix tests")])))
        append(self.log("image", prompt=None), message("Fix the code", dict(type="image", image_url="marker")))
        append(self.log("mixed", prompt="Trip ideas?"), message("Fix the parser"))
        for mode in ("work", "personal"):
            app = preview.Preview(self.home, None, "2024", mode=mode, storage=self.storage)
            data = app.catalog("2024")
            self.assertEqual(sum(len(p["dates"]) for p in data["projects"]), 1)
            self.assertNotIn("marker", json.dumps(data))

    def test_protected_scope_cannot_be_overridden_and_pause_prevents_scan(self):
        policy.initialize_mode(self.vault, "work")
        with self.assertRaises(ValueError):
            preview.Preview(self.home, self.vault, "2024", mode="personal", storage=self.storage)
        app = preview.Preview(self.home, self.vault, "2024", storage=self.storage)
        with self.assertRaises(preview.ReviewError):
            app.profile("personal")
        with patch.object(codex, "scan") as scan:
            self.assertTrue(app.catalog("2024")["counts"]["no_projects"])
            scan.assert_not_called()
        policy.configure(self.vault, "pause")
        with patch.object(codex, "scan") as scan:
            self.assertTrue(app.catalog("2024")["counts"]["paused"])
            scan.assert_not_called()

    def test_global_pause_and_changed_headers_prevent_prompt_screening(self):
        self.log()
        starts, _ = codex.scan(self.home)
        self.log(folder="Changed")
        with patch.object(codex, "_requests") as read:
            self.assertEqual(codex.screen(starts, None, "personal"), [])
            read.assert_not_called()
        with recording_queue.transaction(self.vault) as db:
            visibility.initialize(db)
            visibility.put(db, "pause_all", True)
        with patch.object(codex, "scan") as scan:
            self.assertTrue(self.app.catalog("2024")["counts"]["paused"])
            scan.assert_not_called()

    def test_loopback_routes_are_isolated(self):
        self.log()
        with ThreadingHTTPServer(("127.0.0.1", 0), preview.PreviewHandler) as server:
            server.preview = self.app
            thread = threading.Thread(target=server.serve_forever, kwargs=dict(poll_interval=.01))
            thread.start()

            def request(path, status, headers=None, body="{}"):
                conn = HTTPConnection(*server.server_address, timeout=4)
                try:
                    if headers is None:
                        conn.request("GET", path)
                    else:
                        conn.request("POST", path, body, {"Content-Type": "application/json", **headers})
                    response = conn.getresponse()
                    self.assertEqual(response.status, status)
                    self.assertNotIn(b"never-import-this", response.read())
                    if status == 200 and path == "/catalog":
                        self.assertEqual(response.getheader("Cache-Control"), "no-store")
                finally:
                    conn.close()

            try:
                safe = {"X-A2T-Rewind": "agent"}
                request("/", 200)
                request("/api/file", 404)
                request("/catalog", 404)
                request("/catalog", 403, {})
                request("/catalog", 403, {"X-A2T-Rewind": "codex"}, '{"mode":"work"}')
                request("/catalog", 403, {**safe, "Host": "example.com"})
                request("/catalog", 403, {**safe, "Origin": "http://127.0.0.1:1"})
                request("/catalog", 403, {**safe, "Sec-Fetch-Site": "cross-site"})
                request("/options", 200, safe)
                request("/catalog", 409, safe)
                request("/catalog", 409, safe, '{"mode":"personal"}')
                request("/catalog", 200, safe, '{"mode":"work"}')
                request("/api/update", 404, safe)
                request("/play", 400, safe, '{"mode":"work"}')
            finally:
                server.shutdown()
                thread.join()
