"""Storage actions are scoped to a local dashboard and the requested workspace."""
from contextlib import redirect_stdout
from http.server import ThreadingHTTPServer
import io
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import agent_cli
import workspace_storage as storage
import workspace_viewer


class WorkspaceStorageTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.vault = Path(tmp.name).resolve() / "Workspace"
        self.backups = self.vault / "scripts/source_id_backups/automatic"

    def make(self, name, size):
        path = self.vault / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x" * size)
        return path

    def cli(self, *args, code=0):
        output = io.StringIO()
        with redirect_stdout(output):
            status = agent_cli.main(["--vault-dir", str(self.vault), "storage", *args, "--json"])
        self.assertEqual(status, code, output.getvalue()[:200])
        return json.loads(output.getvalue())

    def fill(self):
        for n in ("110000", "120000"):
            self.make(self.backups / ("20240102_" + n + "_000000/Daily_Logs/2024-01-02.md"), 1000)

    def test_sizes_exclude_code_and_private_paths_and_do_not_read_source_logs(self):
        with patch.object(storage, "sources", side_effect=AssertionError):
            self.assertEqual(self.cli()["total_bytes"], 0)
            self.assertFalse(self.vault.exists())
            for name, size in [("Daily_Logs/secret-name.md", 10), ("Topic_Reviews/a.md", 11),
                               ("Subject/a.md", 12), ("scripts/organizer_metadata.json", 13),
                               ("attachments/asset.png", 14), ("scripts/.runtime/recordings/file", 15),
                               ("scripts/source_id_backups/rebuild/a.md.gz", 16),
                               ("scripts/thirdparty.py", 100), ("private-folder/secret-name", 200)]:
                self.make(name, size)
            data = self.cli()
        self.assertEqual(data["total_bytes"], sum(range(10,17)))
        self.assertEqual(data["categories"]["backups"], {"bytes": 16, "files": 1})
        self.assertNotIn("secret-name", json.dumps(data))

    def test_dedicated_log_sizes_no_contents_or_names_in_response(self):
        home = self.vault.parent / "profile"
        for name in (".codex/sessions/rollout-private.jsonl", ".codex/archived_sessions/rollout-private.jsonl.zst",
                     ".codex/config.toml", ".claude/projects/sample/private.jsonl",
                     ".gemini/tmp/sample/chats/session-private.json", ".crush/crush.db",
                     ".pi/agent/sessions/private.jsonl",
                     ".local/share/amp/threads/private.json"):
            self.make(home / name, 123)
        with patch.dict(os.environ, CODEX_HOME="", CLAUDE_CONFIG_DIR=""), patch.object(Path, "home", return_value=home), \
                patch.object(Path, "open", side_effect=AssertionError):
            result = storage.sources()
        self.assertEqual(result["codex"], dict(bytes=246, files=2, compressed_bytes=123))
        self.assertEqual(result["claude"]["bytes"], 123)
        self.assertEqual(result["gemini"]["bytes"], 123)
        for agent in ("crush", "pi", "amp"):
            self.assertEqual(result[agent]["bytes"], 123)
        self.assertNotIn("private", json.dumps(result))
        self.assertFalse(self.vault.exists())

    def test_cli_requires_exact_scope_and_does_not_change_policy_by_default(self):
        self.fill()
        plan = self.cli("clean", "--days", "14")
        self.assertTrue(plan["preview"])
        self.assertEqual(plan["remove_count"], 1)
        self.assertEqual(len(list(self.backups.rglob("*.md"))), 2)
        self.cli("clean", "--confirm", plan["token"], code=1)
        self.cli("clean", "--days", "14", "--automatic", "--confirm", plan["token"], code=1)
        self.cli("clean", "--days", "0", code=1)
        self.cli("clean", "--sources", code=1)
        self.cli("show", "--confirm", plan["token"], code=1)
        self.assertEqual(len(list(self.backups.rglob("*.md"))), 2)
        saved = self.cli("clean", "--days", "14", "--confirm", plan["token"])
        self.assertFalse(saved["preview"])
        self.assertEqual(self.cli()["policy"], {"days":7, "automatic":False})
        self.assertEqual(self.cli()["categories"]["backups"]["bytes"], 2000 - saved["reclaim_bytes"])
        self.assertEqual(self.cli("clean")["reclaim_bytes"], 0)

    def test_http_restricts_preview_and_apply_to_one_local_dashboard(self):
        self.fill()

        class Handler(workspace_viewer.WorkspaceViewerHandler):
            vault_dir = str(self.vault)

            def log_message(self, *args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        server.storage_lock = threading.Lock()
        server.storage_preview = None
        server.dashboard_actions = False
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        base = f"http://127.0.0.1:{server.server_port}"

        def post(method, code=200, *, origin=base, **body):
            headers = {"Content-Type": "application/json", "X-A2T-Dashboard": "onboarding", "Origin":origin}
            req = Request(base + "/api/storage/" + method, data=json.dumps(body).encode(), headers=headers)
            try:
                with urlopen(req, timeout=5) as res:
                    self.assertEqual(res.status, code)
                    return json.load(res)
            except HTTPError as exc:
                exc.close()
                self.assertEqual(exc.code, code)

        post("show", 403)
        server.dashboard_actions = True
        post("show", 403, origin="http://invalid.example")
        post("sources", 409, path="elsewhere")
        post("preview", 409, days=True, automatic=True)
        post("preview", 409, days=7, automatic=1)
        post("apply", 409, token="unknown")
        self.assertEqual(post("show")["total_bytes"], 2000)
        preview = post("preview", days=7, automatic=True)
        self.assertEqual(len(list(self.backups.rglob("*.md"))), 2)
        with patch("workspace_storage.time.monotonic", return_value=server.storage_preview[0] + 901):
            post("apply", 409, token=preview["token"])
        preview = post("preview", days=7, automatic=True)
        post("apply", token=preview["token"])
        post("apply", 409, token=preview["token"])
        self.assertTrue(post("show")["policy"]["automatic"])
        post("disable")
        self.assertFalse(post("show")["policy"]["automatic"])
        self.assertEqual(len(list(self.backups.rglob("*.md.gz"))), 1)


if __name__ == "__main__":
    unittest.main()
