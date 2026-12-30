import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import a2t_upgrade as upgrade
import agent_cli
import recording_queue


class UpgradeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.vault = self.root / "workspace"
        self.vault.mkdir()
        (self.vault / "Classification_Rules.md").write_text("| Demo | Tests | | | | |\n", encoding="utf-8")
        env = patch.dict(os.environ, {"LOCALAPPDATA": tmp.name, "XDG_CACHE_HOME": tmp.name,
                                      "AGENT2TOPIC_NO_UPDATE_CHECK": "", "AGENT2TOPIC_GITHUB_REPO": "",
                                      "PAGENT_GITHUB_REPO": ""})
        env.start()
        self.addCleanup(env.stop)

    def cli(self, *args):
        with redirect_stdout(io.StringIO()) as out:
            code = agent_cli.main(["--vault-dir", str(self.vault), *args, "--json"])
        return code, json.loads(out.getvalue())

    def test_explicit_check_uses_original_channel_and_ignores_daily_cache(self):
        with patch.object(upgrade, "detect", return_value=upgrade.Installation("pip")), \
                patch("urllib.request.urlopen") as get:
            get.return_value.__enter__.return_value.read.return_value = json.dumps({
                "info": {"version": "8.1.0"}, "urls": [{"packagetype": "bdist_wheel"}]})
            _, info = self.cli("version", "--check")
            self.assertEqual(info["latest_version"], "8.1.0")
            self.assertEqual(get.call_args.args[0].full_url, "https://pypi.org/pypi/agent2topic/json")
            get.return_value.__enter__.return_value.read.return_value = json.dumps({
                "tag_name": "v7.0.0"})
            _, info = self.cli("version", "--check", "--repo", "Example/Project")
            self.assertEqual(info["channel"], "github")
            self.assertIn("/Example/Project/releases/latest", get.call_args.args[0].full_url)

    def test_no_implicit_traffic_and_cache_including_offline_failures(self):
        with patch.object(upgrade, "query", return_value="4.2.0") as query, \
                patch.object(upgrade.time, "time", return_value=1000) as clock:
            self.cli("version")
            self.cli("status", "--compact")
            self.cli("rules", "--compact")
            with patch.dict(os.environ, {"AGENT2TOPIC_NO_UPDATE_CHECK": "1"}):
                upgrade.version_info("1.0.0", automatic=True)
            query.assert_not_called()
            for _ in range(2):
                self.assertTrue(upgrade.version_info("1.0.0", automatic=True)["update_available"])
            self.assertEqual(query.call_count, 1)
            clock.return_value += 86400
            query.side_effect = OSError("offline")
            for _ in range(2):
                self.assertFalse(upgrade.version_info("1.0.0", automatic=True)["checked_remote"])
            self.assertEqual(query.call_count, 2)
            self.assertIn("offline", self.cli("version", "--check")[1]["check_error"])

    def test_distribution_manager_detection_and_pinning(self):
        with patch.object(upgrade, "ROOT", self.root), patch.object(sys, "prefix", str(self.root / "agent2topic")), \
                patch.object(upgrade.importlib.metadata, "distribution") as dist, \
                patch.object(upgrade.shutil, "which", return_value="manager"), \
                patch.object(upgrade, "_run", return_value=str(self.root)) as run:
            dist.return_value.locate_file.return_value = upgrade.__file__
            dist.return_value.read_text.return_value = "pip\n"
            Path(sys.prefix).mkdir()
            for manager, marker in (("pip", None), ("pipx", "pipx_metadata.json"), ("uv", "uv-receipt.toml")):
                if marker:
                    (Path(sys.prefix) / marker).touch()
                install = upgrade.detect()
                self.assertEqual(install.manager, manager)
                cmd, = upgrade.commands(install, "2.3.4")
                self.assertEqual(cmd[-1], "agent2topic==2.3.4")
                self.assertEqual(cmd[0], sys.executable if manager == "pip" else manager)
            run.return_value = "unrelated"
            with self.assertRaisesRegex(ValueError, "different"):
                upgrade.commands(install, "2.3.4")

    def test_preview_confirmation_and_no_workspace_mutation(self):
        with patch.object(upgrade, "detect", return_value=upgrade.Installation("pip")), \
                patch.object(upgrade, "query", return_value="9.0.0"), \
                patch.object(upgrade, "_apply") as apply:
            code, info = self.cli("upgrade", "--version", "9.0.0", "--dry-run", "--yes")
            self.assertEqual((code, info["status"]), (0, "planned"))
            self.assertEqual(info["commands"][0][-1], "agent2topic==9.0.0")
            self.assertFalse((self.vault / "scripts").exists())
            self.assertEqual(self.cli("upgrade")[0], 1)
            apply.assert_not_called()
            with patch.object(sys, "argv", ["test.py"]):
                code, info = self.cli("upgrade", "--yes")
            self.assertEqual((code, info["status"]), (0, "upgraded"))
            apply.assert_called_once()

    def test_unsafe_version_yanked_or_downgrade_never_installs(self):
        with patch.object(upgrade, "_apply") as apply, patch("urllib.request.urlopen") as get:
            for value in ("", "1.2", "1.0.0b1", "9.0.0 --custom", "../bad"):
                self.assertEqual(self.cli("upgrade", "--yes", "--version", value)[0], 1)
            get.assert_not_called()
            get.return_value.__enter__.return_value.read.return_value = json.dumps({
                "info": {"version": "2.0.0"}, "urls": [{"packagetype": "bdist_wheel", "yanked": True}]})
            with self.assertRaisesRegex(ValueError, "active PyPI wheel"):
                upgrade.query("pypi", "1.0.0")
            with patch.object(upgrade, "query", return_value="1.0.0"):
                self.assertEqual(self.cli("upgrade", "--yes", "--version", "1.0.0")[0], 1)
                self.assertEqual(self.cli("upgrade", "--yes")[1]["status"], "current")
            apply.assert_not_called()

    def test_pending_held_and_incompatible_workspace_stop_before_network(self):
        with patch.object(upgrade, "query") as query:
            with recording_queue.transaction(self.vault) as db:
                db.execute("INSERT INTO recordings VALUES ('job','hash','id','saved','{}',0,NULL)")
            self.assertIn("recover", self.cli("upgrade", "--yes")[1]["message"])
            with patch.object(recording_queue, "pending", return_value=(0, [])), \
                    patch.object(upgrade.collection_policy, "status", return_value={"held": 1}):
                self.assertIn("Held", self.cli("upgrade", "--yes")[1]["message"])
            (self.vault / "scripts" / "organizer_metadata.json").write_text('{"schema_version":999}')
            self.assertIn("metadata", self.cli("upgrade", "--yes")[1]["message"])
            query.assert_not_called()

    def test_git_refuses_dirty_or_nonofficial_and_no_unverified_install(self):
        install = upgrade.Installation("git", self.root)
        for replies in ([" M README.md"], ["", "other"], ["", "https://github.com/" + upgrade.REPO, "topic"]):
            with patch.object(upgrade, "_run", side_effect=replies), self.assertRaises(ValueError):
                upgrade.commands(install, "3.0.0")
        with patch.object(upgrade, "_run", side_effect=["", "https://github.com/" + upgrade.REPO, "main"]):
            fetch, merge = upgrade.commands(install, "3.0.0")
            self.assertEqual(fetch[-1], "refs/tags/v3.0.0")
            self.assertIn("--ff-only", merge)
        with patch.object(upgrade, "_run", return_value="unexpected"), self.assertRaises(RuntimeError):
            upgrade._apply(upgrade.Installation("pip"), [["pip"]], "3.0.0")

    def test_windows_worker_reports_verified_or_failed_install(self):
        result = self.root / "result.json"
        with patch.object(upgrade, "detect", return_value=upgrade.Installation("pip")), \
                patch.object(upgrade, "_install") as install:
            args = (str(self.root / "a2t.exe"), "4.0.0", str(self.vault), "pip", str(result))
            upgrade._windows_worker(*args)
            self.assertEqual(json.loads(result.read_text())["status"], "upgraded")
            install.side_effect = RuntimeError("installer failure")
            upgrade._windows_worker(*args)
            self.assertEqual(json.loads(result.read_text())["status"], "error")

    @unittest.skipUnless(shutil.which("git"), "requires git")
    def test_git_fast_forward_uses_release_tag_not_main_tip(self):
        remote = self.root / "upstream"
        remote.mkdir()
        local = self.root / "checkout"

        def git(*args):
            return subprocess.check_output(["git", "-C", remote, "-c", "user.name=Example",
                                            "-c", "user.email=test@example.invalid", "-c", "commit.gpgsign=false",
                                            *args], env=os.environ.copy(), stderr=subprocess.PIPE)

        git("init", "-b", "main")
        script = remote / "scripts" / "agent_cli.py"
        script.parent.mkdir()
        for i in range(3):
            script.write_text(f"print('agent2topic 1.{i}.0')\n", encoding="ascii")
            git("add", "scripts")
            git("commit", "-m", "Sample release")
            if i == 0:
                git("clone", "--no-local", str(remote), str(local))
            if i == 1:
                git("tag", "v1.1.0")
        install = upgrade.Installation("git", local)
        run = upgrade._run

        def local_remote(args, **kwargs):
            if args[-3:] == ["remote", "get-url", "origin"]:
                return "https://github.com/" + upgrade.REPO + ".git"
            return run(args, **kwargs)

        with patch.object(upgrade, "_run", side_effect=local_remote):
            upgrade._apply(install, upgrade.commands(install, "1.1.0"), "1.1.0")
        self.assertEqual(git("-C", str(local), "rev-parse", "HEAD"), git("rev-parse", "v1.1.0"))
