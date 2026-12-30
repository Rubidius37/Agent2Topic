"""Offline release gates. Never publish from a test."""

from hashlib import sha256
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import release_check as release


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dist = Path(temp.name)
        self.wheel = self.dist / "agent2topic-1.3.0-py3-none-any.whl"
        self.source = self.dist / "agent2topic-1.3.0.tar.gz"
        self.wheel.write_bytes(b"wheel")
        self.source.write_bytes(b"archive")
        for mock in (patch.object(release, "DIST", self.dist),
                     patch.dict(os.environ, GITHUB_REF_TYPE="tag", GITHUB_REF_NAME="v1.3.0")):
            mock.start()
            self.addCleanup(mock.stop)

    def test_tag_must_match_and_unexpected_files_never_ship(self):
        self.assertEqual(release.artifacts(), ("1.3.0", self.wheel, self.source))
        with patch.dict(os.environ, GITHUB_REF_NAME="v1.2.0"), self.assertRaisesRegex(RuntimeError, "Tag"):
            release.artifacts()
        (self.dist / "notes.txt").touch()
        with self.assertRaisesRegex(RuntimeError, "Unexpected"):
            release.artifacts()

    def test_rebuild_must_not_replace_published_files(self):
        data = {"urls": [{"filename": f.name, "digests": {"sha256": sha256(f.read_bytes()).hexdigest()},
                          "yanked": False} for f in (self.wheel, self.source)]}
        with patch("urllib.request.urlopen", side_effect=lambda *a, **kw: io.BytesIO(json.dumps(data).encode())):
            release.pypi(*release.artifacts())
            self.wheel.write_bytes(b"other build")
            with self.assertRaisesRegex(RuntimeError, "Different bytes"):
                release.pypi(*release.artifacts())

    def test_smoke_tests_select_previous_stable_release(self):
        wheel = [{"packagetype": "bdist_wheel", "yanked": False}]
        releases = {"1.1.0": wheel, "1.2.0": wheel, "1.2.1": [], "1.2.5rc1": wheel,
                    "1.2.2": [dict(wheel[0], yanked=True)], "1.3.0": wheel, "2.0.0": wheel}
        with patch("urllib.request.urlopen", return_value=io.BytesIO(json.dumps({"releases": releases}).encode())), \
                patch.object(release, "smoke") as smoke:
            release.verify("1.3.0")
            self.assertEqual(smoke.call_count, 2)
            smoke.assert_called_with("1.3.0", "agent2topic==1.3.0", "1.2.0")
