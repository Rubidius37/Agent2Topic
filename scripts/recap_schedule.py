"""Independent monthly, quarterly and annual deadlines share one Windows trigger per vault."""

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
KEYS = {"monthly": KEY, "quarterly": "quarterly_schedule", "annual": "annual_schedule"}


def parser(actions):
    p = actions.add_parser("schedule", help="Manage optional Windows month-end, quarter-end and year-end drafts.")
    p.add_argument("action", choices=("enable", "status", "pause", "resume", "disable",
                                      "pause-all", "resume-all", "run"))
    p.add_argument("--cycle", choices=KEYS, default="monthly", help="Schedule to manage. Run checks all cycles.")
    p.add_argument("--at", help="End-of-period wall time, default 18:00.")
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
    if len(label) == 4:
        return f"{int(label) + 1:04d}"
    if "-Q" in label:
        year, q = map(int, label.split("-Q"))
        return f"{year + (q == 4):04d}-Q{q % 4 + 1}"
    year, m = map(int, label.split("-"))
    return f"{year + (m == 12):04d}-{m % 12 + 1:02d}"


def deadline(label, config):
    if len(label) == 4:
        year, m = int(label), 12
    elif "-Q" in label:
        year, q = map(int, label.split("-Q"))
        m = q * 3
    else:
        year, m = map(int, label.split("-"))
    h, minute = map(int, config["at"].split(":"))
    wall = datetime(year, m, calendar.monthrange(year, m)[1], h, minute, tzinfo=zone(config["timezone"]))
    return wall.astimezone(UTC)


def next_period(now, config):
    local = in_zone(now, config["timezone"])
    if config.get("cycle") == "annual":
        label = f"{local.year:04d}"
    elif config.get("cycle") == "quarterly":
        label = f"{local.year:04d}-Q{(local.month - 1) // 3 + 1}"
    else:
        label = local.strftime("%Y-%m")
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
                "'Your private recap is ready.', 5, 'Agent2Topic', 64)")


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
                              "or use recap refresh --period YYYY-MM, YYYY-Qn or YYYY." if config else
                              "Retry recap schedule disable to remove a leftover task.")
    return result


def _next_fire(configs, paused):
    return min((f for config in configs.values() if (f := _fire(config, paused))), default=None)


def _status(configs, cycle, paused, registered, now, receipts=(), failed=False):
    results = {}
    for key, config in configs.items():
        report = _report(config, paused, registered,
                         error=failed and (registered == "unknown" or config.get("incomplete", False)))
        fire = _fire(config, paused)
        if fire and fire <= now:
            report.update(incomplete=True, recovery="Run recap schedule run to retry due periods.")
        results[key] = report
    # Keep existing monthly status fields and expose the actual shared trigger.
    fire = _next_fire(configs, paused)
    return dict(results[cycle], status="error" if failed else "ok", cycle=cycle, schedules=results, drafts=receipts,
                next_trigger=fire.isoformat() if fire else None)


def _run_due(vault, metadata_path, db, configs, now, paused):
    receipts = []
    failed = announce = False
    batches = {}
    for key, config in configs.items():
        fire = _fire(config, paused)
        if not fire or fire > now:
            continue
        periods, upcoming = due(now, config)
        if periods:
            batches.setdefault(config["timezone"], {})[key] = periods, upcoming
        else:
            config.pop("retry", None)
    for name, jobs in batches.items():
        local = in_zone(now, name)
        batch = None
        for key, (periods, upcoming) in jobs.items():
            config = configs[key]
            try:
                # Reuse the index, but a damaged manual document in one cycle
                # must not stop the other cycles from advancing.
                if batch is None:
                    batch = career_cases.Monthly(vault, metadata_path, db, now=local)
                receipts.extend(career_cases.refresh(vault, metadata_path, db, periods, local, name, batch=batch))
            except (RuntimeError, OSError, ValueError):
                failed = True
                batch = None
                config.update(incomplete=True, retry=(now + timedelta(minutes=15)).isoformat())
            else:
                config.update(next_period=upcoming, last_success=local.isoformat(), incomplete=False)
                config.pop("retry", None)
                announce |= config["notify"]
    return receipts, failed, announce


def execute(vault, metadata_path, args, *, now=None, task=windows_task):
    action = args.action
    cycle = args.cycle
    vault = Path(vault).resolve()
    now = (now or datetime.now(UTC)).astimezone(UTC).replace(microsecond=0)
    if action != "enable" and (args.at or args.timezone or args.notify):
        raise ValueError("Use schedule enable to set time, timezone and notifications.")
    if action == "status":
        with queue._database(vault) as db:
            configs = {k: vis.get(db, v, {}) for k, v in KEYS.items()}
            paused = vis.get(db, "pause_all", False)
            pending = vis.get(db, "monthly_removal_pending", False)
        try:
            registered = task(vault, "check", _next_fire(configs, paused)) if (
                any(configs.values()) or pending) else "absent"
        except RuntimeError:
            registered = "unknown"
        return _status(configs, cycle, paused, registered, now, failed=pending and registered != "absent")

    if action == "enable" and not (vault / "Classification_Rules.md").is_file():
        raise ValueError("Select an initialized workspace.")
    if not vault.is_dir():
        raise ValueError("Select an existing workspace.")
    receipts = []
    failed = announce = False
    with VaultProcessLock(vault, "recap-schedule"), queue.transaction(vault) as db:
        configs = {k: vis.get(db, v, {}) for k, v in KEYS.items()}
        config = configs[cycle]
        paused = vis.get(db, "pause_all", False)
        if action == "enable":
            at = args.at or "18:00"
            if not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", at):
                raise ValueError("Use --at HH:MM in 24-hour time.")
            name = args.timezone or "local"
            zone(name)
            reset = not config or config["paused"]
            config.update(at=at, timezone=name, cycle=cycle, notify=args.notify, paused=False)
            if reset:
                _resume(config, now)
        elif action in ("pause-all", "resume-all"):
            before = paused
            paused = action == "pause-all"
            vis.put(db, "pause_all", paused)
            if paused and policy._table(db, "codex_turns"):
                db.execute("UPDATE codex_turns SET state='closed' WHERE state!='closed'")
            if before and not paused:
                for item in configs.values():
                    if item and not item["paused"]:
                        _resume(item, now)
            if not any(configs.values()):
                return _status(configs, cycle, paused, "absent", now)
        elif action == "disable":
            config.clear()
        elif action == "run":
            if not _next_fire(configs, paused):
                return _status(configs, cycle, paused, "inactive", now)
            receipts, failed, announce = _run_due(vault, metadata_path, db, configs, now, paused)
        elif not config:
            raise ValueError(f"Enable a {cycle} schedule first.")
        elif action == "pause":
            config["paused"] = True
        elif action == "resume" and config["paused"]:
            config["paused"] = False
            _resume(config, now)

        fire = _next_fire(configs, paused)
        try:
            registered = task(vault, "register" if fire else "remove", fire)
        except RuntimeError:
            # Always persist a stop. A leftover trigger will find no active schedule.
            if action == "enable":
                raise
            failed = True
            registered = "unknown"
        for key, config in configs.items():
            vis.put(db, KEYS[key], config)
        vis.put(db, "monthly_removal_pending", not fire and registered == "unknown")
    result = _status(configs, cycle, paused, registered, now, receipts, failed)
    if receipts and announce and not failed:
        try:
            notify()
        except RuntimeError:
            result["notification"] = "unavailable"
    return result


def _resume(config, now):
    config.update(next_period=next_period(now, config), incomplete=False)
    config.pop("retry", None)
