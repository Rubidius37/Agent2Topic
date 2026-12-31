from copy import deepcopy
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import dashboard_groups as groups
import recording_queue
from review_ops import ReviewError
import visibility
import workspace_viewer


class DashboardGroupsTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.vault = Path(tmp.name)
        self.alpha = ["Projects", "Alpha"]
        self.child = self.alpha + ["Quality", "Testing"]
        self.rows = [{"category": self.child}, {"category": ["Projects", "Beta"]}]
        self.body = dict(visibility=0, revision=0,
                         groups=[dict(id="ga", name="Study", color=0, shape=1)],
                         aliases=[dict(path=self.alpha, name="Custom label")],
                         rules=[dict(path=self.alpha, group="ga"), dict(path=self.child, group="")])

    def save(self, body=None, rows=None):
        return groups.save(self.vault, body or self.body, rows or self.rows, 0)["grouping"]

    def test_views_are_local_and_leave_sources_and_visibility_unchanged(self):
        (self.vault / "Daily_Logs").mkdir()
        log = self.vault / "Daily_Logs/2026-02-02.md"
        log.write_bytes(b"Original journal")
        self.assertEqual(groups.preferences(self.vault, self.rows)["revision"], 0)
        self.assertFalse((self.vault / "scripts").exists())
        settings = self.save()
        self.assertEqual(settings["revision"], 1)
        self.assertEqual(groups.preferences(self.vault, self.rows), settings)
        self.assertEqual(groups.preferences(self.vault / "other", self.rows)["groups"], [])
        self.assertEqual(visibility.revision(self.vault), 0)
        self.assertEqual(log.read_bytes(), b"Original journal")
        self.assertFalse((self.vault / "Classification_Rules.md").exists())
        with self.assertRaises(ReviewError) as stale:
            self.save()
        self.assertEqual(stale.exception.status, 409)
        with recording_queue.transaction(self.vault) as db:
            visibility.advance(db)
        with self.assertRaises(ReviewError) as stale:
            self.save(dict(settings, visibility=0))
        self.assertEqual(stale.exception.status, 409)

    def test_hidden_paths_and_aliases_never_return_to_another_view(self):
        original = self.save()
        subset = self.rows[1:]
        filtered = groups.preferences(self.vault, subset)
        self.assertEqual(filtered["aliases"], [])
        self.assertEqual(filtered["rules"], [])
        self.assertNotIn("Custom label", json.dumps(workspace_viewer.build_workspace_tree(self.vault)))
        self.save(dict(filtered, visibility=0), subset)
        again = groups.preferences(self.vault, self.rows)
        self.assertEqual(again["aliases"], original["aliases"])
        self.assertEqual(again["rules"], original["rules"])
        self.save(dict(filtered, revision=2, visibility=0, groups=[]), subset)
        self.assertFalse(any(item["group"] for item in groups.preferences(self.vault, self.rows)["rules"]))

    def test_invalid_updates_are_atomic(self):
        group = self.body["groups"][0]
        for changes in (
                dict(extra=True), dict(revision=True), dict(visibility=False),
                dict(groups=[dict(group, id="__proto__")]), dict(groups=[group, group]),
                dict(groups=[group, dict(group, id="gb", name=" study ")]),
                dict(groups=[dict(group, shape=12)]), dict(groups=[dict(group, color=True)]),
                dict(groups=[dict(group, name=" ")]), dict(groups=[dict(group, name="a\nb")]),
                dict(groups=[dict(group, name="x" * 61)]),
                dict(rules=[dict(path=self.child, group="unknown")]),
                dict(rules=[dict(path=["Projects", "Elsewhere"], group="ga")]),
                dict(rules=[dict(path=["Projects"], group="ga")]),
                dict(rules=self.body["rules"] * 2), dict(aliases=[dict(path=self.child, name="Label")])):
            with self.subTest(changes=changes), self.assertRaises(ReviewError):
                self.save(dict(deepcopy(self.body), **changes))
        self.assertEqual(groups.preferences(self.vault, self.rows)["revision"], 0)
