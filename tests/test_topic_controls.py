"""Privacy workflow integration tests. Only synthetic, disposable vaults."""

from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from test_agent_cli import RULES, agent_cli, inprocess_classifier
import privacy_cleanup
import recording_queue
import visibility
import workspace_viewer as viewer


class PrivacyTests(unittest.TestCase):
    topic = "Projects/Alpha/Testing"
    other = "Projects/Alpha/Planning"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.rules = self.root / "Classification_Rules.md"
        self.rules.write_text(RULES + "| Projects | AlphaBeta | Planning | | | |\n", encoding="utf-8")
        self.state = self.root / "scripts"
        self.index = self.state / "organizer_metadata.json"
        for mock in (patch.dict(os.environ, {k: "" for k in os.environ if k.startswith(
                ("CODEX_", "PAGENT_", "AGENT2TOPIC_", "CLAUDE_CODE_", "OPENCODE_"))}),
                patch.object(agent_cli, "run_production_classifier", side_effect=inprocess_classifier)):
            mock.start()
            self.addCleanup(mock.stop)

    def call(self, *args, code=0):
        output = io.StringIO()
        with redirect_stdout(output):
            result = agent_cli.main(["--vault-dir", str(self.root), *args, "--json"])
        self.assertEqual(result, code, output.getvalue()[:500])
        return json.loads(output.getvalue())

    def append(self, text, *args, topic=None):
        self.call("append", "--path", topic or self.topic, "--title", text, "--date", "2026-01-02",
                  "--content", text + " evidence.", *args)
        return next(s for s, r in self.entries().items() if r["source_heading"] == text)

    def entries(self):
        return json.loads(self.index.read_bytes())["entries"]

    def daily(self):
        return next((self.root / "Daily_Logs").rglob("*.md"))

    def preview(self, *args):
        output = self.call("privacy", *args)
        self.assertEqual(output["status"], "preview")
        return output

    def apply(self, *args):
        preview = self.preview(*args)
        return self.call("privacy", *args, "--confirm", preview["confirm"])

    def test_recap_legacy_opt_in_and_parent_exclusion(self):
        sid = self.append("Legacy")
        self.assertEqual(self.call("search", "--for-recap")["total_matches"], 0)
        self.call("privacy", "include", "--id", sid)
        self.assertEqual(self.call("search", "--for-recap")["total_matches"], 1)
        self.call("privacy", "exclude", "--topic", "Projects/Alpha")
        self.append("New")
        self.assertEqual(self.call("search", "--for-recap", "--deep")["total_matches"], 0)
        self.assertEqual(self.call("search")["total_matches"], 2)
        rows = self.call("privacy", "list")["scopes"]
        self.assertTrue(next(x for x in rows if x["value"] == self.topic)["inherited_exclusion"])

    def test_session_block_mixed_day_and_viewer(self):
        hidden = self.append("Secret", "--session", "opaque-session")
        visible = self.append("Visible")
        before = self.daily().read_bytes()
        ref = next(r["value"] for r in self.call("privacy", "list")["scopes"] if r["kind"] == "session")
        self.call("privacy", "block", "--session-ref", ref)
        self.assertEqual(self.daily().read_bytes(), before)
        self.assertEqual(set(self.entries()), {visible})
        rel = self.daily().relative_to(self.root).as_posix()
        daily = viewer.read_workspace_markdown(self.root, rel)["content"]
        self.assertIn("Visible", daily)
        self.assertNotIn("Secret", daily)
        for output in (self.call("search", "--deep"), self.call("context", "--topic", self.topic),
                       self.call("status"), viewer.build_workspace_tree(self.root),
                       self.call("source", "--id", hidden, code=1)):
            self.assertNotIn("Secret", json.dumps(output))
        with self.assertRaises(viewer.ReviewError):
            viewer.read_workspace_markdown(self.root, "scripts/private.md")
        for root in ("Subject", "Topic_Reviews"):
            for file in (self.root / root).rglob("*.md"):
                self.assertNotIn(b"Secret", file.read_bytes())
        self.call("privacy", "unblock", "--session-ref", ref)
        self.assertEqual(set(self.entries()), {visible, hidden})

    def test_existing_policy_block_covers_descendants_not_similar_names(self):
        self.append("Hide")
        other = self.append("Public", topic="Projects/AlphaBeta/Planning")
        self.call("policy", "block-topic", "--path", "Projects/Alpha")
        self.call("update")
        self.assertEqual(set(self.entries()), {other})
        self.assertEqual(self.call("search", "--query", "Hide")["total_matches"], 0)
        self.assertEqual(self.call("append", "--path", self.topic, "--content", "No")["status"], "skipped")

    def test_same_day_delete_confirm_and_backups(self):
        sid = self.append("ToRemove", "--session", "known", "--task-id", "one")
        other = self.append("Other", topic=self.other)
        backup = self.state / "source_id_backups" / "automatic" / "batch" / "Daily_Logs" / self.daily().name
        backup.parent.mkdir(parents=True)
        backup.write_bytes(self.daily().read_bytes())
        scope = ("delete", "--session-ref", agent_cli.policy.key("known"))
        info = self.preview(*scope)
        self.assertEqual(info["source_ids"], [sid])
        self.assertEqual(info["backup_files"], 1)
        self.assertEqual(info["unknown_session_count"], 1)
        self.call("privacy", *scope, "--confirm", info["confirm"])
        self.assertEqual(set(self.entries()), {other})
        for file in (self.daily(), backup):
            self.assertNotIn(b"ToRemove", file.read_bytes())
            self.assertIn(other.encode(), file.read_bytes())
        self.assertIsNone(recording_queue.task_status(self.root, "one"))
        self.append("Later", "--session", "known")

    def test_confirmation_expires_on_source_or_policy_changes(self):
        sid = self.append("Original")
        scope = ("delete", "--id", sid)
        token = self.preview(*scope)["confirm"]
        self.daily().write_bytes(self.daily().read_bytes().replace(b"Original", b"New title"))
        self.call("privacy", *scope, "--confirm", token, code=1)
        token = self.preview(*scope)["confirm"]
        self.call("privacy", "exclude", "--topic", self.topic)
        self.call("privacy", *scope, "--confirm", token, code=1)
        self.assertIn(b"New title", self.daily().read_bytes())

    def test_resume_after_interrupted_last_record_and_block(self):
        sid = self.append("Interrupted")
        scope = ("delete-block", "--topic", "Projects")
        token = self.preview(*scope)["confirm"]
        with patch.object(privacy_cleanup, "atomic_write_text", side_effect=SystemExit):
            with self.assertRaises(SystemExit):
                self.call("privacy", *scope, "--confirm", token)
        self.call("search", code=1)
        self.call("update", code=1)
        self.call("recover", code=1)
        with self.assertRaises(viewer.ReviewError):
            viewer.build_workspace_tree(self.root)
        with recording_queue._database(self.root) as db:
            self.assertNotIn("Interrupted", json.dumps(visibility.get(db, "job")))
            self.assertTrue(agent_cli.policy.read(db)["topics"])
        self.assertEqual(self.call("privacy", "resume")["status"], "ok")
        self.assertFalse(self.entries())
        for name in ("Subject", "Topic_Reviews"):
            self.assertFalse(list((self.root / name).rglob("*.md")))
        self.assertNotIn(sid.encode(), self.daily().read_bytes())
        self.call("privacy", "unblock", "--topic", "Projects")
        self.assertFalse(self.entries())

    def test_shared_detachment_and_full_deletion(self):
        sid = self.append("Shared")
        self.call("classify", "--source-id", sid, "--path", self.topic, "--path", "Knowledge/Architecture")
        scope = ("detach", "--topic", "Knowledge")
        self.assertEqual(self.preview(*scope)["shared_count"], 1)
        self.apply(*scope)
        self.assertIn(b"Shared", self.daily().read_bytes())
        self.assertEqual(visibility.paths(self.entries()[sid]), [tuple(self.topic.split("/"))])
        self.apply("delete", "--topic", self.topic)
        self.assertNotIn(b"Shared", self.daily().read_bytes())

    def test_deleted_correction_does_not_revive_previous_decision(self):
        old = self.append("Earlier", "--kind", "decision")
        new = self.append("Correction", "--supersedes", old)
        self.apply("delete", "--id", new)
        self.assertEqual(self.call("source", "--id", old)["state"], "superseded")
        self.assertEqual(self.call("search", "--deep", "--sort", "decision")["total_matches"], 0)

    def test_protected_session_recap_eligibility_and_future_block(self):
        import codex_hooks
        session = "thread-sample"
        os.environ["CODEX_THREAD_ID"] = session
        self.call("policy", "allow", "--project", os.getcwd(), "--path", "Projects")
        event = dict(hook_event_name="UserPromptSubmit", session_id=session, cwd=os.getcwd(),
                     turn_id="1", prompt="Fix the parser")
        codex_hooks.handle_event(self.root, event)
        args = ("append", "--path", self.topic, "--content", "Fixed the parser.")
        sid = self.call(*args)["source_id"]
        self.assertEqual(self.call("search", "--for-recap")["total_matches"], 1)
        self.call("privacy", "exclude", "--current-session")
        self.assertEqual(self.call("search", "--for-recap")["total_matches"], 0)
        self.call("privacy", "include", "--current-session")
        self.assertEqual(self.call("search", "--for-recap")["total_matches"], 1)
        self.call("privacy", "block", "--current-session")
        codex_hooks.handle_event(self.root, dict(event, turn_id="2"))
        self.assertEqual(self.call(*args)["status"], "skipped")
        self.assertNotIn(sid, self.entries())
        self.apply("delete", "--current-session")
        self.call("privacy", "unblock", "--current-session")
        self.assertFalse(self.entries())
        with recording_queue._database(self.root) as db:
            for table in ("codex_turns", "recordings", "collection_origins"):
                self.assertEqual(db.execute("SELECT COUNT(*) FROM " + table).fetchone()[0], 0)

    def test_pending_only_erasure_rejects_task_replay(self):
        payload = dict(raw_category_path=self.topic, content="Pending canary", session="future")
        recording_queue.reserve(self.root, "pending01", payload, "2026-01-01")
        info = self.apply("delete", "--topic", "Projects/Alpha")
        self.assertEqual(info["source_count"], 0)
        self.assertEqual(info["pending_count"], 1)
        self.assertIsNone(recording_queue.task_status(self.root, "pending01"))
        with self.assertRaises(agent_cli.policy.Denied):
            recording_queue.reserve(self.root, "pending01", payload, "2026-01-01")

    def test_preserve_edited_and_shared_assets_and_invalidate_managed_private_outputs(self):
        asset = self.root / "attachments" / "shared.png"
        asset.parent.mkdir()
        asset.write_bytes(b"sample")
        for title, topic in (("Secret", self.topic), ("Other", self.other)):
            self.call("append", "--path", topic, "--title", title, "--content", "![Image](shared.png)")
        entry = next(r for r in self.entries().values() if r["source_heading"] == "Secret")
        edited = self.root / entry["generated_paths"][0]
        edited.write_bytes(edited.read_bytes() + b"\nManual note")
        private = self.root / "Career" / "private"
        private.mkdir(parents=True)
        manual = private / "manual.md"
        manual.write_bytes(b"Do not remove")
        draft = private / "draft.json"
        draft.write_text(json.dumps(dict(generator="a2t", kind="draft", payload="secret",
                                         digest=visibility.digest("secret"))), encoding="utf-8")
        info = self.apply("delete", "--topic", self.topic)
        self.assertEqual(info["status"], "partial")
        self.assertEqual(info["shared_attachments"], 1)
        self.assertEqual(info["preserved_documents"], 1)
        self.assertTrue(asset.is_file() and manual.is_file())
        self.assertIn(b"Manual note", edited.read_bytes())
        self.assertFalse(draft.exists())
        with self.assertRaises(viewer.ReviewError):
            viewer.read_workspace_markdown(self.root, entry["generated_paths"][0])
        with self.assertRaises(viewer.ReviewError):
            viewer.WorkspaceViewerHandler.send_workspace_asset(self, "attachments/shared.png")

    @property
    def vault_dir(self):
        return str(self.root)

    def test_block_rejects_asset_untrusted_review_and_changed_source(self):
        hidden = self.append("First")
        sid = self.append("Second", topic=self.other)
        self.call("privacy", "block", "--topic", self.topic)
        home = viewer.build_workspace_tree(self.root)["home"]
        self.assertNotIn(hidden, {r["source_id"] for r in home})
        self.assertIn(sid, {r["source_id"] for r in home})
        with self.assertRaises(viewer.ReviewError):
            viewer.read_workspace_source(self.root, hidden)
        self.assertIn("Second", viewer.read_workspace_source(self.root, sid)["content"])
        with self.assertRaises(viewer.ReviewError):
            viewer.WorkspaceViewerHandler.send_workspace_asset(self, "attachments/private.png")
        rel = self.call("context", "--topic", self.other)["review_path"]
        self.assertIsNotNone(rel)
        (self.root / rel).write_text("Private review", encoding="utf-8")
        with self.assertRaises(viewer.ReviewError):
            viewer.read_workspace_markdown(self.root, rel)
        self.assertNotIn("Private review", json.dumps(self.call("context", "--topic", self.other)))
        self.daily().write_bytes(self.daily().read_bytes().replace(b"Second", b"Changed"))
        self.call("source", "--id", sid, code=1)
        self.call("search", "--deep", code=1)
        with self.assertRaises(viewer.ReviewError):
            viewer.read_workspace_markdown(self.root, self.daily().relative_to(self.root).as_posix())

    def test_partial_interruption_rechecks_remaining_files(self):
        self.append("First")
        self.call("append", "--path", self.topic, "--date", "2026-01-03", "--content", "Another")
        action = ("delete", "--topic", self.topic)
        token = self.preview(*action)["confirm"]
        original = privacy_cleanup.atomic_write_text
        def interrupt(path, edited):
            original(path, edited)
            raise SystemExit()
        with patch.object(privacy_cleanup, "atomic_write_text", side_effect=interrupt):
            with self.assertRaises(SystemExit):
                self.call("privacy", *action, "--confirm", token)
        other = next(f for f in (self.root / "Daily_Logs").rglob("*.md") if f.read_bytes().strip())
        before = other.read_bytes()
        other.write_bytes(before + b"Changed")
        self.call("privacy", "resume", code=1)
        self.assertIn(b"Changed", other.read_bytes())
        other.write_bytes(before)
        self.call("privacy", "resume")
        self.assertFalse(self.entries())

    def test_preview_and_backup_with_no_marker_are_never_blindly_deleted(self):
        import hierarchical_classifier as hc
        sid = self.append("Secret")
        backup = self.state / "source_id_backups" / "automatic" / "batch" / "Daily_Logs" / self.daily().name
        backup.parent.mkdir(parents=True)
        backup.write_bytes(b"###### Secret\n\nSecret evidence.")
        with redirect_stdout(io.StringIO()):
            self.assertEqual(hc.main(["--vault-dir", str(self.root)]), 0)
        self.assertTrue(list((self.root / hc.DEFAULT_OUTPUT_DIR).rglob("*.md")))
        result = self.apply("delete", "--id", sid)
        self.assertEqual(result["status"], "partial")
        self.assertTrue(backup.is_file())
        self.assertEqual(result["uncertain_backups"], 1)
        self.assertFalse(list((self.root / hc.DEFAULT_OUTPUT_DIR).rglob("*.md")))
        self.assertFalse((self.state / hc.DEFAULT_METADATA_FILE).exists())

    def test_stale_index_with_lock_and_missing_policy_database(self):
        self.append("Hidden")
        with agent_cli.VaultProcessLock(self.root, "test"):
            self.call("policy", "block-topic", "--path", self.topic)
            self.call("search", code=1)
            self.call("status", code=1)
        self.call("update")
        self.assertFalse(self.entries())
        (self.state / ".runtime" / "recordings" / "queue.sqlite3").unlink()
        self.call("search", code=1)
        with self.assertRaises(viewer.ReviewError):
            viewer.build_workspace_tree(self.root)

    def test_policy_round_trip_invalidates_confirmation(self):
        sid = self.append("Before")
        args = ("delete", "--id", sid)
        self.call("policy", "resume")
        token = self.preview(*args)["confirm"]
        self.call("policy", "pause")
        self.call("policy", "resume")
        self.call("privacy", *args, "--confirm", token, code=1)
        self.assertIn(sid, self.entries())

    def test_completed_work_is_eligible_but_superseded_work_is_never_counted(self):
        earlier = self.append("Former")
        self.append("Corrected", "--supersedes", earlier)
        self.append("Delivered", "--state", "completed")
        self.append("Deferred", "--state", "deferred")
        self.call("privacy", "include", "--topic", "Projects")
        result = self.call("search", "--for-recap")
        self.assertEqual({r["title"] for r in result["results"]}, {"Delivered", "Corrected"})
        self.assertFalse(result["related_reviews"])
        listing = self.call("privacy", "inspect", "--topic", self.topic)
        self.assertEqual(sum(r["recap"] for r in listing["records"]), 2)

    def test_crlf_shared_branch_and_another_source_remain_intact(self):
        drop = self.append("First")
        keep = self.append("Next")
        self.append("Planning", topic=self.other)
        path = self.daily()
        path.write_bytes(path.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
        self.apply("delete", "--id", drop)
        data = path.read_bytes()
        self.assertIn(keep.encode(), data)
        self.assertIn(b"### Testing\r\n", data)
        self.assertNotIn(b"\n", data.replace(b"\r\n", b""))
        self.apply("delete", "--topic", self.topic)
        self.assertNotIn(b"### Testing", path.read_bytes())
        self.assertIn(b"### Planning", path.read_bytes())

    def test_recap_selection_missing_store_fails_closed_and_id_rebuild_refused(self):
        self.append("Item")
        self.call("privacy", "exclude", "--topic", self.topic)
        self.call("update", "--rebuild-ids", code=2)
        (self.state / ".runtime" / "recordings" / "queue.sqlite3").unlink()
        self.call("search", "--for-recap", code=1)

    def test_topic_deletion_counts_shared_source_once_across_classification_backups(self):
        sid = self.append("Shared")
        other = self.append("Sibling", topic=self.other)
        self.call("classify", "--source-id", sid, "--path", self.topic, "--path", "Knowledge/Architecture")
        args = ("delete", "--topic", "Knowledge")
        preview = self.preview(*args)
        self.assertEqual((preview["source_count"], preview["shared_count"], preview["backup_files"]), (1, 1, 1))
        self.assertIn(self.topic, preview["associated_topics"])
        self.call("privacy", *args, "--confirm", preview["confirm"])
        self.assertEqual(set(self.entries()), {other})
        for file in (self.state / "source_id_backups").rglob("*.md"):
            self.assertNotIn(sid.encode(), file.read_bytes())
            self.assertIn(other.encode(), file.read_bytes())
