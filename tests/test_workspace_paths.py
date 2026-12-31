import os
import sys
import tempfile
import unittest
from unittest.mock import patch


ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SCRIPTS_DIR = os.path.join(ROOT_DIR, "scripts")
if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)

from workspace_paths import (  # noqa: E402
    find_workspace_from_cwd,
    resolve_active_workspace_dir,
    resolve_workspace_dir,
    resolve_workspace_state_dir,
)


class WorkspacePathTests(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {"AGENT2TOPIC_VAULT_DIR": "", "PAGENT_VAULT_DIR": ""})
        env.start()
        self.addCleanup(env.stop)

    def test_bundled_workspace_is_used_when_it_contains_rules(self):
        with tempfile.TemporaryDirectory() as root:
            script_dir = os.path.join(root, "scripts")
            workspace_dir = os.path.join(root, "Workspace")
            os.makedirs(script_dir)
            os.makedirs(workspace_dir)
            with open(
                os.path.join(workspace_dir, "Classification_Rules.md"),
                "w",
                encoding="utf-8",
            ) as file_obj:
                file_obj.write("rules")

            self.assertEqual(os.path.abspath(workspace_dir), resolve_workspace_dir(script_dir))
            self.assertEqual(workspace_dir, resolve_active_workspace_dir(script_dir, cwd=script_dir))
            self.assertEqual(script_dir, resolve_workspace_state_dir(script_dir, workspace_dir))

    def test_wheel_next_to_workspace_reads_the_same_index_as_an_external_install(self):
        with tempfile.TemporaryDirectory() as root:
            package = os.path.join(root, "site-packages")
            vault = os.path.join(root, "Workspace")
            os.makedirs(package)
            os.makedirs(vault)
            with open(os.path.join(vault, "Classification_Rules.md"), "w", encoding="utf-8") as rules:
                rules.write("rules")
            self.assertEqual(os.path.join(vault, "scripts"), resolve_workspace_state_dir(package, vault))

    def test_legacy_root_layout_remains_supported_without_workspace_rules(self):
        with tempfile.TemporaryDirectory() as root:
            script_dir = os.path.join(root, "scripts")
            os.makedirs(script_dir)
            with open(
                os.path.join(root, "Classification_Rules.md"),
                "w",
                encoding="utf-8",
            ) as file_obj:
                file_obj.write("rules")

            self.assertEqual(os.path.abspath(root), resolve_workspace_dir(script_dir))
            self.assertEqual(root, resolve_active_workspace_dir(script_dir, cwd=script_dir))

    def test_explicit_then_environment_then_cwd(self):
        with tempfile.TemporaryDirectory() as root:
            explicit = os.path.join(root, "explicit")
            current = os.path.join(root, "current")
            legacy = os.path.join(root, "legacy")
            os.environ["PAGENT_VAULT_DIR"] = legacy
            self.assertEqual(legacy, resolve_active_workspace_dir(SCRIPTS_DIR, cwd=root))
            os.environ["AGENT2TOPIC_VAULT_DIR"] = current
            self.assertEqual(current, resolve_active_workspace_dir(SCRIPTS_DIR, cwd=root))
            self.assertEqual(
                explicit, resolve_active_workspace_dir(SCRIPTS_DIR, cwd=root, explicit_vault_dir=explicit)
            )
            for invalid in ("", " "):
                with self.assertRaisesRegex(ValueError, "--vault-dir"):
                    resolve_active_workspace_dir(SCRIPTS_DIR, cwd=root, explicit_vault_dir=invalid)

    def test_cwd_discovery_walks_up_to_find_external_project_workspace(self):
        with tempfile.TemporaryDirectory() as external_project:
            ws = os.path.join(external_project, "Workspace")
            subdir = os.path.join(external_project, "src", "components")
            os.makedirs(ws)
            os.makedirs(subdir)
            with open(os.path.join(ws, "Classification_Rules.md"), "w", encoding="utf-8") as f:
                f.write("rules")

            self.assertEqual(os.path.abspath(ws), find_workspace_from_cwd(subdir))
            self.assertEqual(
                os.path.abspath(ws),
                resolve_active_workspace_dir(SCRIPTS_DIR, cwd=subdir),
            )

    def test_for_init_creates_workspace_in_external_cwd(self):
        with tempfile.TemporaryDirectory() as external_project, patch(
            "workspace_paths.find_workspace_from_cwd", return_value=None
        ):
            resolved = resolve_active_workspace_dir(
                SCRIPTS_DIR, cwd=external_project, for_init=True
            )
            self.assertEqual(
                os.path.abspath(os.path.join(external_project, "Workspace")),
                resolved,
            )


if __name__ == "__main__":
    unittest.main()
