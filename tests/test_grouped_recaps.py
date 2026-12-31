"""Private display groups over synthetic journals. The original evidence stays addressable."""

import json
from pathlib import Path

from test_career_cases import MonthlyVault
import annual_movie
import career_cases
import dashboard_groups
import recap_activity
import recording_queue
import rewind_edition
import rewind_player
import visibility
import workspace_viewer


class GroupedRecaps(MonthlyVault):
    def add(self, project, day, title, topic="Testing"):
        return self.cli("append", "--path", f"Projects/{project}/{topic}", "--create-rule",
                        "--date", day, "--title", title, "--content", "Synthetic evidence.",
                        "--kind", "release")["source_id"]

    def save(self, assignments, aliases=None):
        tree = workspace_viewer.build_workspace_tree(self.root, self.index)
        groups = [dict(id=key, name="Group " + key, color=5, shape=3)
                  for key in sorted(set(assignments.values())) if key]
        body = dict(revision=tree["grouping"]["revision"], visibility=tree["visibility"],
                    groups=groups, rules=[dict(path=["Projects", *p.split("/")], group=g)
                                          for p, g in assignments.items()],
                    aliases=[dict(path=["Projects", p], name=a) for p, a in (aliases or {}).items()])
        dashboard_groups.save(self.root, body, tree["home"], tree["visibility"])

    def show(self, label):
        return career_cases.show(self.root, self.index, label, viewer=True, all_rows=True)

    def test_group_caps_overrides_and_saved_drafts_follow_current_preferences(self):
        self.review(self.sid, state="confirmed",
                    fields=dict(outcome="Verified", my_role="Ran tests", credit_period="2024-02"))
        beta = self.add("Beta", "2024-02-02", "Delivered")
        self.add("Beta", "2024-02-03", "Added checks")
        self.add("Alpha", "2024-02-04", "Added coverage")
        other = self.add("Alpha", "2024-02-05", "New plan", topic="Planning")
        free = self.add("Gamma", "2024-02-06", "Shipped")
        self.add("Alpha", "2024-01-04", "Started")
        self.add("Beta", "2024-01-04", "Started again")
        self.cli("recap", "annotate", "--period", "2024", "--revision", "0", "--stdin",
                 fields=dict(no_results=["2024-01"]))
        self.monthly("refresh")
        before = self.file.read_bytes()
        pristine = self.show("2024-02")
        self.assertNotIn("grouped", pristine)
        self.save({"Alpha": "ga", "Beta": "ga", "Alpha/Planning": ""}, {"Beta": "Tools"})
        month = self.show("2024-02")
        self.assertTrue(month["changed"])
        self.assertEqual(month["project_counts"], {"group:ga": 4, "group:": 2})
        self.assertEqual(month["topic_labels"]["Projects/Beta"], {"name": "Tools"})
        self.assertEqual(month["topic_labels"]["group:ga"], dict(name="Group ga", color=5, shape=3))
        self.assertEqual(month["previous"]["projects"]["group:ga"], dict(count=2, days=1))
        rows = {r["source_id"]: r for r in month["entries"]}
        self.assertEqual(rows[beta]["topic"], "Projects/Beta")
        self.assertEqual(rows[other]["group_topic"], "group:")
        self.assertEqual(rows[free]["group_topic"], "group:")
        self.assertEqual(rows[self.sid]["selection_reasons"], ["confirmed"])
        self.assertEqual(sum(bool(r.get("selection_reasons")) for r in rows.values()
                             if r["group_topic"] == "group:ga"), 3)
        self.assertEqual(self.file.read_bytes(), before)
        quarter = self.show("2024-Q1")
        self.assertEqual(quarter["project_counts"], {"group:ga": 6, "group:": 2})
        self.assertTrue(all("group_topic" in r for r in quarter["portfolio"]["cases"]))
        result = self.cli("recap", "show", "--period", "2024", "--project", "Projects/Alpha", "--all")
        self.assertTrue(all(r["topic"] == "Projects/Alpha" for r in result["entries"]))
        statement, = result["annual"]["statements"]
        self.assertEqual((statement["group_topic"], statement["case_id"]), ("group:ga", self.sid))
        self.assertEqual(result["annual"]["months"][0]["status"], "no_results")
        self.assertTrue(self.monthly("refresh")["drafts"][0]["written"])
        self.assertFalse(self.monthly("refresh")["drafts"][0]["written"])
        self.save({}, {"Beta": "Tools"})
        projects = self.show("2024-02")
        self.assertEqual(projects["project_counts"], pristine["project_counts"])
        self.assertEqual(projects["entries"], pristine["entries"])
        self.assertNotIn("grouped", projects)
        self.save({})
        self.assertEqual(self.show("2024-02")["input_digest"], pristine["input_digest"])

    def test_annual_diversity_uses_groups_and_resolves_cross_period_cases(self):
        beta = self.add("Beta", "2024-02-02", "Delivered")
        gamma = self.add("Gamma", "2024-02-03", "Released")
        delta = self.add("Delta", "2024-02-04", "Shipped")
        self.review(self.sid, state="confirmed",
                    fields=dict(outcome="Verified", my_role="Ran tests", credit_period="2024-04"))
        self.save({"Alpha": "ga", "Beta": "ga", "Gamma": "gb", "Delta": "gc"})
        year = self.show("2024")
        self.assertEqual(set(year["annual"]["representative_ids"]), {self.sid, gamma, delta})
        self.assertEqual(year["annual"]["top_projects"][0], dict(topic="group:ga", candidates=2))
        self.assertIn(beta, {r["case_id"] for r in year["portfolio"]["cases"]})
        quarter = self.show("2024-Q2")
        case, = quarter["portfolio"]["cases"]
        self.assertTrue(case["credited_here"])
        self.assertEqual(case["group_topic"], "group:ga")
        self.assertIn("group:ga", quarter["topic_labels"])
        self.review(self.sid, 1, "confirmed", fields=dict(outcome="Rechecked"))
        self.assertEqual(self.show("2024")["annual"]["statements"][0]["career_statement"], "Rechecked")

    def test_replay_uses_group_days_stories_and_safe_private_labels(self):
        self.add("Alpha", "2024-12-18", "First")
        self.add("Beta", "2024-12-19", "Second")
        self.add("Alpha", "2024-12-20", "Third")
        self.add("Beta", "2024-12-20", "Fourth")
        hidden = self.add("Hidden", "2024-12-20", "Excluded")
        self.add("Late", "2024-12-21", "After cutoff")
        self.cli("privacy", "exclude", "--id", hidden)
        with recording_queue.transaction(self.root) as db:
            visibility.put(db, "rewind_opened", {"2024": "2024-12-20"})
        before = self.show("2024")
        self.save({"Alpha": "ga", "Beta": "ga", "Hidden": "gh", "Late": "gl"},
                  {"Beta": "Tools</script>", "Hidden": "Secret", "Late": "Too late"})
        year = self.show("2024")
        self.assertEqual(year["edition"], before["edition"])
        self.assertEqual(year["project_counts"], {"group:ga": 5, "group:gl": 1})
        self.assertNotRegex(json.dumps(year), "Secret|group:gh")
        facts = dict(year["rewind_counts"], wrapped_stories=year["wrapped_stories"])
        self.assertEqual(facts["project_days"], {"group:ga": 4})
        self.assertEqual(facts["project_counts"], {"group:ga": 5})
        self.assertEqual(facts["wrapped_stories"][0]["days"], 3)
        self.assertEqual(facts["wrapped_stories"][0]["topics"], ["group:ga"])
        self.assertNotRegex(json.dumps(facts), "Too late|group:gl|Group gl|Secret")
        display = rewind_edition.personal_edition(facts)
        self.assertEqual(display["topic_count"], 1)
        self.assertEqual(display["book_pages"]["group:ga"][1]["branch"], "Tools</script> / Testing")
        self.assertEqual(display["leaders"][0]["active_days"], 4)
        self.assertNotIn(self.sid, json.dumps(display))
        assets = Path(rewind_player.__file__).parent / "viewer_ui"
        player = rewind_player.render_player(display, assets, product="Agent2Topic", language="en")
        self.assertIn(b"Group ga", player)
        self.assertNotIn(b"Tools</script>", player)
        self.assertNotIn(b"Projects/Beta", player)
        self.assertEqual(recap_activity.scene_names(facts)[0][0]["name"], "Group ga")
        stats = recap_activity.counts(facts)
        self.assertEqual(stats["projects"], [5])
        self.assertNotRegex(json.dumps(stats), "Tools|group:|Group ga|Alpha|Beta")
        self.assertIn("group", annual_movie.captions(stats, english=True)[1]["detail"])
        self.assertIn("그룹", annual_movie.captions(stats)[1]["detail"])
        self.assertEqual(self.show("2024")["edition"]["status"], "opened")

    def test_changed_evidence_remains_in_review_queue_but_not_featured(self):
        self.review(self.sid, state="confirmed",
                    fields=dict(outcome="Verified", my_role="Ran tests", credit_period="2024-02"))
        self.save({"Alpha": "ga"})
        self.assertEqual(self.show("2024")["annual"]["representative_ids"], [self.sid])
        source = next((self.root / "Daily_Logs").rglob("*.md"))
        source.write_text(source.read_text(encoding="utf-8").replace("Sample result.", "Changed."),
                          encoding="utf-8")
        self.cli("update")
        report = self.show("2024")
        self.assertEqual(report["annual"]["representative_ids"], [])
        self.assertEqual(report["highlight_count"], 0)
        case, = report["portfolio"]["cases"]
        self.assertEqual((case["case_id"], case["review_state"]), (self.sid, "needs_review"))

    def test_group_changes_do_not_publish_private_labels_or_reset_approvals(self):
        self.review(self.sid, state="confirmed", fields=dict(
            my_role="Ran tests", outcome="Verified", credit_period="2024-02", public_title="Coverage",
            public_copy="Added checks", public_role="Ran tests", public_evidence="Test report"))
        args = ("--id", self.sid, "--revision", "1")
        token = self.monthly("approve", *args)["confirm"]
        self.monthly("approve", *args, "--confirm", token)
        approved = self.monthly("export")
        self.assertEqual(len(approved["cases"]), 1)
        case = self.private / "cases/2024-02" / (self.sid + ".json")
        original = case.read_bytes()
        before = self.monthly()["input_digest"]
        self.save({"Alpha": "ga"}, {"Alpha": "Private alias"})
        self.assertEqual(self.monthly()["evidence_digest"], before)
        self.assertEqual(case.read_bytes(), original)
        self.assertEqual(self.monthly("export"), approved)
        html = career_cases.publication(self.root, self.index, "2024-02", "html", token=approved["confirm"])
        self.assertNotRegex(html, rb"Private alias|Group ga|group:ga|Alpha")
