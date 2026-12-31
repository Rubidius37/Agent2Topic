from http import HTTPStatus
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
import urllib.error
import urllib.request


ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SCRIPTS_DIR = os.path.join(ROOT_DIR, "scripts")
if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)

from review_ops import DashboardLifecycle, ReviewError  # noqa: E402
from review_ops import ui_language_settings  # noqa: E402
import workspace_viewer  # noqa: E402


PNG_1X1 = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0"
    b"\x00\x00\x03\x01\x01\x00\xc9\xfe\x92\xef\x00\x00\x00\x00IEND\xaeB`\x82"
)


class WorkspaceViewerTests(unittest.TestCase):
    @patch.dict(os.environ, {"AGENT2TOPIC_LANGUAGE": "Auto", "LOG2TOPIC_LANGUAGE": "Auto"})
    def test_dashboard_language_auto_and_overrides(self):
        with tempfile.TemporaryDirectory() as directory:
            settings = os.path.join(directory, "settings.json")
            for tag, expected in (("ko_KR", "ko"), ("Korean_Korea", "ko"), ("kok_IN", "en"),
                                  ("de_DE", "en"), (None, "en")):
                with self.subTest(tag=tag), patch("locale.getlocale", return_value=(tag, None)):
                    self.assertEqual(ui_language_settings(settings), {"language": expected, "language_auto": True})
            Path(settings).write_text('{"ui_language":"ko-KR"}', encoding="utf-8")
            self.assertEqual(ui_language_settings(settings), {"language": "ko", "language_auto": False})
            os.environ["AGENT2TOPIC_LANGUAGE"] = "en"
            self.assertEqual(ui_language_settings(settings), {"language": "en", "language_auto": False})

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.vault = self.temp.name
        os.makedirs(os.path.join(self.vault, "Daily_Logs"))
        os.makedirs(os.path.join(self.vault, "Subject", "Projects", "Alpha"))
        os.makedirs(os.path.join(self.vault, "Topic_Reviews", "Projects", "Alpha"))
        os.makedirs(os.path.join(self.vault, "attachments"))
        os.makedirs(os.path.join(self.vault, "scripts"))

        with open(os.path.join(self.vault, "Classification_Rules.md"), "w", encoding="utf-8") as f:
            f.write("# Rules\n")
        with open(os.path.join(self.vault, "Daily_Logs", "2026-10-18.md"), "w", encoding="utf-8") as f:
            f.write("# Projects\n## Alpha\nDaily log body.\n")
        with open(
            os.path.join(self.vault, "Subject", "Projects", "Alpha", "Alpha.md"),
            "w",
            encoding="utf-8",
        ) as f:
            f.write("# Alpha Subject\nDetailed subject entry.\n")
        with open(
            os.path.join(self.vault, "Topic_Reviews", "Projects", "Alpha", "[리뷰] Alpha.md"),
            "w",
            encoding="utf-8",
        ) as f:
            f.write("# Alpha 리뷰\nReview summary.\n")
        with open(os.path.join(self.vault, "attachments", "diagram.png"), "wb") as f:
            f.write(PNG_1X1)

    def tearDown(self):
        self.temp.cleanup()

    def test_build_workspace_tree_and_read_markdown(self):
        tree = workspace_viewer.build_workspace_tree(self.vault)
        self.assertEqual(tree["status"], "ok")
        self.assertEqual(tree["default_file"], "Topic_Reviews/Projects/Alpha/[리뷰] Alpha.md")
        section_counts = {sec["id"]: sec["count"] for sec in tree["sections"]}
        self.assertEqual(section_counts["Topic_Reviews"], 1)
        self.assertEqual(section_counts["Subject"], 1)
        self.assertEqual(section_counts["Daily_Logs"], 1)
        self.assertEqual(section_counts["Classification_Rules"], 1)

        doc = workspace_viewer.read_workspace_markdown(
            self.vault, "Topic_Reviews/Projects/Alpha/[리뷰] Alpha.md"
        )
        self.assertIn("# Alpha 리뷰", doc["content"])
        self.assertEqual(tree["review_entries"], [])

    def test_onboarding_distinguishes_uninitialized_empty_and_unindexed_vault(self):
        root = Path(self.vault) / "User's notes"
        root.mkdir()
        info = workspace_viewer.build_workspace_tree(root)["onboarding"]
        self.assertFalse(any(info.values()))
        (root / "Classification_Rules.md").write_text("# Rules", encoding="utf-8")
        info = workspace_viewer.build_workspace_tree(root, local=True)["onboarding"]
        self.assertTrue(info["initialized"])
        self.assertFalse(info["has_logs"])
        self.assertFalse(info["indexed"])
        self.assertIn("User''s" if os.name == "nt" else "User'\"'\"'s", info["cli"])
        self.assertNotIn("cli", workspace_viewer._local_cli("unsafe\npath"))
        info = workspace_viewer.build_workspace_tree(self.vault)["onboarding"]
        self.assertTrue(info["has_logs"])
        self.assertFalse(info["indexed"])
        self.assertNotIn("cli", info)

    def test_watch_socket_owns_tab_even_without_unload_event(self):
        class Handler(workspace_viewer.WorkspaceViewerHandler):
            vault_dir = self.vault

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        lifecycle = server.dashboard_lifecycle = DashboardLifecycle(close_delay=0.1)
        lifecycle.attach(server)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.addCleanup(lifecycle.stop)
        url = f"http://127.0.0.1:{server.server_port}/api/session/watch?session_id="
        with urllib.request.urlopen(url + "firsttab", timeout=5) as first:
            self.assertIn(b"retry:", first.readline())
            with urllib.request.urlopen(url + "othertab", timeout=5) as other:
                self.assertIn(b"retry:", other.readline())
                first.close()
                deadline = time.monotonic() + 4
                while len(lifecycle.sessions) > 1 and time.monotonic() < deadline:
                    time.sleep(0.05)
                self.assertEqual(len(lifecycle.sessions), 1)
                self.assertTrue(thread.is_alive())
        thread.join(timeout=5)
        self.assertFalse(thread.is_alive(), "A disconnected tab must not need a close beacon.")

    def test_review_filter_uses_active_files_and_counts_entries_not_paths(self):
        source = "Daily_Logs/2026-10-18.md"
        subject = "Subject/Projects/Alpha/Alpha.md"
        entries = {
            "one": {
                "source_heading": "Pending <entry>",
                "source_path": source,
                "needs_review": True,
                "generated_paths": ["Subject/missing.md", subject.replace("/", "\\")],
            },
            "two": {
                "source_path": source,
                "needs_review": True,
                "generated_paths": ["../outside.md", "Classification_Rules.md"],
            },
            "three": {
                "source_path": "Daily_Logs/missing.md",
                "needs_review": True,
            },
            "other": {"source_path": source, "needs_review": False},
        }
        metadata_path = Path(self.vault, "scripts", "organizer_metadata.json")
        metadata_path.write_text(json.dumps({"entries": entries}), encoding="utf-8")
        rows = workspace_viewer.build_workspace_tree(self.vault)["review_entries"]
        self.assertEqual([row["source_id"] for row in rows], ["one", "two", "three"])
        self.assertEqual([row["path"] for row in rows], [subject, source, None])
        self.assertEqual(rows[0]["title"], "Pending <entry>")
        self.assertEqual(rows[0]["date"], "2026-10-18")

    def test_monthly_folders_and_their_logs_are_newest_first(self):
        for month in ("2025-12", "2026-01"):
            folder = Path(self.vault, "Daily_Logs", month)
            folder.mkdir()
            for day in ("01", "03"):
                (folder / f"{month}-{day}.md").write_text("Entry", encoding="utf-8")

        tree = workspace_viewer.build_workspace_tree(self.vault)
        daily = next(s for s in tree["sections"] if s["id"] == "Daily_Logs")
        folders = [node for node in daily["children"] if node["type"] == "folder"]
        self.assertEqual([folder["name"] for folder in folders], ["2026-01", "2025-12"])
        self.assertEqual(folders[0]["children"][0]["name"], "2026-01-03.md")
        self.assertEqual(daily["count"], 5)

    def test_path_traversal_and_non_markdown_are_rejected(self):
        with self.assertRaises(ReviewError) as ctx:
            workspace_viewer.read_workspace_markdown(self.vault, "../outside.md")
        self.assertIn(ctx.exception.status, (HTTPStatus.BAD_REQUEST, HTTPStatus.FORBIDDEN))

        with self.assertRaises(ReviewError) as ctx2:
            workspace_viewer.read_workspace_markdown(self.vault, "attachments/diagram.png")
        self.assertEqual(ctx2.exception.status, HTTPStatus.BAD_REQUEST)

    def test_http_endpoints_and_session_auto_shutdown(self):
        class BoundHandler(workspace_viewer.WorkspaceViewerHandler):
            pass

        BoundHandler.vault_dir = self.vault
        server = ThreadingHTTPServer(("127.0.0.1", 0), BoundHandler)
        lifecycle = DashboardLifecycle(close_delay=0.15)
        lifecycle.attach(server)
        server.dashboard_lifecycle = lifecycle

        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base_url = f"http://127.0.0.1:{server.server_port}"

        try:
            with urllib.request.urlopen(f"{base_url}/api/version", timeout=5) as resp:
                self.assertEqual(json.load(resp), {"latest": None})
            server.app_version = "1.3.0"
            with patch("a2t_upgrade.version_info", return_value={
                    "update_available": True, "latest_version": "1.4.0",
                    "upgrade_commands": ["a2t upgrade"], "repo": "ignored"}) as check:
                with urllib.request.urlopen(f"{base_url}/api/version?repo=ignored", timeout=5) as resp:
                    self.assertEqual(json.load(resp), {"latest": "1.4.0", "managed": True})
                check.assert_called_once_with("1.3.0", automatic=True)

            # 1. GET /api/tree
            with urllib.request.urlopen(f"{base_url}/api/tree", timeout=5) as resp:
                tree_data = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(tree_data["status"], "ok")
                self.assertTrue(tree_data["onboarding"]["local"])
                self.assertIn("cli", tree_data["onboarding"])
            for headers in ({"X-Forwarded-For": "192.0.2.1"}, {"Origin": "http://localhost:1"}):
                request = urllib.request.Request(base_url + "/api/tree", headers=headers)
                with urllib.request.urlopen(request, timeout=5) as resp:
                    info = json.load(resp)["onboarding"]
                    self.assertFalse(info["local"])
                    self.assertNotIn("cli", info)

            prefs = dict(tree_data["grouping"], visibility=tree_data["visibility"])
            prefs["groups"].append(dict(id="ga", name="Writing", shape=1, color=3))
            request = urllib.request.Request(
                base_url + "/api/groups", data=json.dumps(prefs).encode(),
                headers={"Content-Type": "application/json", "Origin": base_url})
            with self.assertRaises(urllib.error.HTTPError) as rejected:
                urllib.request.urlopen(request, timeout=5)
            self.assertEqual(rejected.exception.code, 403)
            request.add_header("X-A2T-Dashboard", "groups")
            with urllib.request.urlopen(request, timeout=5) as resp:
                self.assertEqual(json.load(resp)["grouping"]["revision"], 1)
            with self.assertRaises(urllib.error.HTTPError) as stale:
                urllib.request.urlopen(request, timeout=5)
            self.assertEqual(stale.exception.code, 409)
            with urllib.request.urlopen(base_url + "/api/tree", timeout=5) as resp:
                self.assertEqual(json.load(resp)["grouping"]["groups"], prefs["groups"])
            for asset in ("groups.css", "groups.js"):
                with urllib.request.urlopen(base_url + "/" + asset, timeout=5) as resp:
                    self.assertTrue(resp.read())

            # 2. GET /api/file
            with urllib.request.urlopen(
                f"{base_url}/api/file?path=Daily_Logs/2026-10-18.md", timeout=5
            ) as resp:
                file_data = json.loads(resp.read().decode("utf-8"))
                self.assertIn("Daily log body.", file_data["content"])

            # 3. GET /workspace/attachments/diagram.png
            with urllib.request.urlopen(
                f"{base_url}/workspace/attachments/diagram.png", timeout=5
            ) as resp:
                self.assertEqual(resp.headers.get("Content-Type"), "image/png")
                self.assertEqual(resp.read(), PNG_1X1)

            # 4. Path traversal via HTTP returns 400/403
            with self.assertRaises(urllib.error.HTTPError) as err:
                urllib.request.urlopen(f"{base_url}/api/file?path=../../secret.md", timeout=5)
            self.assertIn(err.exception.code, (400, 403))

            # 4b. DNS Rebinding (Host: evil.example.com) and Cross-Site GET are blocked with 403
            req_rebind = urllib.request.Request(
                f"{base_url}/api/tree",
                headers={"Host": "evil.example.com:8000"},
                method="GET",
            )
            with self.assertRaises(urllib.error.HTTPError) as rebind_err:
                urllib.request.urlopen(req_rebind, timeout=5)
            self.assertEqual(rebind_err.exception.code, 403)

            req_cross = urllib.request.Request(
                f"{base_url}/api/tree",
                headers={"Sec-Fetch-Site": "cross-site"},
                method="GET",
            )
            with self.assertRaises(urllib.error.HTTPError) as cross_err:
                urllib.request.urlopen(req_cross, timeout=5)
            self.assertEqual(cross_err.exception.code, 403)

            # 5. Open and close session -> server shuts down automatically
            req_open = urllib.request.Request(
                f"{base_url}/api/session/open",
                data=json.dumps({"session_id": "testsession_12345"}).encode("utf-8"),
                headers={"Content-Type": "application/json", "Origin": "http://127.0.0.1"},
                method="POST",
            )
            with urllib.request.urlopen(req_open, timeout=5) as resp:
                self.assertEqual(resp.status, 200)

            req_close = urllib.request.Request(
                f"{base_url}/api/session/close",
                data=json.dumps({"session_id": "testsession_12345"}).encode("utf-8"),
                headers={"Content-Type": "application/json", "Origin": "http://127.0.0.1"},
                method="POST",
            )
            with urllib.request.urlopen(req_close, timeout=5) as resp:
                self.assertEqual(resp.status, 200)

            thread.join(timeout=3.0)
            self.assertFalse(thread.is_alive(), "Server should auto-shutdown after last tab closes.")
        finally:
            lifecycle.stop()
            server.server_close()


if __name__ == "__main__":
    unittest.main()
