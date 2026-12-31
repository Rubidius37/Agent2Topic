"""Synthetic projects only. Exercise selection, privacy, and viewer/movie agreement."""

from datetime import date, timedelta
import base64
import hashlib
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from test_career_cases import MonthlyVault
import career_cases
import recap_activity
import wrapped_stories
import workspace_viewer


def record(sid, day, topic="A", **extra):
    return dict(source_id=str(sid), date=day, topic="Projects/" + topic, **extra)


def facts(rows):
    return {s["kind"]: s for s in wrapped_stories.select("2024", rows)}


class SelectionTests(unittest.TestCase):
    def test_leap_day_boundaries_and_deduplication(self):
        rows = [record(i, (date(2024, 2, 27) + timedelta(days=i)).isoformat()) for i in range(4)]
        rows += [record("p", "2023-12-31"), record("n", "2025-01-01"), record("z", "2024-02-27")]
        result = facts(rows)
        self.assertEqual(result, facts(rows[::-1] * 2))
        self.assertEqual(list(result), ["streak"])
        self.assertEqual(result["streak"]["days"], 4)
        self.assertEqual(result["streak"]["dates"], ["2024-02-27", "2024-03-01"])
        self.assertEqual(result["streak"]["examples"], ["0", "3"])

    def test_gap_excludes_endpoints_and_missing_evidence(self):
        rows = [record(1, "2024-01-01"), record(2, "2024-01-15")]
        self.assertEqual(facts(rows), {})
        rows[1]["date"] = "2024-01-16"
        self.assertEqual(facts(rows)["return"]["gap"], 14)
        self.assertFalse(wrapped_stories.select("2024", rows, unavailable=["2"]))
        for attr in (dict(review_state="excluded"), dict(kind="recap"), dict(state="superseded"),
                     dict(state="deferred"), dict(state="rejected"), dict(review_state="needs_review")):
            self.assertFalse(facts([rows[0], dict(rows[1], **attr)]))
        linked = record("bad", "2024-02-01", review_state="needs_review", sources=["bad", "1"])
        self.assertFalse(facts([*rows, linked]))

    def test_overtake_requires_a_real_contest(self):
        def contest(first, second, month=2):
            rows = [record(f"{m}-{i}", f"2024-{m:02d}-01", name)
                    for m, names in ((1, first), (month, second)) for i, name in enumerate(names)]
            return facts(rows).get("overtake")

        item = contest("AAAAB", "ABBB")
        self.assertEqual(item["topics"], ["Projects/A", "Projects/B"])
        self.assertEqual((item["month"], item["before"], item["after"]), (2, [4, 1], [1, 3]))
        self.assertEqual(len(item["examples"]), 4)
        self.assertIsNone(contest("AAAAB", "ABBB", 3))
        self.assertIsNone(contest("AAAAB", "AAABBB"))
        self.assertIsNone(contest("AAAA", "ABBB"))
        self.assertIsNone(contest("AAAB", "ABBBCCCC"))
        self.assertIsNone(contest("AAAB", "AAB"))

    def test_shared_days_are_distinct_and_have_a_minimum(self):
        rows = [record(f"{name}-{d}", f"2024-03-{d:02d}", name)
                for name, first, stop in [("A", 1, 8), ("B", 3, 9)] for d in range(first, stop)]
        rows += [record(f"noise-{i}", "2024-03-03", "B") for i in range(30)]
        story = facts(rows)["duet"]
        self.assertEqual((story["shared"], story["days"]), (5, 6))
        self.assertEqual(story["topics"], ["Projects/B", "Projects/A"])
        self.assertNotIn("duet", facts([r for r in rows if r["date"] != "2024-03-04"]))

    def test_activity_is_a_count_of_days_not_entries(self):
        rows = [record(d, f"2024-02-0{d}", kind="experiment") for d in range(1, 6)]
        rows += [record(f"r{i}", "2024-02-01", kind="review") for i in range(60)]
        rows += [record("other", "2024-02-08", kind="unlisted")]
        story = facts(rows)["signature"]
        self.assertEqual((story["activity"], story["days"], story["total"]), ("experiment", 5, 6))
        rows += [record(f"v{d}", f"2024-02-0{d}", kind="review") for d in range(2, 6)]
        self.assertNotIn("signature", facts(rows))

    def test_tied_peak_and_first_appearance_in_scope(self):
        rows = [record(f"{i}-{d}", f"2024-01-0{d}", str(i)) for i in range(4) for d in [1, 2]]
        rows += [record("x", "2024-02-01", "Late"), record("y", "2024-02-01", "Late")]
        self.assertNotIn("debut", facts(rows))
        rows.append(record("z", "2024-02-02", "Late"))
        stories = facts(rows)
        self.assertEqual(stories["crossroads"]["occurrences"], 2)
        self.assertEqual(stories["crossroads"]["count"], 4)
        self.assertEqual(stories["debut"]["topics"], ["Projects/Late"])
        self.assertEqual(stories["debut"]["count"], 3)
        self.assertEqual(stories["debut"]["days"], 2)

    def test_all_story_types_are_numeric_in_private_movie(self):
        rows = [record(f"secret{m}-{i}", f"2024-{m:02d}-01", t, title="Confidential")
                for m, names in [(1, "AAAABB"), (2, "ABBBBB")] for i, t in enumerate(names)]
        rows.extend(record(f"secret-{t}{d}", f"2024-02-0{d}", t, kind="measurement")
                    for d in range(2, 8) for t in "AB")
        rows += [record("private", "2024-02-02", "C"), record("sample", "2024-02-02", "D")]
        rows += [record(f"late{d}", f"2024-09-0{d}", "Z") for d in range(1, 4)]
        stories = wrapped_stories.select("2024", rows)
        self.assertEqual([x["kind"] for x in stories],
                         ["streak", "overtake", "duet", "signature", "crossroads", "return", "debut"])
        self.assertNotIn("Confidential", json.dumps(stories))
        stats = recap_activity.counts(dict(period="2024", month_counts={"2024-01": 6},
                                           active_days=1, highlight_count=0, project_counts={"Private": 6},
                                           wrapped_stories=stories))
        self.assertEqual([s[0] for s in stats["stories"]], [s["kind"] for s in stories])
        for kind, values in stats["stories"]:
            self.assertTrue(all(type(n) is int for n in values))
            self.assertEqual(len(recap_activity._caption(kind, values)), 3)
        self.assertNotRegex(json.dumps(stats), "secret|Private|Projects|Confidential|2024-02-")

    def test_interactions_follow_selected_order_and_offline_script_is_pinned(self):
        stats = dict(period="2024", stories=[
            ("return", (37,)), ("signature", (4, 13, 17)), ("streak", (3,)),
            ("overtake", (11, 9, 5, 3, 6))])
        cues = recap_activity.cues(stats)
        self.assertEqual([q["at"] for q in cues], [8.625, 12.625, 16.625])
        self.assertIn(4, cues[0]["values"])
        self.assertEqual(cues[1]["days"], 3)
        self.assertEqual(cues[2]["values"], (11, 9, 5, 3, 6))
        player = recap_activity.interactive(stats, b"test").decode()
        code = player.split("<script>")[1].split("</script>")[0]
        digest = base64.b64encode(hashlib.sha256(code.encode()).digest()).decode()
        self.assertIn(f"script-src 'sha256-{digest}'", player)
        self.assertIn("default-src 'none'", player)
        self.assertNotRegex(player, r"https?:|fetch\(|localStorage|sessionStorage")
        self.assertIn('data:video/mp4;base64,dGVzdA==', player)
        self.assertFalse(recap_activity.cues(dict(stories=[("return", (50,))])))


class MusicTests(unittest.TestCase):
    def test_project_marks_follow_the_film_only_in_personal_html(self):
        import annual_movie
        stats = dict(period="2026", months=[60], days=9, stories=[
            ("streak", (6,)), ("duet", (5, 6)), ("crossroads", (6, 2)), ("signature", (1, 5, 9))])
        topics = ["Projects/One", "Knowledge/Two", "Projects/Three", "Projects/Four"]
        labels = recap_activity.scene_names(dict(wrapped_stories=[
            dict(topics=topics[:n], title="Excluded prose") for n in (1, 2, 4, 0)]))
        self.assertEqual(labels[2], topics)
        scenes = annual_movie.captions(stats)
        self.assertEqual([scene["values"] for scene in scenes[1:-1]], [v for _, v in stats["stories"]])
        self.assertNotIn("Projects/One", json.dumps(scenes))
        for layout in ("wide", "portrait"):
            html = recap_activity.interactive(stats, b"x", layout=layout, names=labels)
            self.assertIn(b"function createStoryArt(", html)
            self.assertIn(b"function createProjectMarks()", html)
            self.assertIn(b"Projects/One", html)
            self.assertNotRegex(html, rb"Excluded prose|function createRecap|fetch\(|localStorage")
            anonymous = recap_activity.interactive(stats, b"x", layout=layout)
            self.assertIn(b"function createStoryArt(", anonymous)
            self.assertNotIn(b"function createProjectMarks()", anonymous)
            self.assertNotIn(b"Projects/One", anonymous)

    def test_themes_are_local_and_based_on_counts_before_names(self):
        stats = dict(period="2026", projects=[70, 20, 10], stories=[("streak", (14,))])
        for projects, stories, key in (
            ([70, 20, 10], [("streak", (18,))], "orbit"),
            ([51, 34, 15], [("streak", (14,))], "pulse"),
            ([51, 34, 15], [("streak", (13,))], "prism"),
            ([], [], "pulse"),
        ):
            stats.update(projects=projects, stories=stories)
            self.assertEqual(recap_activity.theme(stats), key)
            name, (mime, track) = recap_activity.theme_music(stats)
            self.assertEqual(name, recap_activity.THEMES[key])
            self.assertEqual(mime, "audio/mpeg")
            self.assertGreater(len(track), 10000)
        with TemporaryDirectory() as tmp, patch.dict("os.environ", AGENT2TOPIC_MUSIC_DIR=tmp):
            (Path(tmp) / "2026.mp3").write_bytes(b"personal")
            self.assertEqual(recap_activity.theme_music(stats), (name, (mime, track)))

    def test_annual_layout_and_finale_with_or_without_story_candidates(self):
        import annual_movie
        self.assertEqual(annual_movie.dimensions("wide"), (1920, 1080))
        self.assertEqual(annual_movie.dimensions("portrait"), (1080, 1440))
        stats = dict(period="2026", months=[3], days=2)
        for stories in [[], [("streak", (3,))]]:
            stats["stories"] = stories
            chapters = annual_movie.chapters(stats)
            self.assertEqual((chapters[0][0], chapters[-1][0]), ("title", "closing"))
            captions = annual_movie.captions(stats)
            self.assertEqual([c["kind"] for c in captions], [kind for kind, _ in chapters])
            self.assertEqual(captions[1]["answer"], "3일 연속" if stories else "3건")
            self.assertIn("기록 3건", captions[-1]["detail"])
            html = recap_activity.interactive(stats, b"test", layout="wide").decode()
            self.assertIn('class="wide"', html)
            self.assertNotIn("<video controls", html)
            self.assertIn("a2t:wrapped-ended", html)
            self.assertIn('"chapter":"A YEAR TO REMEMBER"', html)
        stats["stories"] = [("overtake", (3, 1000, 340, 900, 1200))]
        self.assertEqual(annual_movie.captions(stats)[1]["bars"], ["1,000 → 900", "340 → 1,200"])

    def test_player_embeds_only_the_supplied_theme_and_has_no_file_picker(self):
        stats = dict(period="2026", stories=[("streak", (10,))])
        html = recap_activity.interactive(stats, b"movie", names=[["X</script>"]],
                                          music=("audio/mpeg", b"Three"))
        self.assertIn(b"data:audio/mpeg;base64,VGhyZWU=", html)
        self.assertIn(b"<audio loop", html)
        self.assertNotIn(b"X</script>", html)
        self.assertNotIn(b"story-music", html)
        self.assertNotIn(b"createObjectURL", html)
        self.assertNotIn(b"audio/*", html)
        self.assertNotIn(b"data:audio/", recap_activity.interactive(stats, b"movie"))


class ViewerStoryTests(MonthlyVault):
    def test_home_source_is_single_verified_unit_even_after_recap_exclusion(self):
        other = self.append("Another heading")
        self.cli("privacy", "exclude", "--id", other)
        tree = workspace_viewer.build_workspace_tree(self.root)
        rows = {r["source_id"]:r for r in tree["home"]}
        self.assertIn(other, rows)
        self.assertEqual(set(rows[other]), {"title", "date", "category", "source_id", "eligible", "can_include"})
        self.assertTrue(rows[self.sid]["eligible"])
        self.assertFalse(rows[other]["eligible"])
        single = workspace_viewer.read_workspace_source(self.root, self.sid)
        self.assertEqual(single["visibility"], tree["visibility"])
        self.assertNotIn("Another heading", single["content"])
        self.assertNotIn("source-id:", single["content"])
        file = Path(self.root) / single["path"]
        file.write_text(file.read_text(encoding="utf-8").replace("February fix", "Changed"), encoding="utf-8")
        with self.assertRaises(workspace_viewer.ReviewError):
            workspace_viewer.read_workspace_source(self.root, self.sid)
        with self.assertRaises(workspace_viewer.ReviewError):
            workspace_viewer.read_workspace_source(self.root, "../private")

    def test_full_year_before_pagination_and_privacy_changes(self):
        first = self.append("First", "2024-02-25")
        for d in (26, 27, 28):
            self.append("Day", f"2024-02-{d}")
        self.cli("recap", "refresh", "--period", "2024")
        path = self.private / "annual" / "2024.json"
        before = path.read_bytes()

        def show(all_rows=False, label="2024"):
            return career_cases.show(self.root, self.index, label, all_rows=all_rows, viewer=True)

        import recording_queue, visibility
        with recording_queue.transaction(self.root) as db:
            visibility.put(db, "rewind_opened", {"2024": "2024-12-20"})
        preview = show()
        self.assertEqual(len(preview["entries"]), 3)
        story, = preview["wrapped_stories"]
        self.assertEqual(story["days"], 5)
        self.assertEqual(story["examples"], [first, self.sid])
        self.assertEqual(show(True)["wrapped_stories"], [story])
        self.assertNotIn("wrapped_stories", show(label="2024-Q1"))
        self.assertNotIn("wrapped_stories", show(label="2024-02"))
        self.assertNotIn("wrapped_stories", self.cli("recap", "show", "--period", "2024"))
        self.assertEqual(path.read_bytes(), before)
        self.assertNotIn(b"wrapped_stories", before)
        self.review(self.sid, state="excluded")
        self.assertEqual(show()["wrapped_stories"][0]["days"], 4)
        self.cli("privacy", "exclude", "--id", first)
        filtered = show()["wrapped_stories"]
        self.assertEqual(filtered[0]["days"], 3)
        self.assertNotIn(first, json.dumps(filtered))
        self.assertNotIn(self.sid, json.dumps(filtered))
