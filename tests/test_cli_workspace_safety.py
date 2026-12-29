"""Exercise public CLI workspace selection without touching an installed workspace."""

import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import agent_cli  # noqa: E402


class CliWorkspaceTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        self.project = self.root / "project"
        self.project.mkdir()
        self.site = self.root / "venv" / "Lib" / "site-packages"
        self.site.mkdir(parents=True)
        for mock in (
            patch.dict(os.environ, {"AGENT2TOPIC_VAULT_DIR": "", "PAGENT_VAULT_DIR": ""}),
            patch("os.getcwd", return_value=str(self.project)),
            patch.object(agent_cli, "SCRIPT_DIR", str(self.site)),
        ):
            mock.start()
            self.addCleanup(mock.stop)

    def call(self, *args, success=True):
        out = io.StringIO()
        with redirect_stdout(out):
            rc = agent_cli.main([*args, "--json"])
        self.assertEqual(rc == 0, success, out.getvalue())
        return json.loads(out.getvalue())

    def test_missing_workspace_never_falls_back_to_installation_or_bundled_logs(self):
        # The temporary directory may itself live below a configured workspace.
        with patch("workspace_paths.find_workspace_from_cwd", return_value=None):
            self.assertEqual(self.call("version")["status"], "ok")
            for layout in ("installed", "legacy", "bundled"):
                if layout != "installed":
                    target = self.site.parent
                    if layout == "bundled":
                        target = target / "Workspace"
                        target.mkdir()
                    (target / "Classification_Rules.md").write_text(
                        agent_cli.DEFAULT_RULES_TEMPLATE, encoding="utf-8"
                    )
                before = self.snapshot()
                for args in [
                    ("append", "--path", "Projects/Alpha", "--create-rule",
                     "--content", "Fictional entry", "--no-update"),
                    ("rule-add", "--path", "Projects/Alpha", "--no-update"),
                    ("update",),
                    ("classify", "--source-id", "12345678", "--clear-manual"),
                    ("search", "--compact", "--query", "Alpha"),
                ]:
                    with self.subTest(layout=layout, command=args[0]):
                        result = self.call(*args, success=False)
                        self.assertEqual(result["status"], "error")
                        self.assertIn("init --here", result["message"])
                        self.assertIn("--vault-dir", result["message"])
                        self.assertEqual(before, self.snapshot())

    def snapshot(self):
        return {
            path: path.read_bytes() if path.is_file() else None
            for path in self.root.rglob("*")
        }

    def test_init_here_overrides_environment_and_allows_local_append(self):
        other = self.root / "other"
        with patch.dict(os.environ, {"AGENT2TOPIC_VAULT_DIR": str(other)}):
            result = self.call("init", "--here")
        self.assertFalse(other.exists())
        workspace = self.project / "Workspace"
        self.assertEqual(Path(result["workspace_dir"]), workspace)
        entry = self.call(
            "append", "--path", "Knowledge/Architecture", "--content", "Fictional entry",
            "--no-update",
        )
        self.assertIn("Fictional entry", (workspace / entry["log_path"]).read_text(encoding="utf-8"))
        self.assertFalse((self.site.parent / "Daily_Logs").exists())

    def test_explicit_target_overrides_environment_and_discovered_workspace(self):
        self.call("init", "--here")
        explicit = self.root / "explicit"
        other = self.root / "other"
        with patch.dict(os.environ, {"AGENT2TOPIC_VAULT_DIR": str(other)}):
            entry = self.call(
                "--vault-dir", str(explicit), "append", "--path", "Knowledge/Architecture",
                "--content", "Fictional entry", "--no-update",
            )
        self.assertTrue((explicit / entry["log_path"]).is_file())
        self.assertFalse((self.project / "Workspace" / entry["log_path"]).exists())
        self.assertFalse(other.exists())


if __name__ == "__main__":
    unittest.main()
