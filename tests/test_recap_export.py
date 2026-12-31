"""Explicit, revision-bound approvals and offline exports from synthetic journals."""
import base64
import importlib.util
from io import BytesIO
import json
import os
import shutil
from pathlib import Path
import tempfile
import threading
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from http.server import ThreadingHTTPServer
import unittest
from unittest.mock import patch

from test_career_cases import MonthlyVault
import recap_export
import recap_activity
import recap_video
import workspace_viewer


FIELDS = dict(my_role="PrivateRole", outcome="PrivateOutcome", evidence="PrivateEvidence", credit_period="2024-02",
              public_title="Test process", public_role="Designed the checks", public_copy="Shortened each run",
              public_evidence="Bench test report", before="42.5", after="12.5", unit="min", metric="Run time",
              baseline="Manual review", conditions="Same test input", sample_size="20", exclusions="Warmup")
CAN_RENDER = ((Path(os.getenv("WINDIR", ".")) / "Fonts/malgun.ttf").is_file()
              and all(importlib.util.find_spec(k) for k in ("reportlab", "PIL", "pypdf")))


class ExportTests(MonthlyVault):
    def setUp(self):
        super().setUp()
        destination = tempfile.TemporaryDirectory()
        self.addCleanup(destination.cleanup)
        self.target = Path(destination.name) / "bundle"
        self.review(self.sid, 0, "confirmed", fields=FIELDS)

    def approve(self, *extra, sid=None, revision=1):
        opts = ("--id", sid or self.sid, "--revision", str(revision), *extra)
        p = self.monthly("approve", *opts)
        self.monthly("approve", *opts, "--confirm", p["confirm"])
        return p

    def export(self, fmt="html", code=0):
        token = self.monthly("export")["confirm"]
        return self.monthly("export", "--format", fmt, "--output", str(self.target), "--confirm", token, code=code)

    def clean(self, value):
        for marker in ("PrivateRole", "PrivateOutcome", "PrivateEvidence", self.sid, "February fix",
                       "Projects/Alpha", "Daily_Logs", str(self.root), "Sample result.", "Unapproved"):
            self.assertNotIn(marker, value)

    def test_no_approval_no_file_and_old_confirmation_never_works(self):
        opts = ("--id", self.sid, "--revision", "1")
        self.monthly("export", "--output", str(self.target), code=1)
        preview = self.monthly("approve", *opts)
        self.assertFalse(preview["approved"])
        self.assertNotIn("comparison", preview["preview"])
        self.monthly("approve", *opts, "--include-metric", "--confirm", preview["confirm"], code=1)
        self.monthly("export", code=1)
        self.approve()
        token = self.monthly("export")["confirm"]
        self.monthly("revoke", *opts)
        self.monthly("export", "--confirm", token, "--output", str(self.target), code=1)
        self.assertFalse(self.target.exists())
        self.approve()
        self.review(self.sid, 1, "confirmed", fields={"public_copy": "Corrected"})
        self.monthly("export", code=1)
        self.monthly("approve", *opts, "--confirm", preview["confirm"], code=1)
        self.approve(revision=2)
        self.monthly("export", "--confirm", token, "--output", str(self.target), code=1)
        self.assertFalse(self.target.exists())

    def test_only_public_projection_across_periods_and_immutable_output(self):
        other = self.append("Unapproved")
        self.review(other, 0, "confirmed", fields={**FIELDS, "public_title": "Unapproved"})
        self.approve()
        for period in ("2024-02", "2024-Q1", "2024"):
            result = self.cli("recap", "export", "--period", period)
            self.clean(json.dumps(result))
            self.assertEqual(len(result["cases"]), 1)
        self.cli("recap", "export", "--period", "2024-Q2", code=1)
        self.assertEqual(self.export()["files"], ["portfolio.html"])
        doc = (self.target / "portfolio.html").read_text(encoding="utf-8")
        self.clean(doc)
        for value in ("42.5", "12.5", "Run time", "<script", "<!--", "https:", "file:", "data-"):
            self.assertNotIn(value, doc)
        for key in recap_export.PUBLIC.values():
            self.assertIn(FIELDS[key[0]], doc)
        self.export(code=1)
        self.assertEqual((self.target / "portfolio.html").read_text(encoding="utf-8"), doc)

    def test_recheck_scope_source_and_private_file_tampering(self):
        self.approve("--include-metric")
        path = self.private / "cases" / "2024-02" / (self.sid + ".json")
        old = path.read_bytes()
        case = json.loads(old)
        case["fields"]["after"] = "999"
        path.write_text(json.dumps(case))
        self.monthly("export", code=1)
        path.write_bytes(old)
        self.assertIn("comparison", self.monthly("export")["cases"][0])
        source = next((self.root / "Daily_Logs").rglob("*.md"))
        original = source.read_bytes()
        source.write_bytes(original.replace(b"Sample result.", b"Changed result."))
        self.monthly("export", code=1)
        source.write_bytes(original)
        self.cli("privacy", "exclude", "--id", self.sid)
        self.monthly("export", code=1)
        self.cli("privacy", "include", "--id", self.sid)
        self.monthly("export", code=1)
        self.approve()
        self.append("Correction", "2024-03-01", "--supersedes", self.sid)
        self.monthly("export", code=1)

    def test_approval_errors_name_the_field_without_echoing_values(self):
        for rev, (field, value, hint) in enumerate([
            ("public_copy", "", "160"),
            ("public_role", "Confidential" * 10, "100"),
            ("public_title", "Do not expose/my project", "paths"),
            ("before", "private number", "decimal"),
        ], 1):
            with self.subTest(field=field):
                self.review(self.sid, rev, "confirmed", fields={**FIELDS, field: value})
                error = self.monthly("approve", "--id", self.sid, "--revision", str(rev + 1),
                                     "--include-metric", code=1)["message"]
                self.assertIn(field, error)
                self.assertIn(hint, error)
                if value:
                    self.assertNotIn(value, error)
                self.assertNotIn(self.sid, error)
        self.assertFalse((self.private / "approvals").exists())

    def test_unconfirmed_bad_text_path_and_partial_write(self):
        self.review(self.sid, 1, "draft", fields={})
        self.monthly("approve", "--id", self.sid, "--revision", "2", code=1)
        for value in ("xx " + self.sid, "internal.example.org", "D:\\Private", "AAA/BBBB",
                      "<svg>", "Source ID", "mailto:user", "javascript:alert(1)", "word\u202ehidden"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                recap_export._text(value, 48, [self.sid])
        self.review(self.sid, 2, "confirmed", fields={})
        self.approve(revision=3)
        with patch("recap_export.render", side_effect=[b"sample", RuntimeError("Print failed")]):
            self.export("all", code=1)
        self.assertFalse(self.target.exists())
        self.target = self.root / "Career" / "publication"
        self.export(code=1)
        self.assertFalse(self.target.exists())

    def test_http_publication_rechecks_preview_and_blocks_stale_downloads(self):
        class Handler(workspace_viewer.WorkspaceViewerHandler):
            vault_dir = self.root

            def log_message(self, *args):
                pass
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        def post(fmt, token=None):
            url = f"http://127.0.0.1:{server.server_port}/api/recap/export"
            body = json.dumps(dict(period="2024", format=fmt, confirm=token)).encode()
            with urlopen(Request(url, body, {"Content-Type": "application/json"}), timeout=5) as resp:
                self.assertEqual(resp.headers.get("Cache-Control"), "no-store")
                if fmt == "preview":
                    return json.load(resp)
                self.assertIn("attachment", resp.headers["Content-Disposition"])
                return resp.read().decode()
        self.assertFalse(post("preview")["cases"])
        def activity(interactive=False, **extra):
            url = f"http://127.0.0.1:{server.server_port}/api/recap/activity"
            body = json.dumps(dict(period="2024", visibility=revision, interactive=interactive, **extra)).encode()
            with urlopen(Request(url, body, {"Content-Type": "application/json"}), timeout=6) as resp:
                self.assertEqual(resp.headers["Content-Type"], "text/html; charset=utf-8" if interactive else "video/mp4")
                self.assertEqual(resp.headers["Cache-Control"], "no-store")
                return resp.read()
        import recording_queue, visibility
        revision = post("preview")["visibility"]
        with recording_queue.transaction(self.root) as db:
            visibility.put(db, "rewind_opened", {"2024":"2024-12-20"})
        with patch("recap_activity.movie", return_value=b"private") as movie:
            self.assertEqual(activity(), b"private")
            stats, = movie.call_args.args
            self.assertEqual(set(stats), {"period", "months", "first_month", "days", "highlights", "projects"})
            self.assertEqual(stats["projects"], [1])
            self.clean(json.dumps(stats))
            player = activity(True).decode()
            self.assertIn("data:video/mp4;base64,", player)
            self.assertNotIn("<script", player)
            self.clean(player)
            rendered = activity(True, personal=True, music=True)
            self.assertIn(b"data:audio/mpeg;base64,", rendered)
            self.assertIn(b'class="wide"', rendered)
            self.assertEqual(movie.call_args.kwargs["layout"], "wide")
            n = movie.call_count
            self.assertNotIn(b"data:audio/", activity(True, personal=True))
            self.assertEqual(movie.call_count, n)
            english = activity(True, personal=True, language="en")
            self.assertIn(b'lang="en"', english)
            self.assertIn(b"Through Dec 20", english)
            self.assertEqual(movie.call_count, n)
            self.assertIn(b'class="portrait"', activity(True, personal=True, layout="portrait"))
            self.assertEqual(movie.call_count, n + 1)
            edition = activity(True, personal=True, presentation="rewind", language="en", music=True)
            self.assertIn(b'lang="en"', edition)
            self.assertIn(b'"auto_language":false', edition)
            automatic = activity(True, personal=True, presentation="rewind", language="ko", auto_language=True)
            self.assertIn(b'"auto_language":true', automatic)
            self.assertIn(b'playRewind(', edition)
            self.assertIn(b'Through Dec 20', edition)
            self.assertIn(b'data:audio/mpeg;base64,', edition)
            self.assertNotRegex(edition, rb"data:video/|source_id|Daily_Logs|/api/|fetch\(")
            self.assertEqual(movie.call_count, n + 1)
            self.assertEqual(activity(personal=True, music=True), b"private")
        self.approve("--include-metric")
        with self.assertRaises(HTTPError):
            activity()
        data = post("preview")
        self.clean(json.dumps(data))
        doc = post("html", data["confirm"])
        self.clean(doc)
        self.assertIn("42.5 → 12.5 min", doc)
        with self.assertRaises(HTTPError):
            post("html", "stale")
        self.monthly("revoke", "--id", self.sid, "--revision", "1")
        with self.assertRaises(HTTPError):
            post("html", data["confirm"])

    def test_revocation_while_rendering_discards_all_files(self):
        self.approve()
        def revoke(*args):
            self.monthly("revoke", "--id", self.sid, "--revision", "1")
            return b"discard"
        with patch("recap_export.render", side_effect=revoke):
            self.export(code=1)
        self.assertFalse(self.target.exists())

    def test_offline_movie_contains_only_the_approved_stream(self):
        self.approve()
        with patch("recap_video.encode", return_value=b"local stream") as encode:
            self.export("movie")
            self.clean(str(encode.call_args))
        output = (self.target / "wrapped.html").read_text(encoding="utf-8")
        self.clean(output)
        self.assertIn('data:video/mp4;base64,' + base64.b64encode(b"local stream").decode(), output)
        self.assertIn("<video controls playsinline", output)
        self.assertNotIn("<script", output)
        with patch("recap_video.shutil.which", return_value=None):
            with self.assertRaisesRegex(ValueError, "FFmpeg"):
                recap_video.encode_frames([])

    @unittest.skipUnless(CAN_RENDER and shutil.which("ffmpeg"), "Requires print extras, a Korean font and FFmpeg")
    def test_real_bundle_video_matches_embedded_mp4(self):
        self.approve("--include-metric")
        self.assertEqual(len(self.export("all")["files"]), 5)
        mp4 = (self.target / "wrapped.mp4").read_bytes()
        self.assertIn(b"ftyp", mp4[:30])
        self.assertIn(base64.b64encode(mp4), (self.target / "wrapped.html").read_bytes())
        self.clean(mp4.decode("latin-1"))

    def test_no_private_video_for_empty_month(self):
        with self.assertRaises(ValueError):
            recap_activity.movie({"months":[0]})

    @unittest.skipUnless(CAN_RENDER, "Install export extras and a Korean TrueType font for print checks")
    def test_public_html_pdf_and_png_consistency(self):
        from PIL import Image
        from pypdf import PdfReader
        self.approve("--include-metric")
        result = self.export("pdf")
        self.assertEqual(result["files"], ["portfolio.pdf"])
        target = self.target
        self.target = target.parent / "html"
        self.export()
        html = (self.target / "portfolio.html").read_text(encoding="utf-8")
        raw = (target / "portfolio.pdf").read_bytes()
        reader = PdfReader(BytesIO(raw))
        self.assertFalse(reader.metadata)
        self.assertNotIn("/Annots", reader.pages[0])
        self.assertNotIn("/Metadata", reader.trailer["/Root"])
        text = reader.pages[0].extract_text()
        for output in (html, text):
            self.clean(output)
            self.assertIn("42.5 → 12.5 min", output)
            self.assertIn("Same test input", output)
        self.target = target.parent / "png"
        self.export("cards")
        with Image.open(self.target / "wrapped-01.png") as image:
            self.assertEqual(image.size, (1080, 1350))
            self.assertFalse(image.info)
            image.verify()
