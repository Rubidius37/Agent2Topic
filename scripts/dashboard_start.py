"""One locally confirmed manual note for a new, unprotected journal."""

from datetime import date
import os
from pathlib import Path
import re
import stat
import unicodedata

import agent_cli
from collection_content import collection_entry
from process_lock import VaultProcessLock, get_vault_lock_path
import recording_queue
from review_ops import ReviewError
import visibility
from workspace_paths import resolve_workspace_state_dir


def _component(name):
    # Every category can become a folder, including keyword matches in existing rules.
    return (not re.search(r'[\\/:*?"<>|\x00-\x1f]', name)
            and not name.endswith((".", " "))
            and not re.fullmatch(r"(?:con|prn|aux|nul|com[0-9¹²³]|lpt[0-9¹²³])",
                                 name.split(".")[0].rstrip(), re.I))


def _request(body):
    invalid = "Enter a project, a title and a short note without private details."
    if (not isinstance(body, dict) or body.keys() != {"project", "title", "content", "visibility"}
            or type(body["visibility"]) is not int or body["visibility"] < 0):
        raise ReviewError(invalid)
    fields = {}
    for key, limit in (("project", 60), ("title", 120), ("content", 4096)):
        text = body[key]
        if not isinstance(text, str) or not text.strip() or len(text) > limit:
            raise ReviewError(invalid)
        if key == "content":
            text = text.replace("\r\n", "\n")
        if any(unicodedata.category(c) in {"Cc", "Cf", "Cs", "Zl", "Zp"}
               and not (key == "content" and c == "\n") for c in text):
            raise ReviewError(invalid)
        fields[key] = text.strip()

    project = fields["project"]
    title, content = fields["title"], fields["content"]
    if (not re.fullmatch(r"[\w .+&()#-]+", project) or not any(c.isalnum() for c in project)
            or not _component(project) or agent_cli.is_category_header(["Projects", project])
            or (os.name != "nt" and len(title.encode("utf-8")) > 239)
            or agent_cli.is_meaningless_content(content) or agent_cli.extract_entry_metadata(content)["files"]
            or re.search(r"\]\s*[\[(]|\x60{3}|~~~", title + "\n" + content)):
        raise ReviewError(invalid)
    today = date.today().isoformat()
    request = dict(raw_category_path=f"Projects/{project}", title=title, content=content,
                   log_file=f"{today[:7]}/{today}.md", date_str=today, kind="note",
                   auto_create_rule=True, escape_headings=True, supersedes=None)
    # The user is typing a manual note. Keep the privacy and transcript filters
    # without requiring workplace keywords or changing the vault's collection mode.
    if not collection_entry(request, "personal", automatic=False):
        raise ReviewError(invalid)
    return request


def _check(condition):
    if not condition:
        raise ReviewError("First note unavailable. Check the workspace and reload.", 409)


def _local(path, *, directory):
    """Check existing components before a helper can follow a link or open a device."""
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    _check(not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)
    _check(stat.S_ISDIR(info.st_mode) if directory
           else stat.S_ISREG(info.st_mode) and info.st_nlink == 1)
    return True


def _empty_tree(folder):
    if not _local(folder, directory=True):
        return
    for child in folder.iterdir():
        if child.name in {".gitkeep", ".gitignore", ".DS_Store"}:
            _local(child, directory=False)
        else:
            _empty_tree(child)


def _check_files(root, index, rules):
    state = index.parent
    _local(state, directory=True)
    _local(index, directory=False)
    _local(state / "source_id_backups", directory=True)
    _local(state / "reports", directory=True)
    _local(state / "reports" / "hierarchical_classification_report.md", directory=False)
    _local(root / "attachments", directory=True)
    store = root / "scripts" / ".runtime" / "recordings"
    if _local(store, directory=True):
        for item in store.iterdir():
            _local(item, directory=False)
    for folder in ("Daily_Logs", "Subject", "Topic_Reviews"):
        _empty_tree(root / folder)

    if _local(rules, directory=False):
        tree = agent_cli.parse_rules_from_markdown(rules)
        _check(not tree.errors and all(_component(path[-1]) for path in tree.nodes))
    metadata = agent_cli.load_metadata(index)
    _check(not any(metadata.get(key) for key in ("entries", "documents", "preserved", "review_paths")))
    _check(not any(metadata.get("stats", {}).get(key) for key in ("source_files", "source_units")))
    return metadata


def first_record(vault, index_path, body):
    request = _request(body)
    root, index = Path(vault).absolute(), Path(index_path).absolute()
    rules = root / "Classification_Rules.md"
    try:
        _check(root != root.parent and ".." not in root.parts)
        lock = Path(get_vault_lock_path(root))
        for directory in reversed(lock.parents):
            _local(directory, directory=True)
        _local(lock, directory=False)
        state = resolve_workspace_state_dir(agent_cli.SCRIPT_DIR, root)
        _check(index == Path(state) / "organizer_metadata.json")
        with VaultProcessLock(root, "dashboard-start"):
            metadata = _check_files(root, index, rules)
            # Authorize and save together so a concurrent privacy change cannot slip through.
            with recording_queue.transaction(root) as db:
                access = visibility.snapshot(db)
                access.check(metadata)
                version = access.revision + access.choices_version + access.cases_version
                _check(version == body["visibility"] and not access.config and not access.pause_all
                       and not access.retired and "include" not in access.choices.values()
                       and not db.execute("SELECT 1 FROM recordings LIMIT 1").fetchone())
                agent_cli.ensure_workspace_initialized(root)
                result = agent_cli._save(db, str(root), str(rules), str(index), None, request)
            try:
                _, error = agent_cli._index_saved(str(root), str(index), None, result)
            except (OSError, RuntimeError, ValueError, ReviewError):
                # The note is durable. Never ask the user to submit it again.
                return {"status": "saved"}
            return {"status": "saved" if error else "ok"}
    except (RuntimeError, OSError, ValueError, TypeError, AttributeError, ReviewError):
        raise ReviewError("First note unavailable. Check the workspace and reload.", 409) from None
