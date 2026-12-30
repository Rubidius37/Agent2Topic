"""Opt-in month-end scheduling. No background process or agent session required."""

import argparse
import base64
import calendar
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import re
import subprocess
import sys
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import career_cases
import collection_policy as policy
from process_lock import VaultProcessLock
import recording_queue as queue
import visibility as vis


UTC = timezone.utc
KEY = "monthly_schedule"


def parser(actions):
    p = actions.add_parser("schedule", help="Manage optional Windows month-end drafts.")
    p.add_argument("action", choices=("enable", "status", "pause", "resume", "disable",
                                      "pause-all", "resume-all", "run"))
    p.add_argument("--at", help="Month-end wall time, default 18:00.")
    p.add_argument("--timezone", help="local, UTC, +09:00, or an installed IANA time zone.")
    p.add_argument("--notify", action="store_true", help="Show one generic Windows completion notice.")
    p.add_argument("--json", action="store_true", default=argparse.SUPPRESS)


def zone(name):
    if name == "local":
        return None
    if name == "UTC":
        return UTC
    if re.fullmatch(r"[+-](?:[01]\d|2[0-3]):[0-5]\d", name):
        offset = timedelta(hours=int(name[1:3]), minutes=int(name[4:]))
        return timezone(offset if name[0] == "+" else -offset)
    try:
        return ZoneInfo(name)
    except (ValueError, ZoneInfoNotFoundError):
        raise ValueError("Unknown timezone. Try local, UTC or a fixed offset like +09:00.") from None


def in_zone(instant, name):
    return instant.astimezone(zone(name))


def following(label):
    year, m = map(int, label.split("-"))
    return f"{year + (m == 12):04d}-{m % 12 + 1:02d}"


def deadline(label, config):
    year, m = map(int, label.split("-"))
    h, minute = map(int, config["at"].split(":"))
    wall = datetime(year, m, calendar.monthrange(year, m)[1], h, minute, tzinfo=zone(config["timezone"]))
    return wall.astimezone(UTC)


def next_period(now, config):
    label = in_zone(now, config["timezone"]).strftime("%Y-%m")
    return following(label) if deadline(label, config) <= now else label


def due(now, config):
    label = config["next_period"]
    periods = []
    while deadline(label, config) <= now:
        periods.append(label)
        label = following(label)
    return periods, label


# Static program. Arguments and paths are data in the child environment, never
# interpolated into PowerShell source. Bind the task to the interactive user.
_TASK = r"""
$ErrorActionPreference = 'Stop'
$sid = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
$name = "Agent2Topic-Monthly-$sid-$env:A2T_TASK_KEY"
$service = New-Object -ComObject 'Schedule.Service'
$service.Connect()
$root = $service.GetFolder('\')
$old = $null
try { $old = $root.GetTask($name) } catch {
    if ($_.Exception.GetBaseException().HResult -ne -2147024894) { throw }
}
if ($old -and $old.Definition.RegistrationInfo.Description -ne $name) { throw 'Task conflict' }
switch ($env:A2T_TASK_OP) {
    'check' {
        if ($old -and $old.Enabled) {
            $trigger = $old.Definition.Triggers.Item(1)
            $action = $old.Definition.Actions.Item(1)
            if ($trigger.StartBoundary -eq $env:A2T_DUE -and $action.Path -eq $env:A2T_EXE -and
                $action.Arguments -eq $env:A2T_ARGS -and $action.WorkingDirectory -eq $env:A2T_DIR) {
                'registered'
            } else { 'mismatch' }
        } else { 'absent' }
    }
    'remove' {
        if ($old) { $root.DeleteTask($name, 0) }
        'absent'
    }
    'register' {
        $task = $service.NewTask(0)
        $task.RegistrationInfo.Description = $name
        $task.Principal.UserId = $sid
        $task.Principal.LogonType = 3
        $task.Settings.StartWhenAvailable = $true
        $task.Settings.DisallowStartIfOnBatteries = $false
        $task.Settings.StopIfGoingOnBatteries = $false
        $task.Settings.RestartInterval = 'PT15M'
        $task.Settings.RestartCount = 3
        $trigger = $task.Triggers.Create(1)
        $trigger.StartBoundary = $env:A2T_DUE
        $action = $task.Actions.Create(0)
        $action.Path = $env:A2T_EXE
        $action.Arguments = $env:A2T_ARGS
        $action.WorkingDirectory = $env:A2T_DIR
        $null = $root.RegisterTaskDefinition($name, $task, 6, $sid, $null, 3)
        'registered'
    }
}
"""


def _powershell(script, **values):
    command = base64.b64encode(script.encode("utf-16le")).decode("ascii")
    program = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    try:
        return subprocess.run([str(program), "-NoProfile", "-NonInteractive", "-EncodedCommand", command],
                              env={**os.environ, **values}, capture_output=True, timeout=25, check=True,
                              creationflags=subprocess.CREATE_NO_WINDOW).stdout.decode("ascii").strip()
    except (OSError, subprocess.SubprocessError, UnicodeError):
        raise RuntimeError("Windows Task Scheduler unavailable. Check schedule status.") from None


def windows_task(vault, operation, fire):
    if os.name != "nt":
        if operation == "check":
            return "unsupported"
        raise RuntimeError("Automatic scheduling requires Windows. Use recap refresh --period YYYY-MM.")
    python = Path(sys.executable)
    if python.with_name("pythonw.exe").exists():
        python = python.with_name("pythonw.exe")
    arguments = subprocess.list2cmdline(["-E", "-s", str(Path(__file__).with_name("agent_cli.py").resolve()),
                                       "--vault-dir", ".", "recap", "schedule", "run"])
    result = _powershell(_TASK, A2T_TASK_OP=operation, A2T_TASK_KEY=vis.digest(os.path.normcase(str(vault)))[:24],
                         A2T_EXE=str(python), A2T_ARGS=arguments, A2T_DIR=str(vault),
                         A2T_DUE=fire.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ") if fire else "")
    if result not in ("registered", "absent", "mismatch"):
        raise RuntimeError("Unexpected Task Scheduler response.")
    return result


def notify():
    _powershell("$null = (New-Object -ComObject WScript.Shell).Popup("
                "'Your monthly recap is ready.', 5, 'Agent2Topic', 64)")


def _fire(config, paused):
    if not config or paused or config["paused"]:
        return None
    if config.get("retry"):
        return datetime.fromisoformat(config["retry"])
    return deadline(config["next_period"], config)


def _report(config, paused, registered, receipts=(), error=False):
    fire = _fire(config, paused)
    name = config.get("timezone", "local")
    result = dict(status="error" if error else "ok", enabled=bool(config),
                  paused=config.get("paused", False), pause_all=paused, registration=registered,
                  timezone=name, at=config.get("at"), notify=config.get("notify", False),
                  next_run=in_zone(fire, name).isoformat() if fire else None,
                  next_period=config.get("next_period") if fire else None,
                  last_success=config.get("last_success"), incomplete=config.get("incomplete", False),
                  drafts=receipts)
    if error or result["incomplete"] or (fire and registered != "registered"):
        result["recovery"] = ("Check the index and schedule status. Retry with recap schedule run "
                              "or use recap refresh --period YYYY-MM." if config else
                              "Retry recap schedule disable to remove a leftover task.")
    return result


def execute(vault, metadata_path, args, *, now=None, task=windows_task):
    action = args.action
    vault = Path(vault).resolve()
    now = (now or datetime.now(UTC)).astimezone(UTC).replace(microsecond=0)
    if action != "enable" and (args.at or args.timezone or args.notify):
        raise ValueError("Use schedule enable to set time, timezone and notifications.")
    if action == "status":
        with queue._database(vault) as db:
            config = vis.get(db, KEY, {})
            paused = vis.get(db, "pause_all", False)
            pending_removal = vis.get(db, "monthly_removal_pending", False)
        try:
            registered = task(vault, "check", _fire(config, paused)) if (
                config or pending_removal) else "absent"
        except RuntimeError:
            registered = "unknown"
        result = _report(config, paused, registered, error=pending_removal and registered != "absent")
        fire = _fire(config, paused)
        if fire and fire <= now:
            result.update(incomplete=True, recovery="Run recap schedule run to retry the due month.")
        return result

    if action == "enable" and not (vault / "Classification_Rules.md").is_file():
        raise ValueError("Select an initialized workspace.")
    if not vault.is_dir():
        raise ValueError("Select an existing workspace.")
    receipts = []
    failed = False
    with VaultProcessLock(vault, "monthly-schedule"), queue.transaction(vault) as db:
        config = vis.get(db, KEY, {})
        paused = vis.get(db, "pause_all", False)
        if action == "enable":
            at = args.at or "18:00"
            if not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", at):
                raise ValueError("Use --at HH:MM in 24-hour time.")
            name = args.timezone or "local"
            zone(name)
            if not config or config["paused"]:
                config = dict(at=at, timezone=name, paused=False, notify=args.notify,
                              last_success=config.get("last_success"))
                config["next_period"] = next_period(now, config)
            else:
                config.update(at=at, timezone=name, notify=args.notify)
        elif action in ("pause-all", "resume-all"):
            before = paused
            paused = action == "pause-all"
            vis.put(db, "pause_all", paused)
            if paused and policy._table(db, "codex_turns"):
                db.execute("UPDATE codex_turns SET state='closed' WHERE state!='closed'")
            if before and not paused and config and not config["paused"]:
                _resume(config, now)
            if not config:
                return _report({}, paused, "absent")
        elif action == "disable":
            config = {}
        elif action == "run":
            if not _fire(config, paused):
                return _report(config, paused, "inactive")
            periods, upcoming = due(now, config)
            if periods:
                try:
                    local = in_zone(now, config["timezone"])
                    receipts = career_cases.refresh(vault, metadata_path, db, periods, local, config["timezone"])
                except (RuntimeError, OSError, ValueError):
                    failed = True
                    config.update(incomplete=True, retry=(now + timedelta(minutes=15)).isoformat())
                else:
                    config.update(next_period=upcoming, last_success=local.isoformat(), incomplete=False)
                    config.pop("retry", None)
        elif not config:
            raise ValueError("Enable a monthly schedule first.")
        elif action == "pause":
            config["paused"] = True
        elif action == "resume" and config["paused"]:
            config["paused"] = False
            _resume(config, now)

        fire = _fire(config, paused)
        try:
            registered = task(vault, "register" if fire else "remove", fire)
        except RuntimeError:
            # Always persist a stop. A leftover trigger will find no active schedule.
            if action == "enable":
                raise
            failed = True
            registered = "unknown"
        vis.put(db, KEY, config)
        vis.put(db, "monthly_removal_pending", not config and registered == "unknown")
    result = _report(config, paused, registered, receipts, failed)
    if receipts and config.get("notify") and not failed:
        try:
            notify()
        except RuntimeError:
            result["notification"] = "unavailable"
    return result


def _resume(config, now):
    config.update(next_period=next_period(now, config), incomplete=False)
    config.pop("retry", None)
