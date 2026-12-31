"""Validate generated fragments without reading or installing live agent settings."""

import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))
import agent_connections as connections  # noqa: E402


def _first(item):
    return next(iter(item["config"]["hooks"].values()))[0]["hooks"][0]


class ConnectionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name).resolve()
        self.vault = self.folder / "오늘's logs & reports; $(2026)"

    def test_config_fragments_share_an_absolute_vault_and_only_setup_hooks(self):
        expected = {
            "codex": ("~/.codex/hooks.json", ["UserPromptSubmit", "Stop", "Interrupt"]),
            "claude": ("~/.claude/settings.json", ["UserPromptSubmit", "Stop", "SessionEnd"]),
            "gemini": ("~/.gemini/settings.json", ["BeforeAgent", "AfterAgent", "SessionEnd"]),
        }
        with patch.object(connections, "_launcher", return_value=["/opt/a2t tools/a2t"]), \
                patch.object(sys, "platform", "linux"):
            snippets = json.loads(json.dumps(connections.build(self.vault)))
        self.assertEqual(snippets.keys(), expected.keys())
        for agent, (path, names) in expected.items():
            item = snippets[agent]
            self.assertEqual(set(item), {"file", "config"})
            self.assertEqual(item["file"], path)
            self.assertEqual(set(item["config"]), {"hooks"})
            hooks = item["config"]["hooks"]
            self.assertEqual(list(hooks), names)
            for name, seconds in zip(names, [5, 60, 3]):
                group, = hooks[name]
                self.assertEqual(set(group), {"hooks"})
                handler, = group["hooks"]
                self.assertEqual(handler["type"], "command")
                self.assertEqual(handler["timeout"], seconds * (1000 if agent == "gemini" else 1))
                args = ([handler["command"], *handler["args"]] if agent == "claude"
                        else shlex.split(handler["command"]))
                self.assertEqual(args, ["/opt/a2t tools/a2t", "--vault-dir", str(self.vault), agent + "-hook"])
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_installed_launcher_and_windows_quoting(self):
        launcher = self.folder / "Installed tools" / "a2t.exe"
        launcher.parent.mkdir()
        launcher.touch()
        with patch.object(sys, "argv", [str(launcher.with_suffix(""))]), patch.object(sys, "platform", "win32"):
            out = connections.build(self.vault)
        for agent, item in out.items():
            first = _first(item)
            if agent == "claude":
                self.assertEqual(first["command"], str(launcher))
                self.assertEqual(first["args"], ["--vault-dir", str(self.vault), "claude-hook"])
            else:
                program = str(launcher).replace("'", "''")
                vault = str(self.vault).replace("'", "''")
                self.assertEqual(first["command"], f"& '{program}' --vault-dir '{vault}' {agent}-hook")

    def test_source_checkout_uses_its_own_interpreter_and_script(self):
        with patch.object(sys, "argv", ["agent_cli.py"]):
            item = _first(connections.build("Local workspace")["claude"])
        self.assertEqual(item["command"], sys.executable)
        vault = os.path.abspath("Local workspace")
        self.assertEqual(item["args"], ["-E", "-B", str(SCRIPTS / "agent_cli.py"), "--vault-dir", vault, "claude-hook"])

    def test_native_shell_keeps_paths_and_json_input_intact(self):
        helper = self.folder / "Read arguments.py"
        helper.write_text("import json, sys\nprint(json.dumps([sys.argv[1:], json.load(sys.stdin)]))\n",
                          encoding="utf-8")
        payload = {"session_id": "example", "hook_event_name": "Stop"}
        with patch.object(connections, "_launcher", return_value=[sys.executable, str(helper)]):
            result = connections.build(self.vault)
        for agent, item in result.items():
            handler = _first(item)
            if agent == "claude":
                args = [handler["command"], *handler["args"]]
            elif os.name == "nt":
                shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
                args = [str(shell), "-NoProfile", "-NonInteractive", "-Command", handler["command"]]
            else:
                args = ["/bin/sh", "-c", handler["command"]]
            reply = subprocess.run(args, input=json.dumps(payload), text=True, capture_output=True,
                                   timeout=15, check=True, cwd=self.folder)
            self.assertEqual(json.loads(reply.stdout), [["--vault-dir", str(self.vault), agent + "-hook"], payload])

    def test_refuse_control_characters_and_agent_placeholder_expansion(self):
        for path in ("", "   ", "line\nbreak", "x\0y", "x\u202ey", "$HOME/notes", "${VAR}/journal", "%TMP%",
                     "notes/$GEMINI_SESSION_ID", "${CLAUDE_PROJECT_DIR}"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                connections.build(path)
        with patch.object(sys, "platform", "win32"), self.assertRaises(ValueError):
            connections.build(self.folder / "Smart’quote")
        with patch.object(connections, "_launcher", return_value=["/bin/$GEMINI_PROJECT_DIR"]), \
                self.assertRaises(ValueError):
            connections.build(self.vault)
        self.assertFalse(self.vault.exists())
