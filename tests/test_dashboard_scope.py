"""Dashboard permission choices on temporary, synthetic workspaces."""

from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
import json
import threading
from unittest.mock import patch

from test_career_cases import MonthlyVault
import collection_policy
import dashboard_scope
import recording_queue
from review_ops import ReviewError
import visibility
import workspace_viewer


class DashboardScopeTests(MonthlyVault):
    def tree(self):
        return workspace_viewer.build_workspace_tree(self.root, self.index, local=True)

    def rows(self):
        return {row["source_id"]: row for row in self.tree()["home"]}

    def body(self, *pairs):
        tree = self.tree()
        return dict(visibility=tree["visibility"], scope_revision=tree["onboarding"]["scope_revision"],
                    choices=[dict(source_id=sid, include=include) for sid, include in pairs])

    def apply(self, body):
        return dashboard_scope.update(self.root, self.index, body)

    def reject(self, body, status):
        with self.assertRaises(ReviewError) as error:
            self.apply(body)
        self.assertEqual(error.exception.status, status)

    def test_batch_updates_source_choices_once_and_never_changes_the_journal(self):
        other = self.append("Another record")
        self.cli("privacy", "exclude", "--id", other)
        self.monthly("refresh")
        self.assertTrue(self.file.is_file())
        authored = self.private / "notes.md"
        authored.write_text("Notes", encoding="utf-8")
        original = {p: p.read_bytes() for p in (self.root / "Daily_Logs").rglob("*.md")}
        body = self.body((self.sid, False), (other, True))
        result = self.apply(body)
        self.assertEqual(result, dict(status="ok", visibility=body["visibility"] + 1, changed=2))
        self.assertFalse(self.file.exists())
        self.assertEqual(authored.read_text(encoding="utf-8"), "Notes")
        self.assertEqual({p: p.read_bytes() for p in original}, original)
        rows = self.rows()
        self.assertFalse(rows[self.sid]["eligible"])
        self.assertTrue(rows[self.sid]["can_include"])
        self.assertTrue(rows[other]["eligible"])
        self.assertEqual([r["source_id"] for r in self.monthly()["entries"]], [other])
        self.reject(body, 409)
        self.monthly("refresh")
        self.assertEqual(self.apply(self.body((self.sid, False)))["changed"], 0)
        self.assertTrue(self.file.exists())

    def test_exclusions_and_non_candidates_are_never_overridden(self):
        other = self.append("Session work", "2024-02-20", "--session", "bound")
        ref = collection_policy.key("bound")
        self.cli("privacy", "exclude", "--session-ref", ref)
        self.assertFalse(self.rows()[other]["can_include"])
        self.reject(self.body((self.sid, False), (other, True)), 403)
        self.assertTrue(self.rows()[self.sid]["eligible"])
        held = self.append("Later", "2024-02-22", "--state", "deferred")
        self.assertFalse(self.rows()[held]["can_include"])
        self.reject(self.body((held, True)), 403)
        self.cli("privacy", "exclude", "--topic", "Projects/Alpha")
        self.assertFalse(self.rows()[self.sid]["can_include"])
        self.assertFalse(self.tree()["onboarding"]["in_scope"])
        self.reject(self.body((self.sid, True)), 403)

    def test_session_block_hidden_and_unknown_ids_are_rejected_together(self):
        hidden = self.append("Private", "2024-02-20", "--session", "hidden")
        self.cli("privacy", "block", "--session-ref", collection_policy.key("hidden"))
        self.assertNotIn(hidden, self.rows())
        for sid in (hidden, "fe"*16):
            self.reject(self.body((self.sid, False), (sid, True)), 403)
        self.assertTrue(self.rows()[self.sid]["eligible"])
        with recording_queue._database(self.root) as db:
            before = collection_policy.read(db)
        self.apply(self.body((self.sid, False)))
        with recording_queue._database(self.root) as db:
            self.assertEqual(collection_policy.read(db), before)

    def test_stale_source_and_updated_index_require_an_explicit_reload(self):
        other = self.append("Verification", "2024-02-18")
        body = self.body((self.sid, False), (other, False))
        source = self.root / json.loads(self.index.read_bytes())["entries"][other]["source_path"]
        source.write_text(source.read_text(encoding="utf-8").replace("Verification", "Changed"), encoding="utf-8")
        self.reject(body, 409)
        self.cli("update")
        self.reject(body, 409)
        self.assertEqual(self.tree()["visibility"], body["visibility"])
        self.assertTrue(all(row["eligible"] for row in self.rows().values()))
        self.assertEqual(self.apply(self.body((self.sid, False), (other, False)))["changed"], 2)

    def test_disallow_alternate_index_and_linked_lock_files(self):
        body = self.body((self.sid, False))
        alternate = self.root / "other-index.json"
        alternate.write_bytes(self.index.read_bytes())
        with self.assertRaises(ReviewError):
            dashboard_scope.update(self.root, alternate, body)
        lock = self.root / "scripts" / ".runtime" / "automation.lock"
        copy = self.root / "unrelated"
        try:
            copy.hardlink_to(lock)
        except OSError:
            self.skipTest("Hardlinks not supported on this filesystem.")
        original = copy.read_bytes()
        self.reject(body, 409)
        self.assertEqual(copy.read_bytes(), original)
        self.assertEqual(visibility.revision(self.root), body["visibility"])

    def test_invalid_input_never_writes_a_partial_selection(self):
        body = self.body((self.sid, False))
        pair = body["choices"][0]
        for invalid in (None, [], {}, dict(body, unexpected=True), dict(body, visibility=True),
                        dict(body, scope_revision=0), dict(body, choices=[]),
                        dict(body, choices=[pair, pair]), dict(body, choices=[pair]*1001),
                        dict(body, choices=[dict(pair, include=1)]),
                        dict(body, choices=[dict(pair, topic="Projects")]),
                        dict(body, choices=[pair, dict(pair, source_id="..")])):
            self.reject(invalid, 400)
        with patch("dashboard_scope.privacy_cleanup.invalidate_private", side_effect=OSError()):
            self.reject(body, 409)
        self.assertEqual(visibility.revision(self.root), body["visibility"])
        self.assertTrue(self.rows()[self.sid]["eligible"])

    def test_only_explicit_local_dashboard_actions_allow_changes(self):
        class Handler(workspace_viewer.WorkspaceViewerHandler):
            vault_dir = self.root

            def log_message(self, *args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        origin = f"http://127.0.0.1:{server.server_port}"
        headers = {"Content-Type": "application/json", "Origin": origin, "X-A2T-Dashboard": "onboarding"}
        body = json.dumps(self.body((self.sid, False)))

        def status(request_headers):
            conn = HTTPConnection(*server.server_address, timeout=5)
            try:
                conn.request("POST", "/api/recap/scope", body, request_headers)
                response = conn.getresponse()
                response.read()
                return response.status
            finally:
                conn.close()

        self.assertNotIn("scope_revision", workspace_viewer.build_workspace_tree(self.root)["onboarding"])
        self.assertEqual(status(headers), 403)
        server.dashboard_actions = True
        for changes in ({"X-A2T-Dashboard": ""}, {"Origin": "http://localhost:8000"},
                        {"Sec-Fetch-Site": "cross-site"}, {"X-Forwarded-For": "192.0.2.1"}):
            self.assertEqual(status({**headers, **changes}), 403)
        self.assertEqual(status(headers), 200)
        self.assertEqual(status(headers), 409)
        self.assertFalse(self.rows()[self.sid]["eligible"])
