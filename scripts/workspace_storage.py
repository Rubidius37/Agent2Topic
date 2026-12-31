"""Local storage inventory. Only the backup manager is allowed to change files."""

import os
from pathlib import Path
import stat
import time

import backup_storage
from workspace_paths import resolve_workspace_state_dir


_LABELS = {
    "daily": "Daily logs", "topics": "Topic documents", "reviews": "Topic reviews",
    "backups": "Journal backups", "index": "Search index",
    "attachments": "Attachments", "other": "Rules, runtime and reports",
}


def _safe_dir(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    return stat.S_ISDIR(info.st_mode) and not _redirected(info)


def _redirected(info):
    return bool(getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def overview(root):
    """Count logical bytes in known A2T areas, never unrelated files in a project checkout."""
    root = Path(root).absolute()
    config = backup_storage.settings(root)
    state = Path(resolve_workspace_state_dir(os.path.dirname(__file__), root))
    totals = {key: {"bytes": 0, "files": 0} for key in _LABELS}
    skipped = 0

    def count(key, path, *, tree=False):
        nonlocal skipped
        pending = [path]
        while pending:
            item = pending.pop()
            try:
                info = item.lstat()
                if _redirected(info):
                    skipped += 1
                elif stat.S_ISREG(info.st_mode):
                    totals[key]["bytes"] += info.st_size
                    totals[key]["files"] += 1
                elif tree and stat.S_ISDIR(info.st_mode):
                    pending.extend(item.iterdir())
                else:
                    skipped += 1
            except FileNotFoundError:
                continue
            except OSError:
                skipped += 1

    if _safe_dir(root):
        for name, key in (("Daily_Logs", "daily"), ("Subject", "topics"),
                          ("Topic_Reviews", "reviews"), ("attachments", "attachments"),
                          ("Subject_Hierarchical", "topics"), ("Topic_Reviews_Hierarchical", "reviews"),
                          ("scheduled_runs", "other"), ("Career", "other")):
            count(key, root / name, tree=True)
        count("other", root / "Classification_Rules.md")
        # The bundled layout stores the generated index next to the application.
        # Never count its package, environment, repository or other scripts.
        if _safe_dir(state):
            count("backups", state / "source_id_backups", tree=True)
            for name in ("organizer_metadata.json", "organizer_metadata_hierarchical.json"):
                count("index", state / name)
            count("other", state / "reports", tree=True)
            count("other", state / ".runtime", tree=True)
        if state != root / "scripts" and _safe_dir(root / "scripts"):
            count("other", root / "scripts" / ".runtime", tree=True)
    return dict(status="ok", total_bytes=sum(item["bytes"] for item in totals.values()),
                categories=totals, skipped_count=skipped, policy=config)


def sources():
    """Estimate from file sizes and local project locations. Never open sessions or databases."""
    import agent_rewind as reader
    from import_history import AGENTS, READERS

    home = Path.home()
    result = {}
    for agent in AGENTS:
        folder = home
        if agent in reader.SOURCES:
            default = home / ("." + agent)
            env = {"codex": "CODEX_HOME", "claude": "CLAUDE_CONFIG_DIR"}.get(agent)
            folder = Path((os.environ.get(env) if env else None) or default).absolute()
        group = dict(bytes=0, files=0, compressed_bytes=0)
        if not _safe_dir(folder) or any(not _safe_dir(p) for p in folder.parents):
            continue
        if agent in READERS:
            paths = READERS[agent].inputs(agent, home, history_only=True)
        else:
            paths = reader._files(folder, True) if agent == "codex" else reader._project_files(folder, agent)
        for path in set(paths):
            try:
                info = path.lstat()
            except OSError:
                continue
            if stat.S_ISREG(info.st_mode) and not _redirected(info):
                group["files"] += 1
                group["bytes"] += info.st_size
                if path.suffix == ".zst":
                    group["compressed_bytes"] += info.st_size
        if group["files"]:
            result[agent] = group
    return result


def _size(n):
    for suffix, factor in (("GB", 10**9), ("MB", 10**6), ("kB", 1000)):
        if n >= factor:
            return f"{n / factor:.2f} {suffix}"
    return f"{n} B"


def run(root, args):
    action = args.storage_action
    if action != "clean" and (args.days is not None or args.automatic or args.confirm is not None):
        raise ValueError("Use --days, --automatic and --confirm with 'storage clean' only.")
    if action != "show" and args.sources:
        raise ValueError("Use --sources with 'storage show' only.")
    if action == "disable":
        return backup_storage.disable(root), ["Automatic backup cleanup is off. Backups were left in place."]
    if action == "show":
        data = overview(root)
        lines = [f"A2T files | {_size(data['total_bytes'])}"]
        lines.extend(f"  {_LABELS[k]} | {_size(v['bytes'])} ({v['files']})" for k, v in data["categories"].items())
        if data["skipped_count"]:
            lines.append(f"Skipped {data['skipped_count']} inaccessible entries or links.")
        cfg = data["policy"]
        lines.append(f"Automatic backup cleanup | {'on' if cfg['automatic'] else 'off'} ({cfg['days']} days)")
        if args.sources:
            data["sources"] = sources()
            lines.append("Separate local history estimates, including shared databases and archived Codex sessions")
            lines.extend(f"  {k} | {_size(v['bytes'])} ({v['files']})" for k, v in data["sources"].items())
        return data, lines

    days = args.days if args.days is not None else backup_storage.settings(root)["days"]
    opts = dict(days=days, automatic=True if args.automatic else None)
    preview = args.confirm is None
    result = (backup_storage.preview(root, **opts) if preview
              else backup_storage.apply(root, args.confirm, **opts))
    lines = [("Preview only" if preview else "Cleanup complete") + " | " + _size(result["reclaim_bytes"]),
             f"Keep all automatic backups for {days} days, then the last per file and backup day.",
             f"Older copies {'to remove' if preview else 'removed'}: {result['remove_count']} | gzip: {result['compress_count']} | "
             f"skipped: {result['skipped_count']}"]
    if result["automatic"]:
        lines.append("Automatic cleanup runs at most once a day after journal updates.")
    if preview:
        lines.append("Removal is permanent. Repeat with the same options and --confirm " + result["token"])
    return dict(result, preview=preview), lines


def dashboard(server, root, action, payload):
    """Only a preview issued by this dashboard may authorize a one-time cleanup."""
    if not isinstance(payload, dict) or not server.storage_lock.acquire(blocking=False):
        raise ValueError("Invalid request or storage is busy.")
    try:
        if not payload and action == "show":
            return overview(root)
        if not payload and action == "sources":
            return dict(status="ok", sources=sources())
        if not payload and action == "disable":
            server.storage_preview = None
            return backup_storage.disable(root)
        if action == "preview" and set(payload) == {"days", "automatic"} and type(payload["automatic"]) is bool:
            server.storage_preview = None
            args = dict(days=payload["days"], automatic=True if payload["automatic"] else None)
            result = backup_storage.preview(root, **args)
            server.storage_preview = (time.monotonic(), result["token"], args)
            return result
        if action == "apply" and set(payload) == {"token"}:
            saved, server.storage_preview = server.storage_preview, None
            if saved and time.monotonic() - saved[0] < 900 and saved[1] == payload["token"]:
                return backup_storage.apply(root, saved[1], **saved[2])
        raise ValueError("Invalid storage request. Preview again.")
    finally:
        server.storage_lock.release()
