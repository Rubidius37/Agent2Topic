"""Index size, compatibility, and the backup hook at the publication boundary."""

from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from test_agent_cli import RULES, hierarchical_classifier as hc
import review_ops


class IndexStorageTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        (self.root / "Classification_Rules.md").write_text(RULES, encoding="utf-8")
        daily = self.root / "Daily_Logs"
        daily.mkdir()
        (daily / "2025-02-01.md").write_text(
            "# Projects\n## Alpha\n### Testing\n\n"
            + "".join(f"###### Example {i}\n\nTest 문서 {i}.\n\n" for i in range(8)),
            encoding="utf-8",
        )
        self.index = self.root / "scripts" / hc.PRODUCTION_METADATA_FILE
        self.maintenance = Mock()
        module = patch.dict(sys.modules, backup_storage=SimpleNamespace(maintain=self.maintenance))
        module.start()
        self.addCleanup(module.stop)

    def classify(self, *extra, production=True, cleanup=False):
        args = ["--vault-dir", str(self.root), *extra]
        if production:
            args.extend(["--production", "--output-dir", "Subject", "--review-dir", "Topic_Reviews",
                         "--metadata-file", self.index.name])
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(out):
            result = hc._main_unlocked(args, privacy_cleanup=True) if cleanup else hc.main(args)
        self.assertEqual(result, 0, out.getvalue())
        return out.getvalue()

    def test_legacy_index_is_compacted_without_changing_cached_records(self):
        self.classify()
        initial = hc.load_metadata(self.index)
        self.assertEqual(len(initial["entries"]), 8)
        pretty = json.dumps(initial, ensure_ascii=False, indent=2).encode()
        self.index.write_bytes(pretty)
        self.assertIn("Reused classifications: 8", self.classify("--incremental"))
        result = hc.load_metadata(self.index)
        self.assertEqual(result["entries"], initial["entries"])
        self.assertEqual(result["documents"], initial["documents"])
        self.assertLess(self.index.stat().st_size, len(pretty) * 0.9)
        self.assertIn("문서".encode(), self.index.read_bytes())

        entry = next(iter(result["entries"].values()))
        review_ops._update_entry_manual_heading_path(result, entry, self.index, ["Projects", "Alpha"])
        self.assertEqual(self.index.read_bytes(),
                         json.dumps(result, ensure_ascii=False, separators=(",", ":")).encode())

    def test_maintenance_runs_only_after_successful_production_publication(self):
        self.classify("--dry-run")
        self.classify(production=False)
        self.classify(cleanup=True)
        self.maintenance.assert_not_called()
        self.maintenance.side_effect = OSError("locked")
        self.assertIn("backup maintenance", self.classify())
        self.maintenance.assert_called_once_with(str(self.root))
        self.assertEqual(len(hc.load_metadata(self.index)["entries"]), 8)


if __name__ == "__main__":
    unittest.main()
