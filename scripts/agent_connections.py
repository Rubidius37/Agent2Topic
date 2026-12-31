"""Generate local hook configuration fragments without reading or editing agent settings."""

import os
from pathlib import Path
import re
import shlex
import sys


# Prompt, completion, cleanup. Gemini CLI measures command timeouts in milliseconds.
_EVENTS = {
    "codex": ("~/.codex/hooks.json", ("UserPromptSubmit", "Stop", "Interrupt")),
    "claude": ("~/.claude/settings.json", ("UserPromptSubmit", "Stop", "SessionEnd")),
    "gemini": ("~/.gemini/settings.json", ("BeforeAgent", "AfterAgent", "SessionEnd")),
}
_TIMEOUTS = (5, 60, 3)


def _launcher():
    """Pin the running installation, never a command found in an agent's project."""
    invoked = Path(sys.argv[0])
    if sys.platform == "win32":
        # pip console scripts can strip the .exe suffix from sys.argv[0].
        if invoked.name.casefold() in {"a2t", "agent2topic"}:
            invoked = invoked.with_suffix(".exe")
        names = {"a2t.exe", "agent2topic.exe"}
    else:
        names = {"a2t", "agent2topic"}
    if invoked.is_absolute() and invoked.name.casefold() in names and invoked.is_file():
        return [str(invoked)]

    # A source checkout and a dashboard shortcut launch the script directly.
    # Keep the interpreter path inside its venv even when python is a symlink.
    python = Path(sys.executable)
    if python.name.casefold() == "pythonw.exe":
        python = python.with_name("python.exe")
    script = Path(__file__).resolve().with_name("agent_cli.py")
    if not python.is_absolute() or not python.is_file() or not script.is_file():
        raise ValueError("Run connect from an installed A2T launcher or a complete source checkout.")
    return [str(python), "-E", "-B", str(script)]


def _command(agent, argv, windows):
    if agent == "claude":
        return {"command": argv[0], "args": argv[1:]}
    if windows:
        quoted = ["'" + word.replace("'", "''") + "'" if not re.fullmatch(r"[-\w]+", word)
                  else word for word in argv]
        return {"command": "& " + " ".join(quoted)}
    return {"command": shlex.join(argv)}


def _prefix(vault_dir):
    raw = os.fspath(vault_dir)
    if not isinstance(raw, str) or not raw.strip() or not raw.isprintable():
        raise ValueError("Choose a workspace directory without control characters.")
    prefix = [*_launcher(), "--vault-dir", os.path.abspath(raw)]
    windows = sys.platform == "win32"
    # Gemini expands environment variables before the shell sees quoting.
    # Claude also substitutes path placeholders in exec-form arguments.
    if any(not word.isprintable() or re.search(r"\$(?:\w|\{)|%\w+%", word) for word in prefix):
        raise ValueError("Use paths without control characters or environment placeholders.")
    # PowerShell treats typographic quotes as delimiters too.
    if windows and any(re.search("[‘’‚‛“”„‟]", word) for word in prefix):
        raise ValueError("Use paths without typographic quotes in PowerShell hooks.")
    return prefix


def cli_prefix(vault_dir):
    return _command("shell", _prefix(vault_dir), sys.platform == "win32")["command"]


def build(vault_dir):
    """Return one mergeable fragment per agent, all bound to the same journal."""
    prefix = _prefix(vault_dir)
    windows = sys.platform == "win32"
    result = {}
    for agent, (file, events) in _EVENTS.items():
        hooks = {}
        for event, seconds in zip(events, _TIMEOUTS):
            command = _command(agent, [*prefix, agent + "-hook"], windows)
            timeout = seconds * 1000 if agent == "gemini" else seconds
            hooks[event] = [{"hooks": [{"type": "command", **command, "timeout": timeout}]}]
        result[agent] = {"file": file, "config": {"hooks": hooks}}
    return result
