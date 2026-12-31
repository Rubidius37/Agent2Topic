"""Per-source recap choices, independent of collection and blocking rules."""

from collections import ChainMap
from dataclasses import replace
from datetime import date
from pathlib import Path
import re

import career_cases
import privacy_cleanup
from process_lock import VaultProcessLock, get_vault_lock_path
import recording_queue
from review_ops import ReviewError
import visibility


def visible(access, sid, entry):
    if not re.fullmatch(r"[0-9a-f]{8,64}", sid) or not entry.get("source_fingerprint"):
        return False
    paths = visibility.paths(entry)
    heading = entry.get("source_heading_path") or []
    primary = entry.get("primary_category") or (paths[0] if paths else heading[:-1])
    return (sid not in access.retired and entry.get("state") != "superseded"
            and not access.hidden(sid, [primary, heading, *paths], entry.get("session")))


def flags(access, sid, entry):
    """For a visible record, preview a source opt-in without overruling its parents."""
    if not access.is_candidate(entry) or not "0000-00-00" < entry.get("date", "") <= date.today().isoformat():
        return False, False
    if access.recap(sid, entry):
        return True, True
    choices = ChainMap({("source", sid): "include"}, access.choices)
    return False, replace(access, choices=choices).recap(sid, entry)


def revision(entries):
    """Catch edits re-indexed since opening the dashboard, even with the same Source ID."""
    return visibility.digest([(sid, row.get("source_fingerprint"), row.get("source_heading_path"),
                               row.get("source_path"), row.get("matched_categories"), row.get("state"),
                               row.get("supersedes"), row.get("session"))
                              for sid, row in entries.items()])


def _parse(body):
    if (not isinstance(body, dict) or body.keys() != {"visibility", "scope_revision", "choices"}
            or type(body["visibility"]) is not int or body["visibility"] < 0
            or not isinstance(body["scope_revision"], str)
            or not re.fullmatch("[0-9a-f]{64}", body["scope_revision"])
            or not isinstance(body["choices"], list) or not 1 <= len(body["choices"]) <= 1000):
        raise ReviewError("Invalid recap selection.")
    choices = {}
    for item in body["choices"]:
        if (not isinstance(item, dict) or item.keys() != {"source_id", "include"}
                or not isinstance(item["source_id"], str)
                or not re.fullmatch("[0-9a-f]{8,64}", item["source_id"])
                or type(item["include"]) is not bool or item["source_id"] in choices):
            raise ReviewError("Invalid recap selection.")
        choices[item["source_id"]] = item["include"]
    return choices


def _apply(vault, index, db, body, choices):
    batch = career_cases.Monthly(vault, index, db)
    state = batch.access
    version = state.revision + state.choices_version + state.cases_version
    if version != body["visibility"] or revision(batch.entries) != body["scope_revision"]:
        raise ReviewError("The dashboard changed. Reload before saving.", 409)

    # Use the recap's resolved replacements, not just the raw state in the index.
    active = {key[-1]: entry for key, entry, _ in batch.rows if key[-1] in choices}
    updates = []
    for sid, include in choices.items():
        entry = active.get(sid)
        if not entry or not visible(state, sid, entry):
            raise ReviewError("Record unavailable.", 403)
        eligible, can_include = flags(state, sid, entry)
        if not can_include:
            raise ReviewError("Check the record status and parent exclusions.", 403)
        source = vault / entry["source_path"]
        if (source.resolve() != source or not source.is_relative_to(vault / "Daily_Logs")
                or source.suffix.casefold() != ".md"):
            raise ReviewError("Record unavailable.", 403)
        if source not in batch.inputs:
            batch.inputs[source] = career_cases._stamp(source)
        if not batch.verify(sid):
            raise ReviewError("The source changed. Refresh the index.", 409)
        if include != eligible:
            updates.append((sid, "include" if include else "exclude"))

    batch.check()
    if updates:
        visibility.initialize(db)
        db.executemany("INSERT OR REPLACE INTO privacy_rules VALUES ('source', ?, ?)", updates)
        visibility.put(db, "choices_version", state.choices_version + 1)
        privacy_cleanup.invalidate_private(vault)
        version += 1
    return dict(status="ok", visibility=version, changed=len(updates))


def update(vault, index_path, body):
    from dashboard_start import _local

    choices = _parse(body)
    try:
        root, index = Path(vault).absolute(), Path(index_path).absolute()
        lock = Path(get_vault_lock_path(root))
        if (root == root.parent or root.resolve() != root
                or index != privacy_cleanup.state_dir(root) / "organizer_metadata.json"):
            raise ReviewError("Workspace files unavailable.", 409)
        for directory in reversed(lock.parents):
            _local(directory, directory=True)
        _local(lock, directory=False)
        with VaultProcessLock(root, "dashboard-scope"):
            _local(index.parent, directory=True)
            _local(index, directory=False)
            _local(root / "Classification_Rules.md", directory=False)
            store = lock.parent / "recordings"
            if _local(store, directory=True):
                for item in store.iterdir():
                    _local(item, directory=False)
            with recording_queue.transaction(root) as db:
                return _apply(root, index, db, body, choices)
    except (RuntimeError, OSError, ValueError, KeyError, TypeError):
        raise ReviewError("Check the workspace and reload before saving.", 409) from None
