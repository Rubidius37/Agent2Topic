"""Opt-in Windows shortcuts. No autostart, background classifier or open port at rest."""

import os
from pathlib import Path
import subprocess
import sys


def launch(vault, args):
    if sys.platform != "win32":
        raise ValueError("Use a2t dashboard on this platform.")
    root = Path(__file__).resolve().parent
    vault = Path(vault).resolve()
    if not (vault / "Classification_Rules.md").is_file():
        raise ValueError("Choose a workspace with Classification_Rules.md.")
    exe = Path(sys.executable).with_name("pythonw.exe")
    if not exe.is_file():
        raise ValueError("Windows Python with pythonw.exe is required for dashboard shortcuts.")
    target = Path(args.output).absolute() if getattr(args, "output", None) else None
    if target and (target.suffix.lower() != ".lnk" or target.exists() or not target.parent.is_dir()):
        raise ValueError("Choose an unused .lnk path in an existing folder.")
    cmd = [str(root / "agent_cli.py"), "--vault-dir", str(vault)]
    dash = subprocess.list2cmdline(cmd + ["dashboard", "--port", "0", "--no-update-check"])
    tray = args.subcommand == "tray"
    env = dict(os.environ, A2T_ICON=str(root / "viewer_ui" / "a2t.ico"),
               A2T_PROGRAM=str(exe), A2T_DIRECTORY=str(vault), A2T_ACTION=args.subcommand,
               A2T_ARGS=subprocess.list2cmdline(cmd + ["tray"]) if getattr(args, "tray", False) else dash,
               A2T_LINK=str(target or ""), A2T_NAME="Agent2Topic Tray" if getattr(args, "tray", False)
               else "Agent2Topic Dashboard")
    powershell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    command = [str(powershell), "-NoProfile", "-NonInteractive", "-STA", "-WindowStyle", "Hidden",
               "-Command", (root / "viewer_ui" / "launcher.ps1").read_text(encoding="utf-8")]
    if tray:
        subprocess.Popen(command, env=env, creationflags=subprocess.CREATE_NO_WINDOW)
    else:
        result = subprocess.run(command, env=env, creationflags=subprocess.CREATE_NO_WINDOW)
        if result.returncode:
            raise RuntimeError("Could not create the shortcut. Choose a new location with --output.")
    return 0
