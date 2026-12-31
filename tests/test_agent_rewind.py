"""Hands-on Agent Rewind contracts, with fictional session directories only."""

from datetime import date, datetime
from hashlib import sha256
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
import agent_rewind as sessions
import collection_policy as policy
import recording_queue
import rewind_preview as preview
import visibility
import workspace_viewer


class AgentRewindTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.codex = self.root / "codex-config"
        self.claude = self.root / "claude-config"
        self.gemini = self.root / ".gemini"
        self.project = self.root / "hidden-parent" / "Azalea"
        self.project.mkdir(parents=True)
        self.vault = self.root / "workspace"
        self.vault.mkdir()
        self.receipts = self.root / "state"
        env = patch.dict(os.environ, CODEX_HOME=str(self.codex), CLAUDE_CONFIG_DIR=str(self.claude),
                         AGENT2TOPIC_LANGUAGE="en")
        env.start()
        self.addCleanup(env.stop)
        home = patch.object(Path, "home", return_value=self.root)
        home.start()
        self.addCleanup(home.stop)
        self.stamp = datetime(2024, 4, 3, 12).astimezone().isoformat()
        clock = patch.object(preview, "date")
        self.today = clock.start().today
        self.today.return_value = date(2024, 12, 31)
        self.addCleanup(clock.stop)

    def app(self, **kwargs):
        return preview.Preview(None, self.vault, "2024", storage=self.receipts, **kwargs)

    def write(self, path, *events):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(json.dumps(event) + "\n" for event in events), encoding="utf8")
        return path

    def claude_user(self, sid="test-id", content="Fix the parser", **changes):
        event = dict(sessionId=sid, timestamp=self.stamp, cwd=str(self.project), isSidechain=False,
                     type="user", userType="external", message=dict(role="user", content=content))
        event.update(changes)
        return event

    def claude_log(self, sid="test-id", *events, **changes):
        path = self.claude / "projects" / "example" / (sid + ".jsonl")
        return self.write(path, dict(type="file-history-snapshot"),
                          self.claude_user(sid, **changes), *events)

    def gemini_log(self, sid="test-id", content="Fix the parser", folder=None, **changes):
        folder = folder or str(self.project)
        root = self.gemini / "tmp" / "example"
        root.mkdir(parents=True, exist_ok=True)
        (root / ".project_root").write_text(folder, encoding="utf8")
        metadata = dict(sessionId=sid, startTime=self.stamp, kind="main",
                        projectHash=sha256(folder.encode()).hexdigest())
        metadata.update(changes)
        return self.write(root / "chats" / ("session-" + sid + ".jsonl"), metadata,
                          dict(type="user", content=content))

    def test_only_catalog_starts_combined_scan(self):
        self.claude_log()
        self.gemini_log()
        with patch.object(sessions, "scan", wraps=sessions.scan) as scan:
            app = self.app()
            self.assertEqual(app.options()["sources"], ["codex", "claude", "gemini"])
            self.assertNotIn("agent", app.options())
            selected = app.profile("work")
            with self.assertRaises(preview.ReviewError):
                selected.play(dict(mode="work", projects=["fake"], year="2024",
                                   language="en", auto_language=False))
            scan.assert_not_called()
            data = selected.catalog("2024")
            self.assertEqual(data["agent_counts"], {"codex": 0, "claude": 1, "gemini": 1})
            self.assertIs(selected, app.profile("work"))
            self.assertEqual(selected.catalog("2024")["projects"], data["projects"])
            self.assertEqual(scan.call_count, 3)
        self.assertFalse(self.receipts.exists())
        self.assertFalse(any(self.vault.iterdir()))

    def test_explicit_copies_never_fall_back_to_default_directories(self):
        self.claude_log()
        self.gemini_log()
        with patch.object(sessions, "scan", wraps=sessions.scan) as scan:
            copy = preview.Preview(self.codex, None, "2024", storage=self.receipts)
            self.assertEqual(copy.options()["sources"], ["codex"])
            result = copy.profile("personal").catalog("2024")
            self.assertEqual(result["projects"], [])
            scan.assert_called_once_with(self.codex, False, agent="codex")
        with patch.object(sessions, "scan", wraps=sessions.scan) as scan:
            copy = self.app(claude_home=self.claude)
            self.assertEqual(copy.options()["sources"], ["claude"])
            result = copy.profile("personal").catalog("2024")
            self.assertEqual(result["agent_counts"], {"codex": 0, "claude": 1, "gemini": 0})
            scan.assert_called_once_with(self.claude, False, agent="claude")
        with self.assertRaises(ValueError):
            self.app(claude_home="")

    def test_mix_uses_one_session_per_agent_local_project_and_day(self):
        self.claude_log("test-id", self.claude_user())
        self.gemini_log(content=[dict(text="Fix the parser")])
        self.write(self.codex / "sessions" / "rollout-test.jsonl",
                   dict(type="session_meta", payload=dict(id="test-id", cwd=str(self.project),
                                                         source="cli", timestamp=self.stamp)),
                   dict(type="event_msg", payload=dict(type="user_message", message="Fix the parser")))
        app = self.app(mode="work")
        rows = app.catalog("2024")
        self.assertEqual(rows["agent_counts"], {"claude": 1, "gemini": 1, "codex": 1})
        self.assertEqual(len(rows["projects"]), 1)
        self.assertEqual(rows["projects"][0]["dates"], ["2024-04-03"] * 3)
        self.assertEqual(rows["projects"][0]["agent_counts"], rows["agent_counts"])
        payload = dict(year="2024", projects=[rows["projects"][0]["key"]],
                       mode="work", language="ko", auto_language=False)
        html = app.play(payload).decode()
        movie = json.loads(html.rsplit("\nplayRewind(", 1)[1].split(");</script>")[0])
        self.assertEqual(movie["record_count"], 3)
        self.assertEqual(movie["active_days"], 1)
        self.assertTrue(movie["sessions"])
        self.assertNotIn("agent", movie)
        self.assertEqual([lead["topic"] for lead in movie["leaders"]], ["Azalea"])
        markup = json.dumps(rows) + html
        for secret in ("test-id", "Fix the parser", "hidden-parent", ".jsonl", "sessionId"):
            self.assertNotIn(secret, markup)
        with self.assertRaises(ValueError):
            app.play(dict(payload, agent="claude"))
        self.today.return_value = date(2025, 1, 1)
        self.assertEqual(self.app(mode="work").state("2024")["status"], "opened")
        self.assertEqual(list(self.receipts.iterdir()), [self.receipts / "2024.json"])
        self.assertEqual(self.app(mode="personal").state("2024")["status"], "locked")

    def test_per_source_receipts_are_still_honored_only_in_the_original_mode(self):
        self.today.return_value = date(2025, 1, 1)
        for index, folder in enumerate(("", "all", "claude", "gemini")):
            year = str(2024 - index)
            self.write(self.receipts / folder / (year + ".json"), {year: year + "-12-24"})
            self.assertEqual(self.app(mode="work").state(year)["status"], "opened")
            self.assertEqual(self.app(mode="personal").state(year)["status"], "locked")
        self.write(self.receipts / "personal" / "all" / "2020.json", {"2020": "2020-12-22"})
        self.assertEqual(self.app(mode="personal").state("2020")["status"], "opened")
        self.assertEqual(self.app(mode="work").state("2020")["status"], "locked")

    def test_claude_only_actual_human_text_and_no_nested_agents(self):
        self.claude_log("ok", content=[dict(type="text", text="Fix the parser")])
        self.claude_log("later", self.claude_user("later"), isMeta=True)
        self.claude_log("family", content="가족 여행 일정을 추천해줘")
        self.claude_log("skip", content="Fix the parser without logging")
        self.claude_log("contact", content="Fix the parser for someone@example.com")
        self.claude_log("compact", isCompactSummary=True)
        self.claude_log("command", content="<command-name>Fix the parser</command-name>")
        self.claude_log("tool", content=[dict(type="tool_result", content="Fix the parser")])
        self.claude_log("image", content=[dict(type="text", text="Fix the parser"), dict(type="image")])
        self.claude_log("sidechain", isSidechain=True)
        self.claude_log("fork", forkedFrom="older")
        self.claude_log("agent-nested")
        self.claude_log("inner/subagents/id")
        self.claude_log("relative", cwd="not/absolute")
        self.claude_log("wrong", self.claude_user("different"), isMeta=True)
        self.claude_log("foreign", self.claude_user("foreign", cwd=str(self.root)), isMeta=True)
        self.claude_log("duplicate").rename(self.claude / "projects" / "example" / "unrelated.jsonl")
        self.claude_log("nonuser", type="assistant")
        self.write(self.claude / "history.jsonl", self.claude_user())
        app = self.app()
        self.assertEqual(app.profile("work").catalog("2024")["agent_counts"]["claude"], 2)
        self.assertEqual(app.profile("personal").catalog("2024")["agent_counts"]["claude"], 3)

    def test_gemini_requires_an_owner_and_rejects_tool_results_and_bad_metadata(self):
        self.gemini_log("ok")
        self.gemini_log("image", content=[{"text": "Fix the parser"}, {"inlineData": {}}])
        self.gemini_log("function", content=[{"functionResponse": {"text": "Fix the parser"}}])
        self.gemini_log("sub", kind="subagent")
        self.gemini_log("bad", projectHash="untrusted")
        self.gemini_log("nested/session-agent")
        app = self.app(mode="work")
        self.assertEqual(app.catalog("2024")["agent_counts"]["gemini"], 1)
        marker = self.gemini / "tmp" / "example" / ".project_root"
        marker.write_text("relative", encoding="utf8")
        self.assertEqual(self.app(mode="work").catalog("2024")["projects"], [])
        marker.unlink()
        self.assertEqual(self.app(mode="work").catalog("2024")["projects"], [])

    def test_gemini_legacy_json_only_when_owned_and_not_migrated(self):
        def legacy(sid, **extra):
            path = self.gemini_log(sid)
            meta, msg = map(json.loads, path.read_text(encoding="utf8").splitlines())
            path.unlink()
            target = path.with_suffix(".json")
            meta.update(messages=[msg])
            meta.update(extra)
            target.write_text(json.dumps(meta, indent=2), encoding="utf8")
            return target

        legacy("valid")
        legacy("sub", kind="subagent")
        legacy("tool", messages=[dict(type="tool", content="Fix the parser")])
        legacy("mixed", messages=[dict(type="user", content=[dict(text="Fix the parser"), {"image": {}}])])
        legacy("resumed")
        self.gemini_log("resumed", content="Fix the parser without logging")
        oversized = legacy("oversized")
        with oversized.open("ab") as file:
            file.truncate(16 * sessions.HEADER_LIMIT + 1)
        app = self.app(mode="work")
        data = app.catalog("2024")
        self.assertEqual(data["agent_counts"], {"codex": 0, "claude": 0, "gemini": 1})
        self.assertEqual(data["counts"]["files"], 6)
        self.assertNotIn("Fix the parser", json.dumps(data))
        marker = self.gemini / "tmp" / "example" / ".project_root"
        marker.unlink()
        self.assertEqual(self.app(mode="work").catalog("2024")["projects"], [])

    def test_hooks_can_exclude_a_single_agent_even_for_a_shared_session_id(self):
        self.claude_log()
        self.gemini_log()
        policy.initialize_mode(self.vault, "work")
        policy.configure(self.vault, "allow", project=self.project, path="Projects/Azalea")
        app = self.app()
        for agent, remaining in (("claude", 1), ("gemini", 0)):
            with recording_queue.transaction(self.vault) as db:
                policy.configure(self.vault, "block-session", session_ref=policy.key(agent + ":test-id"), db=db)
            self.assertEqual(app.catalog("2024")["agent_counts"], {"codex": 0, "claude": 0, "gemini": remaining})

    def test_invalid_headers_and_owners_never_fall_back_to_later_prompts(self):
        path = self.claude_log("large", self.claude_user("large"), content="x" * sessions.HEADER_LIMIT)
        self.assertGreater(path.stat().st_size, sessions.HEADER_LIMIT)
        self.claude_log("long", *[dict(type="progress")] * 1024, self.claude_user("long"), isMeta=True)
        self.assertEqual(self.app(mode="work").catalog("2024")["projects"], [])
        self.gemini_log("other-owner", projectHash="0" * 64)
        self.assertEqual(self.app(mode="work").catalog("2024")["projects"], [])

    def test_revalidate_session_before_reading_prompts(self):
        self.claude_log()
        self.gemini_log()
        claude, _ = sessions.scan(self.claude, agent="claude")
        gemini, _ = sessions.scan(self.gemini, agent="gemini")
        self.assertEqual(len(claude) + len(gemini), 2)
        self.claude_log(cwd=str(self.root))
        self.gemini_log(folder=str(self.root))
        with patch.object(sessions, "_claude_requests") as claude_requests, \
                patch.object(sessions, "_gemini_requests") as gemini_requests:
            self.assertEqual(sessions.screen(claude + gemini, self.vault, "work"), [])
            claude_requests.assert_not_called()
            gemini_requests.assert_not_called()

    @unittest.skipUnless(sys.platform == "win32", "Gemini normalizes Windows project markers")
    def test_gemini_windows_marker_uses_normalized_path_for_policy(self):
        self.gemini_log()
        marker = self.gemini / "tmp" / "example" / ".project_root"
        marker.write_text(str(self.project).lower(), encoding="utf8")
        policy.initialize_mode(self.vault, "work")
        policy.configure(self.vault, "allow", project=self.project, path="Projects/Azalea")
        data = self.app(mode="work").catalog("2024")
        self.assertEqual(data["agent_counts"]["gemini"], 1)

    def test_policy_applies_before_screen_and_again_before_export(self):
        self.claude_log()
        self.gemini_log("other")
        policy.initialize_mode(self.vault, "work")
        app = self.app()
        self.assertEqual(app.options()["mode"], "work")
        with self.assertRaises(preview.ReviewError):
            app.profile("personal")
        with patch.object(sessions, "scan") as scan:
            self.assertTrue(app.catalog("2024")["counts"]["no_projects"])
            scan.assert_not_called()
        policy.configure(self.vault, "allow", project=self.project, path="Projects/Azalea")
        with recording_queue.transaction(self.vault) as db:
            policy.configure(self.vault, "block-session", session_ref=policy.key("test-id"), db=db)
        with patch.object(sessions, "_claude_requests") as read:
            rows = app.catalog("2024")
            self.assertEqual(rows["agent_counts"], {"codex": 0, "claude": 0, "gemini": 1})
            read.assert_not_called()
        with recording_queue.transaction(self.vault) as db:
            visibility.initialize(db)
            db.execute("INSERT INTO privacy_rules VALUES ('topic', ?, 'exclude')",
                       (visibility.topic_keys(["Projects", "Azalea"])[-1],))
        with self.assertRaises(preview.ReviewError):
            app.play(dict(year="2024", mode="work", language="en",
                          projects=[rows["projects"][0]["key"]], auto_language=False))
        self.assertFalse(self.receipts.exists())

    def test_rewind_opens_journal_by_default_without_touching_local_sessions(self):
        with patch.object(workspace_viewer, "main", return_value=0) as viewer, \
                patch.object(preview, "main") as local_preview, patch.object(sessions, "scan") as scan:
            args = ["--vault-dir", str(self.vault), "rewind", "--year", "2026", "--no-browser", "--no-update-check"]
            self.assertEqual(agent_cli.main(args), 0)
            local_preview.assert_not_called()
            scan.assert_not_called()
            viewer.assert_called_once()
            argv = viewer.call_args.args[0]
            self.assertIn("--dashboard", argv)
            self.assertIn("--no-browser", argv)
            self.assertIn("--no-update-check", argv)
            self.assertEqual(argv[argv.index("--year") + 1], "2026")
            self.assertEqual(Path(argv[argv.index("--vault-dir") + 1]), self.vault)
            self.assertEqual(viewer.call_args.kwargs["version"], agent_cli.PAGENT_VERSION)

    def test_legacy_cli_and_explicit_sources(self):
        with patch.object(preview, "main", return_value=0) as launch:
            self.assertEqual(agent_cli.main(["rewind", "--sessions", "--no-browser"]), 0)
            self.assertTrue(launch.call_args.args[0].sessions)
            self.assertFalse(hasattr(launch.call_args.args[0], "agent"))
            self.assertEqual(agent_cli.main(["rewind", "--codex-home", str(self.codex)]), 0)
            self.assertEqual(launch.call_args.args[0].codex_home, str(self.codex))
            self.assertEqual(agent_cli.main(["rewind", "--claude-home", str(self.claude),
                                            "--gemini-home", str(self.gemini), "--no-browser"]), 0)
            options = launch.call_args.args[0]
            self.assertIsNone(options.codex_home)
            self.assertEqual(options.claude_home, str(self.claude))
            self.assertEqual(options.gemini_home, str(self.gemini))

    def test_loopback_catalog_and_movie_without_codex(self):
        self.claude_log()
        with ThreadingHTTPServer(("127.0.0.1", 0), preview.PreviewHandler) as server:
            server.preview = self.app()
            thread = threading.Thread(target=server.serve_forever, kwargs=dict(poll_interval=.01))
            thread.start()

            def post(route, expected=200, **body):
                conn = HTTPConnection(*server.server_address, timeout=5)
                try:
                    conn.request("POST", route, body=json.dumps(body),
                                 headers={"Content-Type": "application/json", "X-A2T-Rewind": "agent"})
                    response = conn.getresponse()
                    self.assertEqual(response.status, expected)
                    return response.read()
                finally:
                    conn.close()

            try:
                info = json.loads(post("/options"))
                self.assertNotIn("agent", info)
                with patch.object(sessions, "scan") as scan:
                    post("/catalog", 400, mode="personal", agent="claude")
                    scan.assert_not_called()
                selected = dict(mode="work", year="2024")
                catalog = json.loads(post("/catalog", **selected))
                self.assertEqual(catalog["agent_counts"], {"codex": 0, "claude": 1, "gemini": 0})
                payload = dict(**selected, projects=[catalog["projects"][0]["key"]],
                               language="en", auto_language=False)
                post("/play", 400, **dict(payload, agent="codex"))
                self.assertIn(b'"record_count":1', post("/play", **payload))
            finally:
                server.shutdown()
                thread.join()
