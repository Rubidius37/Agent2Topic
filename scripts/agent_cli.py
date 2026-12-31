"""Unified CLI for AI agents (Codex, Claude Code, OpenCode) and human inspection."""

import argparse
from datetime import date
import json
import os
import re
import secrets
import subprocess
import sys

import collection_policy as policy
import recap
import recap_schedule
import career_cases
import recording_queue
import visibility
import topic_controls
from atomic_io import StateFileError, atomic_write_text, filesystem_path
from document_utils import (
    ENTRY_STATES, extract_entry_metadata, normalize_file_reference, normalize_rel_path, source_date_key,
)
from hierarchical_classifier import (
    ANY_UNIT_HEADING_RE,
    CATEGORY_LEVELS,
    HEADING_RE,
    SourceUnit,
    classify_unit,
    is_meaningless_content,
    iter_active_source_id_matches,
    marker_order,
    replace_active_source_id_comments,
    source_id_comment,
    count_daily_markdown_files,
    is_category_header,
    is_markdown_blockquote_line,
    is_table_divider,
    load_metadata,
    normalize_name,
    parse_markdown_into_units,
    parse_rules_from_markdown,
    source_lines_with_code_context,
    source_unit_fingerprint,
    split_markdown_table_row,
)
from process_lock import (
    LOCK_BUSY_EXIT_CODE,
    ProcessLockUnavailable,
    VaultProcessLock,
    print_lock_error,
)
from review_ops import (
    ReviewError,
    apply_manual_categories,
    build_review_items,
    locate_source_unit,
    remove_manual_categories,
    run_production_classifier,
)
from retrieval import Query, add_review, clip, pack_page, serialize, source_window
from workspace_paths import (
    WORKSPACE_DIRECTORY_NAME,
    resolve_active_workspace_dir,
    resolve_workspace_dir,
    resolve_workspace_state_dir,
)


SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_VAULT_DIR = resolve_workspace_dir(SCRIPT_DIR)
PAGENT_VERSION = "2.0.0"

DEFAULT_CONTEXT_MAX_CHARS = 12000
DEFAULT_REVIEW_ENTRY_CHARS = 1200
DEFAULT_ENTRIES_MODE_CHARS = 4000
DEFAULT_SEARCH_ENTRY_CHARS = 600

DEFAULT_RULES_TEMPLATE = """\
# Classification Rules

The table below defines the 5-level hierarchical topic tree. **Keep the 6 columns and column order unchanged.**

## Active Rules

| Level 1 | Level 2 | Level 3 | Level 4 | Level 5 | Keywords |
| :--- | :--- | :--- | :--- | :--- | :--- |
| Projects | Sample Project | Planning | Requirements | | |
| | | Testing | Functional Test | | |
| | | | Regression Test | | |
| Knowledge | Architecture | | | | architecture, design |
| | Debugging | | | | bugfix, root cause |
"""

PERSONAL_RULES = """\
| Personal | Interests | | | | hobby, hobbies, 취미 |
| | Daily Life | | | | family, vacation, 가족, 여행 |
"""


def split_category_path(raw_path):
    if isinstance(raw_path, (list, tuple)):
        parts = [str(part).strip() for part in raw_path if str(part).strip()]
    else:
        parts = [
            part.strip()
            for part in re.split(r"[/>]", str(raw_path or ""))
            if part.strip()
        ]
    if not 1 <= len(parts) <= CATEGORY_LEVELS:
        raise ValueError(
            f"Category path must have between 1 and {CATEGORY_LEVELS} levels: {raw_path}"
        )
    return tuple(parts)


def sanitize_agent_body_headings(content):
    """Convert H1-H6 headings inside agent body text to bold lines so they never split Topic (H1-H5) or Entry (H6) units."""
    out = []
    for line, in_code in source_lines_with_code_context(content, keepends=True):
        if in_code or is_markdown_blockquote_line(line):
            out.append(line)
            continue
        stripped = line.rstrip("\r\n")
        ending = line[len(stripped):]
        match = ANY_UNIT_HEADING_RE.match(stripped)
        if match:
            title = match.group(2).strip()
            out.append((f"**{title}**" if title else stripped) + ending)
        else:
            out.append(line)
    return "".join(out)


def parse_file_list(raw_files):
    if not raw_files:
        return []
    if isinstance(raw_files, (list, tuple)):
        chunks = []
        for item in raw_files:
            chunks.extend(str(item or "").split(","))
    else:
        chunks = str(raw_files).split(",")
    seen = set()
    result = []
    for chunk in chunks:
        cleaned = normalize_file_reference(chunk)
        if cleaned and cleaned.casefold() not in seen:
            seen.add(cleaned.casefold())
            result.append(cleaned)
    return result


def detect_git_head_commit(cwd=None):
    try:
        res = subprocess.run(
            ["git", "rev-parse", "--short=12", "HEAD"],
            cwd=cwd or os.getcwd(),
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=5,
        )
        if res.returncode == 0:
            sha = res.stdout.strip()
            if re.fullmatch(r"[0-9a-fA-F]{7,40}", sha):
                return sha.lower()
    except Exception:
        pass
    return None


def _truncate_text(text, limit, source_id=None):
    raw = str(text or "")
    if limit is None or limit < 0:
        return raw, False
    if len(raw) <= limit:
        return raw, False
    if limit == 0:
        return "", bool(raw)
    suffix = (
        f"\n...(truncated; run 'a2t source --id {source_id}' for full text)"
        if source_id and limit >= 80
        else "…"
    )
    if limit <= len(suffix):
        return raw[: max(0, limit - 1)] + ("…" if limit >= 1 else ""), True
    keep = max(0, limit - len(suffix))
    return raw[:keep].rstrip() + suffix, True


def ensure_workspace_initialized(vault_dir, *, mode="work"):
    vault_real = os.path.realpath(vault_dir)
    daily_dir = os.path.join(vault_real, "Daily_Logs")
    attachments_dir = os.path.join(vault_real, "attachments")
    rules_path = os.path.join(vault_real, "Classification_Rules.md")

    created = []
    for folder in (vault_real, daily_dir, attachments_dir):
        if not os.path.isdir(filesystem_path(folder)):
            os.makedirs(filesystem_path(folder), exist_ok=True)
            rel = normalize_rel_path(os.path.relpath(folder, vault_real))
            created.append(rel if rel != "." else WORKSPACE_DIRECTORY_NAME)

    if not os.path.isfile(filesystem_path(rules_path)):
        rules = DEFAULT_RULES_TEMPLATE + (PERSONAL_RULES if mode == "personal" else "")
        atomic_write_text(rules_path, rules)
        created.append("Classification_Rules.md")

    return {
        "workspace_dir": vault_real,
        "rules_path": rules_path,
        "created": created,
    }


def add_rule_to_markdown(rules_filepath, raw_path, raw_keywords=""):
    parts = split_category_path(raw_path)
    keywords = [k.strip() for k in str(raw_keywords or "").split(",") if k.strip()]

    tree = parse_rules_from_markdown(rules_filepath)
    if tree.errors:
        raise ValueError(f"Classification_Rules.md has existing errors: {'; '.join(tree.errors)}")

    resolved = tree.resolve_manual_path(parts)
    if resolved and len(resolved) == len(parts):
        existing_node = tree.nodes.get(resolved)
        existing_kw = set(existing_node.keywords) if existing_node else set()
        new_kw = [k for k in keywords if k.casefold() not in existing_kw]
        if not new_kw:
            return {
                "changed": False,
                "path": list(resolved),
                "keywords": list(existing_node.keywords) if existing_node else [],
            }
        parts = resolved

    with open(filesystem_path(rules_filepath), "r", encoding="utf-8", newline="") as file_obj:
        original = file_obj.read()
    newline = "\r\n" if "\r\n" in original else "\n"
    had_final_newline = original.endswith(("\n", "\r"))
    lines = original.splitlines()

    last_table_index = None
    inherited = [""] * CATEGORY_LEVELS
    matching_row_index = None
    matching_row_cells = None

    for idx, raw_line in enumerate(lines):
        stripped = raw_line.strip()
        if not stripped.startswith("|"):
            continue
        cells = split_markdown_table_row(stripped)
        if len(cells) < CATEGORY_LEVELS:
            continue
        if is_table_divider(cells) or is_category_header(cells):
            last_table_index = idx
            continue
        last_table_index = idx
        path_cells = cells[:CATEGORY_LEVELS]
        for col_idx, cell in enumerate(path_cells):
            if not cell:
                continue
            inherited[col_idx] = cell
            for child_idx in range(col_idx + 1, CATEGORY_LEVELS):
                inherited[child_idx] = ""
        populated = [i for i, v in enumerate(inherited) if v]
        if populated:
            deepest = max(populated)
            row_path = tuple(inherited[: deepest + 1])
            if len(row_path) == len(parts) and all(
                normalize_name(a) == normalize_name(b) for a, b in zip(row_path, parts)
            ):
                matching_row_index = idx
                matching_row_cells = list(cells)

    if last_table_index is None:
        raise ValueError("Could not locate the category table in Classification_Rules.md.")

    canonical_parts = list(parts)
    parent = ()
    for idx, part in enumerate(canonical_parts):
        matched = tree.match_child(parent, part)
        if matched:
            canonical_parts[idx] = matched[-1]
            parent = matched
        else:
            parent = parent + (part,)

    if matching_row_index is not None and matching_row_cells is not None:
        while len(matching_row_cells) <= CATEGORY_LEVELS:
            matching_row_cells.append("")
        existing_kw_list = [
            v.strip() for v in matching_row_cells[CATEGORY_LEVELS].split(",") if v.strip()
        ]
        existing_kw_norm = {v.casefold() for v in existing_kw_list}
        for kw in keywords:
            if kw.casefold() not in existing_kw_norm:
                existing_kw_list.append(kw)
                existing_kw_norm.add(kw.casefold())
        matching_row_cells[CATEGORY_LEVELS] = ", ".join(existing_kw_list)
        lines[matching_row_index] = "| " + " | ".join(matching_row_cells[: CATEGORY_LEVELS + 1]) + " |"
        final_keywords = existing_kw_list
    else:
        row_cells = [
            canonical_parts[i] if i < len(canonical_parts) else ""
            for i in range(CATEGORY_LEVELS)
        ]
        row_cells.append(", ".join(keywords))
        new_row = "| " + " | ".join(row_cells) + " |"
        lines.insert(last_table_index + 1, new_row)
        final_keywords = keywords

    updated = newline.join(lines)
    if had_final_newline:
        updated += newline

    atomic_write_text(rules_filepath, updated)
    validated_tree = parse_rules_from_markdown(rules_filepath)
    if validated_tree.errors:
        atomic_write_text(rules_filepath, original)
        raise ValueError(
            f"Rule update rejected due to validation error: {'; '.join(validated_tree.errors)}"
        )
    return {
        "changed": True,
        "path": canonical_parts,
        "keywords": final_keywords,
    }


def _entry_position(existing, tree, resolved, merge_same_topic):
    """Return a character offset and just the headings missing at that point."""
    headings = [f"{'#' * level} {name}" for level, name in enumerate(resolved, 1)]
    if not existing or not merge_same_topic:
        return len(existing), headings

    # Work only with actual heading lines, never quoted or fenced examples.
    # Keep the last matching branch in legacy logs containing repeated paths.
    stack = []
    best = None
    nested_body = False
    offset = 0
    for line, in_code in source_lines_with_code_context(existing, keepends=True):
        match = None if in_code else HEADING_RE.match(line.rstrip("\r\n"))
        if match:
            level = len(match.group(1))
            while stack and stack[-1][0] >= level:
                stack.pop()
            parent = stack[-1][1] if stack else ()
            path = (tree.match_child(parent, match.group(2))
                    if parent is not None and len(parent) == level - 1 else None)
            stack.append((level, path))
            if path and tuple(resolved[:level]) == path and (not best or level >= best[0]):
                best = (level, None)
                nested_body = False
            elif best and best[1] is None:
                depth = best[0]
                # Write a parent's own entries before its children. New subtopics
                # go after all existing children but before the next sibling.
                # Unknown nested headings can be part of a handwritten body.
                # Never cut that body in two or attach it to the new entry.
                if level <= depth or (depth == len(resolved) and (path or level <= 2)):
                    best = (depth, offset)
                elif depth == len(resolved):
                    nested_body = True
        offset += len(line)

    if not best:
        return len(existing), headings
    depth, boundary = best
    position = len(existing) if boundary is None else boundary
    # A handwritten subheading still owns the following text in Markdown.
    # Reopen just the last topic level so the new H6 isn't nested under it.
    if nested_body:
        depth -= 1
    return position, headings[depth:]


def _log_target(vault_dir, log_file, date_str):
    daily_root = os.path.realpath(os.path.join(vault_dir, "Daily_Logs"))
    if log_file:
        cleaned = str(log_file).replace("\\", "/").lstrip("/")
        if cleaned.casefold().startswith("daily_logs/"):
            cleaned = cleaned[len("daily_logs/"):]
        if not cleaned.casefold().endswith(".md"):
            cleaned += ".md"
    else:
        cleaned = f"{date_str or date.today().isoformat()}.md"
    target_path = os.path.realpath(os.path.join(daily_root, *cleaned.split("/")))
    try:
        inside = os.path.commonpath([target_path, daily_root]) == daily_root
    except ValueError:
        inside = False
    if not inside or target_path == daily_root:
        raise ValueError(f"Log file must be inside Daily_Logs: {cleaned}")
    return target_path


def _read_body():
    """Keep piped Korean Markdown intact on Windows consoles."""
    if hasattr(sys.stdin, "buffer") and not sys.stdin.isatty():
        return sys.stdin.buffer.read().decode("utf-8-sig")
    return sys.stdin.read()


def _entry_body(body, files, kind, commit, agent, session, state, supersedes):
    normalized_files = parse_file_list(files)
    normalized_kind = str(kind or "").strip().lower() or None
    normalized_commit = str(commit or "").strip() or None
    normalized_agent = str(agent or "").strip() or None
    normalized_session = str(session or "").strip() or None

    meta_lines = []
    if normalized_kind:
        meta_lines.append(f"**Kind**: {normalized_kind}")
    if normalized_files:
        formatted_files = ", ".join(f"`{f}`" for f in normalized_files)
        meta_lines.append(f"**Files**: {formatted_files}")
    if normalized_commit:
        meta_lines.append(f"**Commit**: `{normalized_commit}`")
    if normalized_agent:
        meta_lines.append(f"**Agent**: `{normalized_agent}`")
    if normalized_session:
        meta_lines.append(f"**Session**: `{normalized_session}`")
    if state:
        meta_lines.append(f"**State**: {state}")
    if supersedes:
        meta_lines.append(f"**Supersedes**: `{supersedes}`")
    if any(len(line.splitlines()) != 1 for line in meta_lines):
        raise ValueError("Entry metadata must use single-line values.")
    if meta_lines:
        body = "\n".join(meta_lines) + "\n\n" + body
    return (body, meta_lines, normalized_files, normalized_kind, normalized_commit,
            normalized_agent, normalized_session)


def _screen_topics(origin, config, rules_path, request, task_id):
    """Use the same heading, metadata and body that the classifier will see."""
    if origin is None:
        if config is not None:
            raise policy.Denied()
        return
    origin.check(config)
    policy.inspect_fields(origin, request, task_id, config["mode"])
    try:
        tree = parse_rules_from_markdown(rules_path)
    except (OSError, ValueError):
        raise policy.Denied() from None
    if tree.errors:
        raise policy.Denied()
    resolved = tree.resolve_manual_path(split_category_path(request["raw_category_path"]))
    if not resolved:
        raise policy.Denied()
    title = (request["title"] or "").strip() or resolved[-1]
    body, *_ = _entry_body(
        sanitize_agent_body_headings((request["content"] or "").strip()),
        *(request[k] for k in ("files", "kind", "commit", "agent", "session", "state", "supersedes"))
    )
    unit = SourceUnit(title, [f"###### {title}", "", body], tuple(resolved), tuple(resolved), 1)
    _screen_unit(origin, config, tree, unit)


def _screen_unit(origin, config, tree, unit):
    if policy.mentions_blocked(config, tree, unit.content):
        raise policy.Denied()
    for path in [unit.category_path, *classify_unit(unit, tree)["paths"]]:
        ref = policy.topic(path)
        if ref not in origin.topics:
            origin.topics.append(ref)
    origin.check(config)


def append_log_entry(
    vault_dir,
    rules_path,
    raw_category_path,
    content,
    title=None,
    date_str=None,
    log_file=None,
    auto_create_rule=False,
    escape_headings=True,
    files=None,
    kind=None,
    commit=None,
    agent=None,
    session=None,
    merge_same_topic=True,
    state=None,
    supersedes=None,
    source_id=None,
    guard=None,
):
    body = str(content or "").strip()
    if not body:
        raise ValueError("Entry content must not be empty.")
    if escape_headings:
        body = sanitize_agent_body_headings(body)
    if is_meaningless_content(body):
        raise ValueError("Entry content must include text.")
    if any(iter_active_source_id_matches(body)):
        raise ValueError("Quote or fence Source ID examples in the entry body.")
    body_meta = extract_entry_metadata(body)
    if body_meta["state"] or body_meta["supersedes"]:
        raise ValueError("Use --state or --supersedes for lifecycle metadata. Fence examples.")
    if title and len(str(title).splitlines()) > 1:
        raise ValueError("Entry title must be a single line.")
    parts = split_category_path(raw_category_path)
    tree = parse_rules_from_markdown(rules_path)
    if tree.errors:
        raise ValueError(f"Classification_Rules.md has errors: {'; '.join(tree.errors)}")

    resolved = tree.resolve_manual_path(parts)
    if not resolved:
        if auto_create_rule:
            rule_res = add_rule_to_markdown(rules_path, parts)
            resolved = tuple(rule_res["path"])
            tree = parse_rules_from_markdown(rules_path)
        else:
            raise ValueError(
                f"Category path '{' > '.join(parts)}' is not in Classification_Rules.md. "
                "Pass --create-rule or run 'rule-add' first."
            )

    target_path = _log_target(vault_dir, log_file, date_str)

    (body, meta_lines, normalized_files, normalized_kind, normalized_commit,
     normalized_agent, normalized_session) = _entry_body(
        body, files, kind, commit, agent, session, state, supersedes
    )

    existing = ""
    if os.path.isfile(filesystem_path(target_path)):
        with open(filesystem_path(target_path), "r", encoding="utf-8", newline="") as file_obj:
            existing = file_obj.read()
    source_id = source_id or secrets.token_hex(8)
    updated, entry_title, reused_topic_headings = _compose_entry(
        target_path, tree, resolved, existing, merge_same_topic, title, meta_lines, source_id, body, guard)
    atomic_write_text(target_path, updated)
    rel_log_path = normalize_rel_path(
        os.path.relpath(target_path, os.path.realpath(vault_dir))
    )
    return {
        "log_path": rel_log_path,
        "source_id": source_id,
        "state": state,
        "supersedes": supersedes,
        "category_path": list(resolved),
        "title": entry_title,
        "kind": normalized_kind,
        "files": normalized_files,
        "commit": normalized_commit,
        "agent": normalized_agent,
        "session": normalized_session,
        "reused_topic_headings": reused_topic_headings,
        "merged_into_last_unit": reused_topic_headings,
    }


def _compose_entry(target_path, tree, resolved, existing, merge_same_topic, title, meta_lines,
                   source_id, body, guard=None):
    """Build and verify one journal insertion before the atomic write."""
    position, heading_lines = _entry_position(existing, tree, resolved, merge_same_topic)
    reused_topic_headings = not heading_lines
    entry_title = str(title).strip() if title and str(title).strip() else resolved[-1]
    if any(iter_active_source_id_matches("\n".join([entry_title, *meta_lines]))):
        raise ValueError("Entry title and metadata cannot contain Source ID markers.")
    order = 1 + max((marker_order(m) for m in iter_active_source_id_matches(existing)), default=0)
    heading_lines.extend([f"###### {entry_title}", source_id_comment(source_id, order)])
    newline = "\r\n" if "\r\n" in existing else "\n"
    section = "\n".join(heading_lines) + "\n\n" + body.replace("\r\n", "\n") + "\n"
    before, after = existing[:position], existing[position:]
    if before and not before.endswith(newline * 2):
        before += newline if before.endswith(newline) else newline * 2
    section = section.replace("\n", newline)
    updated = before + section + (newline + after if after else "")

    # Check the new entry's own end, even when another topic follows it.
    sentinel = f"###### {source_id}" + newline
    preview = before + section + sentinel + after
    _, units = parse_markdown_into_units(target_path, tree, content=preview)
    index = next((i for i, unit in enumerate(units)
                  if unit.title == source_id and unit.lines[0] == sentinel.strip()), None)
    if not index:
        raise ValueError("Entry is inside an unclosed code fence. Close it before appending.")
    unit = units[index - 1]
    if (unit.title != entry_title or tuple(unit.category_path) != tuple(resolved)
            or not any(m.group(1) == source_id for m in iter_active_source_id_matches(unit.content))):
        raise ValueError("Could not verify the entry's topic and Source ID.")
    if guard:
        origin, config = guard
        _screen_unit(origin, config, tree, unit)
    return updated, entry_title, reused_topic_headings


def _find_review_path_for_category(vault_dir, category_tuple):
    if any(part in ("", ".", "..") or os.path.basename(part) != part for part in category_tuple):
        return None
    # Windows may expand an 8.3 vault path or restore its on-disk casing.
    # Resolve only the vault so redirected topic directories still fail the check.
    vault_real = os.path.realpath(vault_dir)
    review_dir = os.path.join(vault_real, "Topic_Reviews", *category_tuple)
    if os.path.isdir(filesystem_path(review_dir)):
        for fname in sorted(os.listdir(filesystem_path(review_dir))):
            if fname.casefold().endswith(".md"):
                full_rev = os.path.realpath(os.path.join(review_dir, fname))
                if os.path.dirname(full_rev) == review_dir:
                    return normalize_rel_path(os.path.relpath(full_rev, vault_real))
    return None


def _get_entry_meta_and_text(vault_dir, tree, source_id, entry, need_full_content=False, parse_cache=None):
    """Retrieve pre-indexed metadata from entry, reading source file only if needed."""
    has_indexed = "summary" in entry and "search_text" in entry
    raw_content = None
    if not has_indexed or need_full_content:
        try:
            _fp, _rel, _units, _idx, unit = locate_source_unit(
                vault_dir, tree, source_id, entry, parse_cache=parse_cache
            )
            raw_content = replace_active_source_id_comments(unit.content, "").strip()
        except (OSError, ReviewError, ValueError) as exc:
            raise ValueError(f"Cannot read source {source_id}. Results would be incomplete.") from exc

    if raw_content is not None:
        meta = extract_entry_metadata(raw_content, full_text=True)
        if entry.get("state") == "superseded":
            meta["state"] = "superseded"
        meta["source_heading"] = unit.title
        meta["source_line"] = unit.start_line
        marker = next(iter_active_source_id_matches(unit.content), None)
        meta["source_order"] = marker_order(marker) if marker else 0
        live = classify_unit(unit, tree, previous_entry=entry)
        meta["matched_categories"] = [{"path": list(p)} for p in live["paths"]]
    else:
        meta = {k: entry.get(k) for k in ("kind", "commit", "agent", "session", "state", "supersedes")}
        meta.update(files=entry.get("files") or [], summary=entry.get("summary") or "",
                    search_text=entry.get("search_text") or "",
                    search_text_truncated=bool(entry.get("search_text_truncated")))
    return meta, raw_content


def _validate_max_chars(max_chars):
    if max_chars is not None and int(max_chars) <= 0:
        raise ValueError("--max-chars must be a positive integer.")
    return int(max_chars) if max_chars is not None else None


def _check_page(limit, offset, max_entry_chars=None):
    if limit < 1 or offset < 0 or (max_entry_chars is not None and max_entry_chars < 0):
        raise ValueError("Require positive --limit and non-negative offset and preview size.")


def _read_index(vault, metadata_path):
    metadata = load_metadata(metadata_path)
    visibility.current(vault, metadata)
    return metadata


def _indexed_entries(metadata_path, vault=None):
    if not os.path.isfile(filesystem_path(metadata_path)):
        raise ValueError("Missing metadata. Check --vault-dir and run update.")
    metadata = _read_index(vault, metadata_path) if vault else load_metadata(metadata_path)
    return metadata.get("entries", {})


_replacements = recap.replacements_for
_candidates = recap.candidates


def _entry_row(key, entry, cats, meta, text, width, compact, query=None, matched=""):
    day, path, _, line, sid = key
    title = entry.get("source_heading", "")
    lifecycle = {k: entry[k] for k in ("state", "supersedes", "superseded_by") if entry.get(k)}
    if compact:
        row = dict(source_id=sid, date=day, title=clip(" ".join(title.split()), 52), **lifecycle)
        if matched:
            row["match"] = matched
        if width:
            if matched == "topic":
                text = " ".join("/".join(cat) for cat in cats)
            elif matched == "file":
                text = " ".join(meta["files"])
            row["hint"] = (query.excerpt(text, width) if query else clip(" ".join(text.split()), width))
        return row
    content, truncated = _truncate_text(text, width, source_id=sid)
    return dict(source_id=sid, date=day, source_path=path, source_line=line,
                title=title, kind=meta["kind"], files=meta["files"], commit=meta["commit"],
                agent=meta["agent"], session=meta["session"], summary=meta["summary"],
                categories=[list(cat) for cat in cats], generated_paths=entry.get("generated_paths", []),
                content=content, truncated=truncated, **lifecycle)


def query_topic_context(
    vault_dir, metadata_path, rules_path, raw_topic_path, limit=5, offset=0,
    mode="review", max_chars=DEFAULT_CONTEXT_MAX_CHARS, max_entry_chars=None, compact=False,
):
    budget = _validate_max_chars(max_chars)
    _check_page(limit, offset, max_entry_chars)
    parts = split_category_path(raw_topic_path)
    tree = parse_rules_from_markdown(rules_path)
    resolved = tree.resolve_manual_path(parts) or tuple(parts)
    if max_entry_chars is None:
        sizes = {"index": 240, "entries": DEFAULT_ENTRIES_MODE_CHARS, "review": DEFAULT_REVIEW_ENTRY_CHARS}
        max_entry_chars = 64 if compact else sizes[mode]

    metadata = _read_index(vault_dir, metadata_path)
    candidates = sorted(_candidates(metadata.get("entries", {}), resolved), key=lambda r: r[0], reverse=True)
    total = len(candidates)
    review_path = _find_review_path_for_category(vault_dir, resolved) if mode == "review" else None
    if review_path and (not review_path.startswith("Topic_Reviews/") or (
            "documents" in metadata and review_path not in metadata.get("review_paths", []))):
        review_path = None

    def rows():
        cache = {}
        for key, entry, cats in candidates[offset:offset + limit]:
            meta, raw = _get_entry_meta_and_text(
                vault_dir, tree, key[-1], entry, need_full_content=mode != "index", parse_cache=cache
            )
            text = meta["summary"] if mode == "index" else (meta["search_text"] if compact else raw)
            yield _entry_row(key, entry, cats, meta, text, max_entry_chars, compact)

    payload = dict(status="ok", total_entries=total, mode=mode)
    if not compact:
        payload.update(topic_path=list(resolved), max_chars=budget,
                       review_path=review_path, review_markdown=None)
    elif review_path:
        payload["review_markdown"] = ""
    pack_page(payload, "entries", rows(), total, offset, budget, compact)
    if review_path:
        path = os.path.join(vault_dir, *review_path.split("/"))
        if metadata.get("visibility"):
            with open(filesystem_path(path), "rb") as file_obj:
                data = file_obj.read()
            if visibility.verified_document(metadata, review_path, data):
                add_review(payload, data.decode("utf-8"), budget, compact)
        else:
            with open(filesystem_path(path), "r", encoding="utf-8") as file_obj:
                add_review(payload, file_obj.read(budget + 1 if budget else -1), budget, compact)
    return payload


def search_workspace_entries(
    vault_dir, metadata_path, rules_path, query=None, file_filter=None, kind_filter=None,
    commit_filter=None, agent_filter=None, session_filter=None, topic_filter=None,
    deep=False, limit=10, offset=0, max_chars=DEFAULT_CONTEXT_MAX_CHARS,
    max_entry_chars=None, compact=False, sort=None, aliases=(), flexible=False,
    state=None, quantity=None, for_recap=False,
):
    budget = _validate_max_chars(max_chars)
    _check_page(limit, offset, max_entry_chars)
    if max_entry_chars is None:
        max_entry_chars = 64 if compact else DEFAULT_SEARCH_ENTRY_CHARS
    tree = parse_rules_from_markdown(rules_path)
    topic = ()
    if topic_filter:
        parts = split_category_path(topic_filter)
        topic = tree.resolve_manual_path(parts) or tuple(parts)
    order = sort or ("relevance" if compact else "latest")
    matcher = Query(query, aliases, flexible=compact or flexible, quantity=quantity)
    file_term = normalize_file_reference(file_filter).casefold()
    preview_query = matcher if matcher.terms or quantity is not None else Query(file_term)
    sha = (commit_filter or "").strip().casefold()
    filters = {"kind": kind_filter, "agent": agent_filter, "session": session_filter}
    exact = {k: v.strip().casefold() for k, v in filters.items() if v}
    matches, cache, related = [], {}, set()

    def score(entry, cats, meta):
        bonus = 0
        if file_term:
            files = [normalize_rel_path(f).casefold() for f in meta["files"]]
            if any(f == file_term or f.endswith("/" + file_term) for f in files):
                bonus = 24
            elif any(file_term in f for f in files):
                bonus = 12
            elif file_term not in normalize_rel_path(meta["search_text"]).casefold():
                return None
        result = matcher.match(entry.get("source_heading", ""), cats, meta)
        if result is None:
            return None
        rank, field = result
        if file_term and not field:
            field = "file" if bonus else "text"
        if sha and (meta["commit"] or "").casefold() == sha:
            bonus += 24
        return rank + bonus, field

    entries = _indexed_entries(metadata_path, vault_dir)
    selection = visibility.current(vault_dir, details=True) if for_recap else None
    if deep:
        # Read each indexed unit once before filtering, including changed topics and kinds.
        for sid, entry in entries.items():
            fresh, _ = _get_entry_meta_and_text(vault_dir, tree, sid, entry, True, cache)
            entry.update(fresh)
    for key, entry, cats in _candidates(entries, topic):
        sid = key[-1]
        if selection and not selection.recap(sid, entry):
            continue
        if state and entry.get("state") != state:
            continue
        inactive = entry.get("state") not in (None, "active")
        if order == "decision" and inactive and not state:
            continue
        meta, raw = _get_entry_meta_and_text(vault_dir, tree, sid, entry, parse_cache=cache)
        if any((meta[k] or "").casefold() != v for k, v in exact.items()):
            continue
        if sha and not (meta["commit"] or "").casefold().startswith(sha):
            continue
        hit = score(entry, cats, meta)
        if (hit is None or quantity is not None) and meta["search_text_truncated"]:
            if raw is None:
                meta, _ = _get_entry_meta_and_text(
                    vault_dir, tree, sid, entry, need_full_content=True, parse_cache=cache
                )
            hit = score(entry, cats, meta)
        if hit is not None:
            rank, field = hit
            if order == "decision":
                priority = (meta["kind"] == "decision", entry.get("state") == "active")
            elif order == "relevance":
                priority = (not inactive, rank)
            else:
                priority = ()
            matches.append((priority, key, entry, cats, meta, field))
            if not compact and not for_recap:
                related.update(cats)

    matches.sort(key=lambda item: (item[0], item[1]), reverse=True)
    rows = (
        _entry_row(key, entry, cats, meta, meta["search_text"] or meta["summary"],
                   max_entry_chars, compact, preview_query, field)
        for _, key, entry, cats, meta, field in matches[offset:offset + limit]
    )
    payload = dict(status="ok", total_matches=len(matches))
    if not compact:
        payload.update(query=query or "", file=file_filter or "", kind=kind_filter or "",
                       commit=commit_filter or "", agent=agent_filter or "", session=session_filter or "",
                       topic=topic_filter or "", deep=bool(deep), max_chars=budget, related_reviews=[])
    pack_page(payload, "results", rows, len(matches), offset, budget, compact)
    if related:
        paths = {_find_review_path_for_category(vault_dir, cat) for cat in related}
        payload["related_reviews"] = sorted(paths - {None})
        if budget is not None and len(serialize(payload, False)) > budget:
            payload["related_reviews"] = []
            payload["budget_truncated"] = True
    return payload


def recap_workspace(vault_dir, metadata_path, args):
    period = recap.Period.parse(args.period)
    topic = split_category_path(args.topic) if args.topic is not None else ()
    _check_page(args.limit, args.offset)
    budget = _validate_max_chars(args.max_chars)
    with recording_queue._database(vault_dir) as db:
        if db is not None:
            db.execute("BEGIN")
        access = visibility.snapshot(db)
        metadata = load_metadata(metadata_path)
        access.check(metadata)
        if not metadata:
            daily = os.path.join(vault_dir, "Daily_Logs")
            if not os.path.isdir(daily) or not count_daily_markdown_files(daily):
                raise ValueError("No journal entries yet. Open 'a2t dashboard' to connect agents or write a first entry.")
        entries = recap.validate_index(metadata)
        pending = recap.pending_count(recording_queue.pending_scopes(db), period, topic, access, entries)
        rows = _candidates(entries, topic)
        return recap.summarize(period, rows, access, pending, limit=args.limit, offset=args.offset,
                               budget=budget, compact=args.compact)


def _recall_options(parser):
    parser.add_argument("--compact", action="store_true",
                        help="Emit small JSON pages for agents (default: 1200 characters).")


def _emit_recall(args, payload, lines=()):
    if args.compact or args.json:
        print(serialize(payload, args.compact))
    else:
        text = "\n".join(lines)
        print(clip(text, args.max_chars) if args.max_chars else text)


def _compact_rules(args, categories):
    _check_page(args.limit, args.offset)
    terms = (args.query or "").casefold().split()
    paths = ["/".join(c["path"]) for c in categories if not c["has_children"]]
    hits = [p for p in paths if all(t in p.casefold() for t in terms)]
    rows = ({"path": p} for p in hits[args.offset:args.offset + args.limit])
    return pack_page(dict(status="ok", total_topics=len(hits)), "categories", rows, len(hits),
                     args.offset, _validate_max_chars(args.max_chars), True)


def _version(args):
    import a2t_upgrade

    info = a2t_upgrade.version_info(PAGENT_VERSION, check=args.check, repo=args.repo)
    lines = [f"agent2topic {PAGENT_VERSION} ({info['manager']})"]
    if args.check:
        if info.get("update_available"):
            lines.append(f"Update available: v{info['latest_version']} ({info['release_url']})")
            if info["upgrade_commands"]:
                lines.append("Preview with 'a2t upgrade --dry-run'.")
        elif info["checked_remote"]:
            lines.append(f"Up to date (latest: v{info['latest_version']}).")
        else:
            lines.append(f"Remote check unavailable: {info.get('check_error')}")
    _emit(dict(status="ok", **info), args.json, lines)
    return 0


class _ArgumentParser(argparse.ArgumentParser):
    def error(self, message):
        # argparse normally interpolates the rejected argument into stderr.
        if (self.prog.endswith((" append", " policy", " rule-add", " classify", "-hook"))
                or message.startswith("unrecognized arguments:")):
            message = "Invalid arguments. See --help."
        super().error(message)


def build_parser():
    parser = _ArgumentParser(
        prog="agent2topic",
        description="Agent2Topic (a2t) — Deterministic Markdown work-history compiler & viewer for AI agents and humans.",
    )
    parser.add_argument(
        "--version",
        "-V",
        action="version",
        version=f"agent2topic {PAGENT_VERSION}",
    )
    parser.add_argument("--vault-dir", default=None, help="Override Workspace directory path.")
    sub = parser.add_subparsers(dest="subcommand", required=True)

    p_version = sub.add_parser("version", help="Show installed version and optionally check for newer releases.")
    p_version.add_argument(
        "--check",
        action="store_true",
        help="Check PyPI or GitHub Releases now (read-only).",
    )
    p_version.add_argument("--repo", default=None, help="Override GitHub owner/repo for --check.")
    p_version.add_argument("--json", action="store_true")

    p_upgrade = sub.add_parser("upgrade", help="Upgrade Agent2Topic with its original installer.")
    p_upgrade.add_argument("--dry-run", action="store_true", help="Show commands without installing.")
    p_upgrade.add_argument("--version", help="Select an exact stable version, e.g. 2.0.0.")
    p_upgrade.add_argument("--yes", "-y", action="store_true", help="Approve installation without prompting.")
    p_upgrade.add_argument("--json", action="store_true")

    p_init = sub.add_parser("init", help="Initialize Workspace folders and Classification_Rules.md.")
    p_init.add_argument("--here", action="store_true", help="Initialize ./Workspace in the current working directory.")
    p_init.add_argument("--mode", choices=policy.MODES,
                        help="Enable protected collection. Use a separate empty workspace for personal.")
    p_init.add_argument("--json", action="store_true")

    p_update = sub.add_parser("update", help="Compile Daily_Logs into Subject/ and Topic_Reviews/ via Python classifier.")
    p_update.add_argument("--dry-run", action="store_true", help="Inspect classification result without writing files.")
    p_update.add_argument("--incremental", action="store_true", help="Reuse classifications when rules and source are unchanged.")
    p_update.add_argument("--rebuild-ids", action="store_true", help="Rebuild Source ID markers after replacing logs.")
    p_update.add_argument("--json", action="store_true")

    p_rules = sub.add_parser("rules", help="List configured 5-level category paths and keywords.")
    p_rules.add_argument("--json", action="store_true")
    _recall_options(p_rules)
    p_rules.add_argument("--query", "-q", help="Filter compact leaf paths by words.")
    p_rules.add_argument("--offset", type=int, default=0)
    p_rules.add_argument("--limit", type=int, default=5)
    p_rules.add_argument("--max-chars", type=int)

    p_rule_add = sub.add_parser("rule-add", help="Add or update a category path in Classification_Rules.md.")
    p_rule_add.add_argument("--path", required=True, help="Category path (e.g. 'Projects/Alpha/Testing').")
    p_rule_add.add_argument("--keywords", default="", help="Comma-separated supplemental keywords.")
    p_rule_add.add_argument("--no-update", action="store_true", help="Do not run local classifier after updating rules.")
    p_rule_add.add_argument("--json", action="store_true")

    topic_controls.parser(sub)
    p_policy = sub.add_parser("policy", help="Control local recording for this vault.")
    p_policy.add_argument("action", choices=(
        "status", "check", "allow", "pause", "resume", "skip-turn", "block-session", "unblock-session",
        "block-project", "unblock-project", "block-topic", "unblock-topic",
    ))
    p_policy.add_argument("--project", help="Working directory for a project rule.")
    p_policy.add_argument("--path", help="Topic prefix for an allow rule, block or check.")
    p_policy.add_argument("--binding", help="Opaque current turn key provided by an agent hook.")
    p_policy.add_argument("--json", action="store_true")

    p_append = sub.add_parser("append", help="Append a structured work event Entry to Daily_Logs and compile.")
    p_append.add_argument("--path", required=True, help="Category path (e.g. 'Projects/Alpha/Testing').")
    p_append.add_argument("--title", default=None, help="Entry title (written as H6 '###### <title>').")
    p_append.add_argument("--content", default=None, help="Markdown body content.")
    p_append.add_argument("--stdin", action="store_true", help="Read Markdown body content from stdin.")
    p_append.add_argument("--files", action="append", default=[], help="Related code/file paths (comma-separated or repeated).")
    p_append.add_argument("--kind", default=None, help="Entry type (e.g. decision, bugfix, experiment, refactor, note).")
    p_append.add_argument("--state", choices=ENTRY_STATES, help="Explicit lifecycle state (default: unspecified).")
    p_append.add_argument("--supersedes", metavar="ID", help="Replace a prior entry with this active entry.")
    p_append.add_argument("--commit", default=None, help="Git commit SHA associated with this entry.")
    p_append.add_argument("--git", action="store_true", help="Automatically record current Git HEAD short SHA.")
    p_append.add_argument("--agent", default=None, help="Agent identifier (or set PAGENT_AGENT_ID).")
    p_append.add_argument("--session", default=None, help="Session identifier (or set PAGENT_SESSION_ID).")
    p_append.add_argument("--task-id", help="Opaque idempotency key for a single work event.")
    p_append.add_argument("--binding", help="Opaque current turn key provided by an agent hook.")
    p_append.add_argument("--date", default=None, help="Log date (YYYY-MM-DD). Defaults to today.")
    p_append.add_argument("--log-file", default=None, help="Specific filename under Daily_Logs/.")
    p_append.add_argument("--create-rule", action="store_true", help="Automatically add the path to Classification_Rules.md if missing.")
    p_append.add_argument("--no-merge", action="store_true", help="Always write full H1-H5 topic headings before the entry.")
    p_append.add_argument("--no-escape-headings", action="store_true", help="Do not convert headings inside body content.")
    p_append.add_argument("--no-update", action="store_true", help="Write log entry without running the classifier.")
    p_append.add_argument("--compact", dest="brief_receipt", action="store_true",
                          help="Return a small JSON receipt without echoing entry metadata.")
    p_append.add_argument("--json", action="store_true")

    p_recover = sub.add_parser("recover", help="Retry incomplete keyed recordings in this workspace.")
    p_recover.add_argument("--task-id", help="Only consider this task.")
    p_recover.add_argument("--limit", type=int, default=1, help="Maximum jobs to process (default 1).")
    p_recover.add_argument("--dry-run", action="store_true", help="Show keys and stages without writing.")
    p_recover.add_argument("--json", action="store_true")

    connect = sub.add_parser("connect", help="Print local agent setup for one shared journal. No settings are modified.")
    connect.add_argument("--json", action="store_true")
    for agent, product in (("codex", "Codex"), ("claude", "Claude Code"), ("gemini", "Gemini CLI")):
        sub.add_parser(agent + "-hook", help=f"Handle a {product} event from stdin and emit JSON.")
    hook = sub.add_parser("agent-hook", help="Handle a normalized UserPromptSubmit, Stop or Interrupt event on stdin.")
    hook.add_argument("--agent", required=True, help="Stable lowercase adapter ID, e.g. cursor or my-editor.")

    p_context = sub.add_parser("context", help="Retrieve bounded compiled review and recent entries for a topic.")
    p_context.add_argument("--topic", "-t", required=True, help="Topic path prefix (e.g. 'Projects/Alpha').")
    p_context.add_argument(
        "--mode",
        choices=["review", "index", "entries"],
        default=None,
        help="Context detail mode: 'index' (metadata only), 'review' (bounded review + summaries), 'entries' (bounded entries only).",
    )
    p_context.add_argument("--limit", type=int, default=5, help="Max individual entries to return.")
    p_context.add_argument("--offset", type=int, default=0, help="Entry pagination offset (default: 0).")
    p_context.add_argument("--max-chars", type=int, default=None, help="Total JSON characters (12000, compact 1200).")
    p_context.add_argument("--max-entry-chars", type=int, default=None, help="Max characters per individual entry.")
    p_context.add_argument("--json", action="store_true")
    _recall_options(p_context)

    p_search = sub.add_parser("search", help="Search pre-indexed entries by keyword query, modified file path, kind, commit, agent, session, or topic.")
    p_search.add_argument("--query", "-q", default=None, help="Keyword query across headings, categories, and body.")
    p_search.add_argument("--file", "-f", default=None, help="Filter by referenced/modified file path (e.g. 'review_renderer.py').")
    p_search.add_argument("--kind", "-k", default=None, help="Filter by entry kind (e.g. 'decision', 'bugfix').")
    p_search.add_argument("--commit", "-c", default=None, help="Filter by Git commit SHA prefix.")
    p_search.add_argument("--agent", default=None, help="Filter by Agent identifier.")
    p_search.add_argument("--session", default=None, help="Filter by Session identifier.")
    p_search.add_argument("--topic", "-t", default=None, help="Optional topic prefix filter.")
    p_search.add_argument("--deep", action="store_true", help="Force full-text scan of source Markdown files on disk.")
    p_search.add_argument("--for-recap", action="store_true", help="Only eligible, current recap evidence.")
    p_search.add_argument("--limit", type=int, default=None, help="Max entries (10, compact 5).")
    p_search.add_argument("--offset", type=int, default=0, help="Result pagination offset (default: 0).")
    p_search.add_argument("--max-chars", type=int, default=None, help="Total JSON characters (12000, compact 1200).")
    p_search.add_argument("--max-entry-chars", type=int, default=None, help="Preview characters per entry (600, compact 64).")
    p_search.add_argument("--json", action="store_true")
    _recall_options(p_search)
    p_search.add_argument("--sort", choices=("latest", "relevance", "decision"),
                          help="Time, weighted fields, or current decisions first (default latest, compact relevance).")
    p_search.add_argument("--state", choices=ENTRY_STATES, help="Only entries with this effective state.")
    p_search.add_argument("--quantity", help="Match a numeric value and case-sensitive unit, e.g. '200 ms'.")
    p_search.add_argument("--flex-space", action="store_true",
                          help="Ignore whitespace within a term match (automatic with --compact).")
    p_search.add_argument("--alias", action="append", metavar="TERM=OTHER",
                          help="Supply query alternatives for this request only. Repeatable.")

    p_recap = sub.add_parser("recap", help="Review calendar activity or manage monthly, quarterly and annual drafts.")
    p_recap.add_argument("--period", help="YYYY-MM, YYYY-Q1 through YYYY-Q4, or YYYY.")
    p_recap.add_argument("--topic", "-t", help="Match a topic or its descendants in any classification.")
    p_recap.add_argument("--limit", type=int, help="Candidates per page (10, compact 5).")
    p_recap.add_argument("--offset", type=int, default=0, help="Resume at next_offset.")
    p_recap.add_argument("--max-chars", type=int, help="Total JSON characters (12000, compact 1200).")
    p_recap.add_argument("--json", action="store_true")
    _recall_options(p_recap)
    actions = p_recap.add_subparsers(dest="recap_action")
    career_cases.parser(actions)
    recap_schedule.parser(actions)

    p_status = sub.add_parser("status", help="Show classification statistics and items needing review.")
    p_status.add_argument("--json", action="store_true")
    p_status.add_argument("--compact", action="store_true", help="Return indexed counts only, without reading logs.")
    p_status.add_argument("--max-chars", type=int, help="Bound compact status JSON.")

    storage = sub.add_parser("storage", help="Inspect disk use or preview automatic backup retention.")
    storage.add_argument("storage_action", choices=("show", "clean", "disable"), default="show", nargs="?",
                         help="Show managed sizes, preview cleanup, or turn off daily maintenance.")
    storage.add_argument("--sources", action="store_true",
                         help="Also estimate sizes for 22 agents from file metadata, including shared databases.")
    storage.add_argument("--days", type=int, help="Keep all automatic snapshots for these calendar days (1-3650).")
    storage.add_argument("--automatic", action="store_true", help="Enable daily maintenance after confirmation.")
    storage.add_argument("--confirm", help="Apply the exact storage clean preview with the same options.")
    storage.add_argument("--json", action="store_true")

    p_classify = sub.add_parser("classify", help="Assign or clear manual Category: for a Source ID.")
    p_classify.add_argument("--source-id", required=True, help="Target Source ID.")
    p_classify.add_argument("--path", action="append", default=[], help="Category path to assign (may be repeated).")
    p_classify.add_argument("--clear-manual", action="store_true", help="Remove manual Category: override.")
    p_classify.add_argument("--json", action="store_true")

    p_source = sub.add_parser("source", help="Inspect a specific Source ID entry.")
    p_source.add_argument("--id", required=True, help="Target Source ID.")
    p_source.add_argument("--max-chars", type=int, default=None, help="Limit the entire JSON response or plain text.")
    p_source.add_argument("--json", action="store_true")
    _recall_options(p_source)
    window = p_source.add_mutually_exclusive_group()
    window.add_argument("--offset", type=int, help="Start character of a bounded source window.")
    window.add_argument("--around", help="Show a window around the first literal match.")

    history = sub.add_parser("import", help="Preview or confirm historical activity from 22 local agents.")
    history.add_argument("--mode", choices=policy.MODES, help="Work (default) or opt-in personal for a separate journal.")
    history.add_argument("--year", type=int, help="Local calendar year. Defaults to all available years.")
    history.add_argument("--include-archived", action="store_true", help="Include archived Codex sessions.")
    folder = history.add_mutually_exclusive_group()
    folder.add_argument("--home", help="Isolated profile copy containing .codex, .claude, etc.")
    folder.add_argument("--codex-home", help="Only read this Codex directory containing sessions/.")
    save = history.add_mutually_exclusive_group()
    save.add_argument("--confirm", help="Confirm the exact plan from preview with the same options.")
    save.add_argument("--sync", action="store_true",
                      help="Add new activities only in a journal with explicitly allowed projects and topics.")
    history.add_argument("--json", action="store_true")

    instant = sub.add_parser("rewind", help="Open Agent Rewind for the shared A2T journal.",
                             description="Open the yearly journal recap. Use --sessions to preview local session starts separately. "
                             "With any explicit home path, only the supplied folders are scanned.")
    instant.add_argument("--sessions", action="store_true", help="Preview local session starts without importing chats.")
    instant.add_argument("--no-update-check", action="store_true", help="Skip the dashboard version check.")
    instant.add_argument("--mode", choices=policy.MODES, help="Choose a collection scope before scanning.")
    instant.add_argument("--codex-home", help="Codex home or a copy containing sessions/ (default: CODEX_HOME or ~/.codex).")
    instant.add_argument("--claude-home", help="Claude Code config or copy containing projects/ (default: CLAUDE_CONFIG_DIR or ~/.claude).")
    instant.add_argument("--gemini-home", help="Gemini CLI config or copy containing tmp/ (default: ~/.gemini).")
    instant.add_argument("--include-archived", action="store_true", help="Also scan Codex archived_sessions/.")
    instant.add_argument("--year", help="Year to show initially (default: current year).")
    instant.add_argument("--port", type=int, default=0, help="Loopback port (default: automatically selected).")
    instant.add_argument("--no-browser", action="store_true", help="Print the private link instead of opening it.")

    p_view = sub.add_parser("view", aliases=["dashboard"], help="Open the local dashboard and document reader.")
    sub.add_parser("tray", help="Start the optional Windows dashboard tray for this workspace.")
    shortcut = sub.add_parser("shortcut", help="Create a Windows dashboard shortcut for this workspace.")
    shortcut.add_argument("--output", help="New .lnk path (default: Desktop).")
    shortcut.add_argument("--tray", action="store_true", help="Launch the tray instead of the dashboard.")
    p_view.add_argument("--port", type=int, help="Local port (dashboard: automatic, view: 8000).")
    p_view.add_argument("--no-browser", action="store_true", help="Do not open browser automatically.")
    p_view.add_argument("--no-update-check", action="store_true", help="Keep this viewer session offline.")
    p_view.add_argument("--refresh", action="store_true", help="Run classifier update before opening viewer.")
    p_view.add_argument("--no-refresh", action="store_true", help=argparse.SUPPRESS)

    return parser


def _emit(payload, as_json, human_lines=()):
    if as_json:
        print(json.dumps(payload, indent=2, ensure_ascii=False))
    else:
        for line in human_lines:
            print(line)


def _check_replacement(vault_dir, rules_path, metadata_path, request):
    previous = request["supersedes"]
    if previous is None:
        return
    indexed = _indexed_entries(metadata_path, vault_dir)
    old = indexed.get(previous)
    if not old or not re.fullmatch(r"[a-f0-9]{8,64}", previous):
        raise ValueError("Unknown --supersedes ID. Check the source and run update.")
    if old.get("state") == "superseded" or previous in _replacements(indexed):
        raise ValueError("Entry was already superseded. Check its replacement first.")
    *_, old_unit = locate_source_unit(
        vault_dir, parse_rules_from_markdown(rules_path), previous, old
    )
    if source_unit_fingerprint(old_unit) != old.get("source_fingerprint"):
        raise ValueError("Target changed. Run update and verify it before superseding.")


def _existing_receipt(vault_dir, rules_path, request, source_id):
    """Catch an interruption between replacing the log and committing its receipt."""
    target = _log_target(vault_dir, request["log_file"], request["date_str"])
    if not os.path.isfile(filesystem_path(target)):
        return None
    with open(filesystem_path(target), encoding="utf-8") as file_obj:
        found = any(m.group(1).lower() == source_id for m in iter_active_source_id_matches(file_obj.read()))
    if not found:
        return None
    rel = normalize_rel_path(os.path.relpath(target, os.path.realpath(vault_dir)))
    *_, unit = locate_source_unit(
        vault_dir, parse_rules_from_markdown(rules_path), source_id, {"source_path": rel}
    )
    return dict(log_path=rel, source_id=source_id, title=unit.title,
                category_path=list(unit.category_path), files=parse_file_list(request["files"]),
                **{k: request[k] for k in ("state", "supersedes", "kind", "commit", "agent", "session")})


def _stage(vault_dir, rules_path, task_id, request, origin):
    """Authorize and reserve in one transaction. Never stage rejected content."""
    with recording_queue.transaction(vault_dir) as db:
        current, _ = policy.current(db, request["raw_category_path"])
        if current != origin:
            raise policy.Denied()
        config = policy.read(db)
        _screen_topics(current, config, rules_path, request, task_id)
        _log_target(vault_dir, request["log_file"], request["date_str"])
        ensure_workspace_initialized(vault_dir)
        if not task_id:
            return None, False, None
        source_id, new, stage = recording_queue.reserve(
            vault_dir, task_id, request, date.today().isoformat(), db=db, origin=current
        )
        if not new and config:
            saved = policy.recorded(db, source_id)
            saved.check(config)
            if (stage in ("held", "blocked") or saved.session != current.session
                    or saved.projects != current.projects or saved.turn != current.turn):
                raise policy.Denied()
        if current and current.session:
            db.execute("UPDATE codex_turns SET receipt=? WHERE task=? AND state IN ('active','reminded')",
                       (task_id, current.turn))
        return source_id, new, stage


def _save(db, vault_dir, rules_path, metadata_path, task_id, request):
    """Re-evaluate the original scope, including changes in classification rules."""
    if visibility.get(db, "job") or visibility.get(db, "pause_all"):
        raise policy.Denied()
    config = policy.read(db)
    result = source_id = stage = origin = None
    if task_id:
        if not db.execute("SELECT 1 FROM recordings WHERE task=?", (task_id,)).fetchone():
            raise policy.Denied()
        stage, source_id, data = recording_queue.load_job(vault_dir, task_id, db=db)
        if config:
            origin = policy.recorded(db, source_id)
            origin.check(config)
        if stage in ("saved", "done"):
            result = data
            tree = parse_rules_from_markdown(rules_path)
            if config and tree.errors:
                raise policy.Denied()
            *_, unit = locate_source_unit(vault_dir, tree, source_id, {"source_path": result["log_path"]})
            if origin:
                _screen_unit(origin, config, tree, unit)
            if stage == "done":
                prior = (_indexed_entries(metadata_path).get(source_id, {})
                         if os.path.isfile(filesystem_path(metadata_path)) else {})
                if (prior.get("source_path") == result["log_path"]
                        and prior.get("source_fingerprint") == source_unit_fingerprint(unit)):
                    return dict(data, duplicate=True)
        elif stage == "pending":
            request = data
        else:
            raise policy.Denied()
    else:
        origin, _ = policy.current(db, request["raw_category_path"])
        if origin and origin.session:
            raise policy.Denied()

    if result is None:
        _screen_topics(origin, config, rules_path, request, task_id)
        if task_id:
            result = _existing_receipt(vault_dir, rules_path, request, source_id)
    if result is None:
        if request["supersedes"] and not task_id:
            recording_queue.check_replacement(vault_dir, request["supersedes"], db=db)
        _check_replacement(vault_dir, rules_path, metadata_path, request)
        result = append_log_entry(vault_dir, rules_path, **request, source_id=source_id,
                                  guard=(origin, config) if origin else None)
    if task_id:
        if origin:
            db.execute("UPDATE collection_origins SET data=? WHERE source_id=?", (origin.encode(), source_id))
        recording_queue.mark_saved(vault_dir, task_id, result, db=db)
        result.pop("session_ref", None)
    elif origin:
        policy.remember(db, result["source_id"], origin)
    return result


def _record(vault_dir, rules_path, metadata_path, task_id, request=None, *, no_update=False, new=False):
    """Called under the vault lock. A saved receipt never goes back to append."""
    try:
        with recording_queue.transaction(vault_dir) as db:
            try:
                result = _save(db, vault_dir, rules_path, metadata_path, task_id, request)
            except policy.Denied:
                if task_id and policy.read(db):
                    recording_queue.cancel(db, task_id)
                result = None
    except (ValueError, ReviewError):
        if new:
            recording_queue.reject_invalid(vault_dir, task_id)
        raise
    if result is None:
        raise policy.Denied()
    if no_update or result.get("duplicate"):
        return result, None
    return _index_saved(vault_dir, metadata_path, task_id, result)


def _index_saved(vault_dir, metadata_path, task_id, result):
    """Rebuild and verify a saved journal entry while still holding the vault lock."""
    if task_id and recording_queue.task_status(vault_dir, task_id) != "saved":
        raise policy.Denied()
    rebuild = run_production_classifier(vault_dir, lock_held_by_parent=True, extra_args=("--incremental",))
    if task_id and recording_queue.task_status(vault_dir, task_id) == "blocked":
        raise policy.Denied()
    if not rebuild["ok"]:
        return result, rebuild.get("output") or "Classification failed."
    entry = (_indexed_entries(metadata_path).get(result["source_id"])
             if os.path.isfile(filesystem_path(metadata_path)) else None)
    if not entry or entry.get("source_path") != result["log_path"]:
        return result, ("New Source ID missing from index. "
                        "Check the saved Markdown and run update without repeating append.")
    if task_id:
        recording_queue.mark_done(vault_dir, task_id)
    return result, None


def _recover(vault_dir, rules_path, metadata_path, task_id, limit=1, dry_run=False):
    if not 1 <= limit <= 100:
        raise ValueError("Use --limit between 1 and 100.")
    guarded = policy.status(vault_dir)["protected"]
    count, jobs = recording_queue.pending(vault_dir, limit, task_id)
    results = []
    if dry_run:
        return dict(status="ok", pending=count, jobs=jobs)
    for job in jobs:
        try:
            with VaultProcessLock(vault_dir, "agent-recover", command="a2t recover"):
                _, error = _record(vault_dir, rules_path, metadata_path, job["task_id"])
        except policy.Denied:
            continue
        except ProcessLockUnavailable:
            raise
        except (ValueError, ReviewError, RuntimeError, OSError) as exc:
            error = str(exc)
        if guarded and error:
            error = "Recording unavailable. Check the policy and existing source."
        results.append(dict(job, status="error" if error else "ok", **({"message": error} if error else {})))
    remaining, _ = recording_queue.pending(vault_dir, task_id=task_id)
    status = "error" if any(job["status"] == "error" for job in results) else "ok"
    return dict(status=status, pending=remaining, jobs=results)


def main(argv=None):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except AttributeError:
        pass

    parser = build_parser()
    args = parser.parse_args(argv)
    token = policy.binding.set(getattr(args, "binding", None))
    try:
        return _run(parser, args)
    finally:
        policy.binding.reset(token)


def _run(parser, args):
    if args.subcommand == "recap":
        if not args.recap_action and args.period is None:
            parser.error("recap requires --period or an action")
        if args.recap_action and (args.period or args.compact or args.topic or args.limit is not None
                                  or args.offset or args.max_chars is not None):
            parser.error("Put draft options after the recap action.")
    if getattr(args, "brief_receipt", False):
        args.json = True
    reserved_id = None
    origin = None
    if hasattr(args, "compact"):
        if args.max_chars is None:
            if args.compact:
                args.max_chars = 1200
            elif args.subcommand in ("context", "search", "recap") or (
                args.subcommand == "source" and (args.offset is not None or args.around is not None)
            ):
                args.max_chars = DEFAULT_CONTEXT_MAX_CHARS
        if args.subcommand == "context" and args.mode is None:
            args.mode = "index" if args.compact else "review"
        if args.subcommand in ("search", "recap") and args.limit is None:
            args.limit = 5 if args.compact else 10
    try:
        if args.subcommand == "rewind" and (args.sessions or args.mode or args.include_archived
                                             or args.codex_home or args.claude_home or args.gemini_home):
            import rewind_preview
            return rewind_preview.main(args)
        if args.subcommand == "version":
            return _version(args)
        if args.subcommand == "upgrade":
            import a2t_upgrade

            result = a2t_upgrade.upgrade(PAGENT_VERSION, args)
            lines = [f"{result['status']}: {result['manager']} {PAGENT_VERSION} -> {result['target']}"]
            if not result["workspace_checked"]:
                lines.append("No workspace detected. Use --vault-dir to check an external workspace.")
            if result.get("result_file"):
                lines.append(f"Windows will finish after exit. Check {result['result_file']} and a2t --version.")
            if args.dry_run:
                lines.extend(subprocess.list2cmdline(step) for step in result.get("commands", []))
            _emit(result, args.json, lines)
            return 0

        explicit_vault = args.vault_dir
        if args.subcommand == "init" and args.here and explicit_vault is None:
            explicit_vault = os.path.join(os.getcwd(), WORKSPACE_DIRECTORY_NAME)
        vault_dir = resolve_active_workspace_dir(
            SCRIPT_DIR, explicit_vault_dir=explicit_vault, for_init=args.subcommand in {"init", "dashboard", "rewind", "connect", "import"}
        )
        rules_path = os.path.join(vault_dir, "Classification_Rules.md")
        state_dir = resolve_workspace_state_dir(SCRIPT_DIR, vault_dir)
        metadata_path = os.path.join(state_dir, "organizer_metadata.json")

        if args.subcommand == "storage":
            import workspace_storage
            result, lines = workspace_storage.run(vault_dir, args)
            _emit(result, args.json, lines)
            return 0

        if args.subcommand == "import":
            import import_history
            result, lines = import_history.run(vault_dir, args)
            _emit(result, args.json, lines)
            return 0 if result["status"] == "ok" else 1

        if args.subcommand == "connect":
            import agent_connections
            import import_history
            hooks = agent_connections.build(vault_dir)
            prefix = agent_connections.cli_prefix(vault_dir)
            adapter = prefix + " agent-hook --agent <id>"
            lines = ["Shared journal: " + vault_dir,
                     "Local history sources: " + ", ".join(import_history.AGENTS),
                     "Preview all local histories: " + prefix + " import",
                     "Sync explicitly allowed projects: " + prefix + " import --sync",
                     "Merge each hooks section into its settings. Keep existing hooks and avoid duplicates.",
                     "Other hosts can forward normalized JSON events on stdin to " + adapter]
            for item in hooks.values():
                lines.extend(["", item["file"], json.dumps(item["config"], ensure_ascii=False, indent=2)])
            _emit(dict(status="ok", workspace=vault_dir, adapter=adapter, agents=hooks,
                       history_sources=import_history.AGENTS, preview=prefix + " import",
                       sync=prefix + " import --sync"), args.json, lines)
            return 0

        if args.subcommand == "privacy":
            result = topic_controls.execute(vault_dir, args)
            _emit(result, args.json, [json.dumps(result, ensure_ascii=False, indent=2)])
            return 0

        if args.subcommand == "init":
            if args.mode:
                policy.initialize_mode(vault_dir, args.mode)
            policy_info = policy.status(vault_dir)
            info = ensure_workspace_initialized(vault_dir, mode=policy_info["mode"])
            payload = {"status": "ok", **info, "mode": policy_info["mode"], "protected": policy_info["protected"]}
            _emit(
                payload,
                args.json,
                [
                    f"Workspace ready: {info['workspace_dir']}",
                    f"Collection mode: {policy_info['mode']}" if policy_info["protected"] else "Manual journal",
                    f"Created: {', '.join(info['created']) if info['created'] else '(already initialized)'}",
                    "Open 'a2t dashboard' to get started. Use 'a2t connect' to link agents to this journal.",
                ],
            )
            return 0

        if args.subcommand == "update":
            visibility.current(vault_dir)
            extra = []
            if args.dry_run:
                if args.rebuild_ids:
                    raise ValueError("Cannot combine --dry-run and --rebuild-ids.")
                if not os.path.isfile(filesystem_path(rules_path)):
                    raise ValueError("Missing workspace rules. Check --vault-dir or run init --here.")
                extra.extend(("--dry-run", "--stats-json"))
            else:
                ensure_workspace_initialized(vault_dir)
            daily = os.path.join(vault_dir, "Daily_Logs")
            if not os.path.isfile(metadata_path) and (not os.path.isdir(daily) or not count_daily_markdown_files(daily)):
                raise ValueError("No journal entries to index yet. Open 'a2t dashboard' to add your first entry.")
            if args.rebuild_ids:
                extra.append("--rebuild-source-ids")
            if args.incremental:
                extra.append("--incremental")
            res = run_production_classifier(vault_dir, extra_args=extra)
            if args.dry_run:
                stats = {}
                if res["ok"]:
                    output, _, summary = res["output"].rstrip().rpartition("\n")
                    stats = json.loads(summary)
                    res["output"] = output
            else:
                stats = _read_index(vault_dir, metadata_path).get("stats", {}) if res["ok"] else {}
            payload = {
                "status": "ok" if res["ok"] else "error",
                "returncode": res["returncode"],
                "dry_run": bool(args.dry_run),
                "rebuild_ids": bool(args.rebuild_ids),
                "stats": stats,
                "output": res["output"],
            }
            _emit(payload, args.json, [res["output"]] if res["output"] else ["Update completed."])
            return 0 if res["ok"] else (res["returncode"] or 1)

        if args.subcommand == "rules":
            tree = parse_rules_from_markdown(rules_path)
            access = visibility.current(vault_dir)
            categories = [
                {
                    "path": list(path),
                    "depth": len(path),
                    "keywords": list(node.keywords),
                    "has_children": tree.has_children(path),
                }
                for path, node in sorted(
                    tree.nodes.items(),
                    key=lambda item: tuple(p.casefold() for p in item[0]),
                )
                if not access.hidden(None, [path], None)
            ]
            if args.compact:
                if tree.errors:
                    raise ValueError("Invalid classification rules. Inspect rules without --compact.")
                _emit_recall(args, _compact_rules(args, categories))
                return 0
            if args.query or args.offset or args.max_chars is not None or args.limit != 5:
                raise ValueError("Use rules --compact for filtering and pagination.")
            payload = {
                "status": "ok" if not tree.errors else "error",
                "count": len(categories),
                "errors": tree.errors,
                "categories": categories,
            }
            lines = [
                f"{' > '.join(c['path'])} (L{c['depth']})"
                + (f" [keywords: {', '.join(c['keywords'])}]" if c["keywords"] else "")
                for c in categories
            ]
            _emit(payload, args.json, lines)
            return 0 if not tree.errors else 2

        if args.subcommand == "rule-add":
            origin, _ = policy.preflight(vault_dir, args.path)
            if origin and (origin.session or policy.sensitive(args.keywords)):
                raise policy.Denied()
            with VaultProcessLock(vault_dir, "agent-rule-add", command="a2t rule-add"):
                with recording_queue.transaction(vault_dir) as db:
                    if policy.current(db, args.path)[0] != origin:
                        raise policy.Denied()
                    ensure_workspace_initialized(vault_dir)
                    res = add_rule_to_markdown(rules_path, args.path, args.keywords)
                daily_dir = os.path.join(vault_dir, "Daily_Logs")
                rebuilt = False
                if not args.no_update and count_daily_markdown_files(daily_dir):
                    rebuild = run_production_classifier(vault_dir, lock_held_by_parent=True)
                    if not rebuild["ok"]:
                        raise RuntimeError("Rule saved but classification failed. Check update before retrying.")
                    rebuilt = True
            payload = {"status": "ok", **res, "rebuilt": rebuilt}
            _emit(payload, args.json, [f"Rule ready: {' > '.join(res['path'])}"])
            return 0

        if args.subcommand == "policy":
            if args.action == "check":
                try:
                    checked, _ = policy.preflight(vault_dir, args.path, automatic=True)
                    tree = parse_rules_from_markdown(rules_path)
                    resolved = tree.resolve_manual_path(split_category_path(args.path)) if not tree.errors else None
                    allowed = bool(resolved)
                    if resolved:
                        # A heading alone can match a keyword outside the allowlist.
                        # Detect that before asking an agent to draft any content.
                        path = tuple(resolved)
                        with recording_queue._database(vault_dir) as db:
                            _screen_unit(checked, policy.read(db), tree, SourceUnit("", [], path, path, 1))
                except (policy.Denied, OSError, ValueError):
                    allowed = False
                info = dict(allowed=allowed, mode=policy.status(vault_dir)["mode"]) if allowed else dict(allowed=False)
            else:
                if args.action != "status":
                    policy.configure(vault_dir, args.action, args.project, args.path)
                info = policy.status(vault_dir)
            _emit(dict(status="ok", **info), args.json, [f"{k}: {v}" for k, v in info.items()])
            return 0

        if args.subcommand.endswith("-hook"):
            from codex_hooks import handle_event
            agent = args.agent if args.subcommand == "agent-hook" else args.subcommand[:-5]
            if not re.fullmatch(policy.AGENT_ID, agent):
                raise ValueError("Invalid adapter identifier.")

            # Hook payloads are UTF-8 even when the Windows console is not.
            raw = getattr(sys.stdin, "buffer", sys.stdin).read()
            try:
                event = json.loads(raw)
            except (ValueError, RecursionError):
                policy.close_turn(vault_dir, agent=agent)
                raise ValueError("Expected an agent event.") from None
            if not isinstance(event, dict):
                policy.close_turn(vault_dir, agent=agent)
                raise ValueError("Expected an agent event.")

            def retry_current(key):
                recovered = _recover(vault_dir, rules_path, metadata_path, key)
                if recovered["status"] != "ok":
                    print("Agent2Topic recording pending. Check a2t recover --dry-run.", file=sys.stderr)

            response = handle_event(vault_dir, event, recover=retry_current, agent=agent, guide=True)
            print(json.dumps(response))
            return 0

        if args.subcommand == "recover":
            visibility.current(vault_dir)
            payload = _recover(vault_dir, rules_path, metadata_path, args.task_id, args.limit, args.dry_run)
            lines = [f"Pending recordings: {payload['pending']}"]
            lines.extend(f"{job['task_id']} {job['source_id']} {job.get('status', job['stage'])} "
                         f"{job.get('message', '')}".rstrip() for job in payload["jobs"])
            _emit(payload, args.json, lines)
            return 0 if payload["status"] == "ok" else 1

        if args.subcommand == "append":
            origin, active = policy.preflight(vault_dir, args.path)
            task_id = args.task_id if args.task_id is not None else active
            if origin and (args.session or args.create_rule or args.no_escape_headings
                           or (args.binding and task_id != active)
                           or (args.agent and (not origin.session or args.agent != origin.turn.rsplit("-", 1)[0]))
                           or (task_id is not None and policy.sensitive(task_id))):
                raise policy.Denied()
            if task_id is not None:
                recording_queue.validate_task_id(task_id)
                if args.no_update:
                    raise ValueError("Task recording requires an immediate update. Remove --no-update.")
            if args.supersedes is not None:
                if args.no_update:
                    raise ValueError("--supersedes requires an immediate index update.")
                if args.state not in (None, "active"):
                    raise ValueError("--supersedes requires an active replacement.")
                args.state = "active"
                args.supersedes = args.supersedes.strip().lower()
            request = dict(
                raw_category_path=args.path, content=_read_body() if args.stdin else args.content,
                title=args.title, date_str=args.date, log_file=args.log_file,
                auto_create_rule=args.create_rule, escape_headings=not args.no_escape_headings,
                files=args.files, kind=args.kind, merge_same_topic=not args.no_merge,
                commit=args.commit or (detect_git_head_commit() if args.git else None),
                agent=(args.agent or (origin.turn.rsplit("-", 1)[0] if origin and origin.turn else None)
                       or os.environ.get("AGENT2TOPIC_AGENT_ID", "").strip()
                       or os.environ.get("PAGENT_AGENT_ID", "").strip() or None),
                session=(args.session or os.environ.get("AGENT2TOPIC_SESSION_ID", "").strip()
                         or os.environ.get("PAGENT_SESSION_ID", "").strip() or None),
                state=args.state, supersedes=args.supersedes,
            )
            reserved_id, new, reserved_stage = _stage(vault_dir, rules_path, task_id, request, origin)
            with VaultProcessLock(vault_dir, "agent-append", command="a2t append"):
                res, error = _record(vault_dir, rules_path, metadata_path, task_id, request,
                                     no_update=args.no_update, new=new)
            if task_id:
                res["task_id"] = task_id
            if args.brief_receipt:
                receipt = dict(status="error" if error else "ok", source_id=res["source_id"],
                               updated=not (error or args.no_update or res.get("duplicate")))
                if res.get("duplicate"):
                    receipt["duplicate"] = True
                if error:
                    receipt["message"] = "Saved. Retry indexing with recover." if task_id else "Saved. Run update."
                    if task_id:
                        receipt.update(queued=True, task_id=task_id)
                print(serialize(receipt, True))
                return 1 if error else 0
            if error:
                if origin:
                    error = "Check the collection policy and saved source."
                payload = {
                    "status": "error", "message": "Entry appended, but classification update failed.",
                    "details": error, **res,
                }
                if task_id:
                    payload.update(queued=True, message="Entry saved. Retry indexing with 'a2t recover'.")
                _emit(payload, args.json, [payload["message"], payload["details"]])
                return 1
            payload = {"status": "ok", **res, "updated": not (args.no_update or res.get("duplicate")),
                       "workspace_dir": vault_dir}
            action = "Already recorded" if res.get("duplicate") else "Recorded"
            _emit(payload, args.json, [
                f"{action} {res['source_id']} in {os.path.join(vault_dir, res['log_path'])} "
                f"under {' > '.join(res['category_path'])}"
            ])
            return 0

        if args.subcommand == "context":
            payload = query_topic_context(
                vault_dir,
                metadata_path,
                rules_path,
                args.topic,
                limit=args.limit,
                offset=args.offset,
                mode=args.mode,
                max_chars=args.max_chars,
                max_entry_chars=args.max_entry_chars,
                compact=args.compact,
            )
            if args.compact:
                _emit_recall(args, payload)
                return 0
            lines = [
                f"Topic: {' > '.join(payload['topic_path'])} "
                f"({payload['returned_entries']}/{payload['total_entries']} entries, mode={payload['mode']})",
                f"Review file: {payload['review_path'] or '(none)'}",
            ]
            if payload["review_markdown"]:
                lines.extend(["", payload["review_markdown"].rstrip()])
            else:
                for item in payload["entries"]:
                    lines.append(
                        f"- [{item['source_id']}] {item.get('date', '')} · {item['title']} "
                        f"({item.get('kind') or 'note'}): {item.get('summary') or ''}"
                    )
            _emit_recall(args, payload, lines)
            return 0

        if args.subcommand == "recap":
            if args.recap_action:
                if args.recap_action == "schedule":
                    result = recap_schedule.execute(vault_dir, metadata_path, args)
                else:
                    result = career_cases.execute(vault_dir, metadata_path, args)
                _emit(result, args.json, [json.dumps(result, ensure_ascii=False, indent=2)])
                return int(result["status"] == "error")
            result = recap_workspace(vault_dir, metadata_path, args)
            _emit_recall(args, result, recap.lines(result))
            return 0

        if args.subcommand == "search":
            payload = search_workspace_entries(
                vault_dir,
                metadata_path,
                rules_path,
                query=args.query,
                file_filter=args.file,
                kind_filter=args.kind,
                commit_filter=args.commit,
                agent_filter=args.agent,
                session_filter=args.session,
                topic_filter=args.topic,
                deep=args.deep,
                sort=args.sort,
                aliases=args.alias,
                flexible=args.flex_space,
                state=args.state,
                quantity=args.quantity,
                for_recap=args.for_recap,
                limit=args.limit,
                offset=args.offset,
                max_chars=args.max_chars,
                max_entry_chars=args.max_entry_chars,
                compact=args.compact,
            )
            if args.compact:
                _emit_recall(args, payload)
                return 0
            lines = [f"Matches: {payload['returned_entries']}/{payload['total_matches']}"]
            if payload["related_reviews"]:
                lines.append(f"Related reviews: {', '.join(payload['related_reviews'])}")
            for item in payload["results"]:
                cat_str = " > ".join(item["categories"][0]) if item.get("categories") else "Unclassified"
                kind_tag = f" [{item['kind']}]" if item.get("kind") else ""
                if item.get("state"):
                    kind_tag += f" [{item['state']}]"
                files_tag = f" (files: {', '.join(item['files'])})" if item.get("files") else ""
                commit_tag = f" @{item['commit']}" if item.get("commit") else ""
                lines.append(
                    f"- [{item['source_id']}] {item.get('date', '')} · {cat_str} · {item['title']}{kind_tag}{files_tag}{commit_tag}"
                )
            _emit_recall(args, payload, lines)
            return 0

        if args.subcommand == "status":
            pending_count, _ = recording_queue.pending(vault_dir)
            metadata = _read_index(vault_dir, metadata_path) if os.path.isfile(metadata_path) else {}
            visibility.current(vault_dir, metadata)
            if args.compact:
                stats = metadata.get("stats", {})
                counts = {k: stats.get(k, 0) for k in ("source_files", "source_units", "generated_files")}
                payload = dict(status="ok", indexed=bool(metadata), stats=counts, pending_recordings=pending_count,
                               needs_review_count=stats.get("needs_review", 0))
                if len(serialize(payload, True)) > _validate_max_chars(args.max_chars):
                    raise ValueError("Increase --max-chars.")
                _emit_recall(args, payload)
                return 0
            if args.max_chars is not None:
                raise ValueError("Use status --compact with --max-chars.")
            items = (
                build_review_items(vault_dir, metadata_path, rules_path)
                if os.path.isfile(metadata_path)
                else []
            )
            payload = {
                "status": "ok",
                "stats": metadata.get("stats", {}),
                "needs_review_count": len(items),
                "pending_recordings": pending_count,
                "needs_review": items,
            }
            lines = [
                f"Pending recordings: {pending_count}",
                f"Needs review: {len(items)}",
                *[
                    f"- [{item['source_id']}] {item['source_path']}:{item['source_line']} "
                    f"{item['source_heading']} ({'; '.join(item['review_reasons'])})"
                    for item in items
                ],
            ]
            _emit(payload, args.json, lines)
            return 0

        if args.subcommand == "classify":
            if not args.path and policy.status(vault_dir)["protected"] and policy.agent_environment():
                raise policy.Denied()
            for path in args.path or []:
                origin, _ = policy.preflight(vault_dir, path)
                if origin and origin.session:
                    raise policy.Denied()
            with VaultProcessLock(vault_dir, "agent-classify", command="a2t classify"):
                metadata = _read_index(vault_dir, metadata_path)
                entry = metadata.get("entries", {}).get(args.source_id)
                if not isinstance(entry, dict):
                    raise ValueError(f"Source ID not found in metadata: {args.source_id}")
                tree = parse_rules_from_markdown(rules_path)
                _fp, _rel, _units, _idx, unit = locate_source_unit(
                    vault_dir, tree, args.source_id, entry
                )
                fingerprint = source_unit_fingerprint(unit)
                with recording_queue.transaction(vault_dir) as db:
                    if visibility.get(db, "pause_all"):
                        raise policy.Denied()
                    if policy.read(db):
                        if args.source_id in policy.suspended_sources(db):
                            raise policy.Denied()
                        for path in [unit.category_path, *(args.path or [])]:
                            origin, _ = policy.current(db, path)
                            if origin.session:
                                raise policy.Denied()
                    if args.clear_manual:
                        edit_res = remove_manual_categories(
                            args.source_id, fingerprint, vault_dir, metadata_path, rules_path
                        )
                    else:
                        if not args.path:
                            raise ValueError("Specify at least one --path or --clear-manual.")
                        raw_paths = [list(split_category_path(p)) for p in args.path]
                        edit_res = apply_manual_categories(
                            args.source_id, raw_paths, fingerprint, vault_dir, metadata_path, rules_path
                        )
                rebuild = run_production_classifier(vault_dir, lock_held_by_parent=True)
            if not rebuild.get("ok", True):
                raise RuntimeError(f"Classifier rebuild failed: {rebuild.get('output', '')}")
            payload = {"status": "ok", **edit_res}
            _emit(payload, args.json, [f"Updated classification for {args.source_id} in {edit_res['source_path']}"])
            return 0

        if args.subcommand == "source":
            budget = _validate_max_chars(args.max_chars)
            metadata = _read_index(vault_dir, metadata_path)
            entry = metadata.get("entries", {}).get(args.id)
            if not isinstance(entry, dict):
                raise ValueError(f"Source ID not found: {args.id}")
            tree = parse_rules_from_markdown(rules_path)
            _fp, _rel, _units, _idx, unit = locate_source_unit(
                vault_dir, tree, args.id, entry
            )
            entry = dict(entry, source_heading=unit.title, source_line=unit.start_line)
            entry.update(extract_entry_metadata(unit.content))
            if metadata["entries"][args.id].get("state") == "superseded":
                entry["state"] = "superseded"
            replacement = _replacements(metadata["entries"]).get(args.id)
            if replacement:
                entry.update(state="superseded", superseded_by=replacement)
            if budget is not None:
                payload = source_window(args.id, entry, unit.content, budget, args.offset,
                                        args.around, args.compact)
                _emit_recall(args, payload, [payload["content"]])
                return 0
            payload = {
                "status": "ok",
                "source_id": args.id,
                **entry,
                "content": unit.content,
                "truncated": False,
            }
            _emit(
                payload,
                args.json,
                [f"Source ID: {args.id} ({entry.get('source_path')}:{entry.get('source_line')})", "", unit.content],
            )
            return 0

        if args.subcommand in {"tray", "shortcut"}:
            import dashboard_launcher
            return dashboard_launcher.launch(vault_dir, args)
        if args.subcommand in {"view", "dashboard", "rewind"}:
            import workspace_viewer

            port = args.port if args.port is not None else (8000 if args.subcommand == "view" else 0)
            view_argv = ["--port", str(port), "--vault-dir", vault_dir]
            if args.subcommand != "view":
                view_argv.append("--dashboard")
            if args.subcommand == "rewind":
                from rewind_preview import checked_year
                view_argv.extend(["--year", checked_year(args.year or str(date.today().year))])
            if args.no_browser:
                view_argv.append("--no-browser")
            if args.no_update_check:
                view_argv.append("--no-update-check")
            if getattr(args, "refresh", False) and not args.no_refresh:
                view_argv.append("--refresh")
            return workspace_viewer.main(view_argv, version=PAGENT_VERSION)

    except policy.Denied:
        if args.subcommand.endswith("-hook"):
            print("{}")
            return 0
        if args.subcommand == "recap":
            _emit_recall(args, dict(status="error", message="Collection policy unavailable."),
                         ["Collection policy unavailable."])
            return 1
        if args.subcommand in ("append", "rule-add", "classify"):
            policy.close_turn(vault_dir)
            _emit(dict(status="skipped", reason="collection_policy"), args.json, [
                "Recording skipped by collection policy. Check 'a2t policy status', the project and topic, "
                "and the active hook session for automatic recording."])
            return 0
        _emit(dict(status="error", message="Collection policy unavailable."), getattr(args, "json", False),
              ["Collection policy unavailable."])
        return 1
    except ProcessLockUnavailable as exc:
        if args.subcommand.endswith("-hook"):
            print("{}")
            print("Agent2Topic recording queued while the workspace is busy.", file=sys.stderr)
            return 0
        if args.subcommand == "append" and reserved_id:
            message = "Workspace busy. Task reserved. Check 'a2t recover --dry-run' before retrying."
            _emit(dict(status="busy", queued=reserved_stage != "done",
                       task_id=task_id, source_id=reserved_id, message=message),
                  args.json, [message])
            return LOCK_BUSY_EXIT_CODE
        if getattr(args, "json", False):
            print(json.dumps({"status": "busy", "message": str(exc), "owner": exc.owner}, ensure_ascii=False))
        else:
            print_lock_error(exc)
        return LOCK_BUSY_EXIT_CODE
    except (ValueError, ReviewError, StateFileError, RuntimeError, OSError) as exc:
        if origin or args.subcommand == "policy":
            exc = ValueError("Recording or collection settings unavailable.")
        if args.subcommand.endswith("-hook"):
            # Never leak the prompt or technical diagnostics into model context.
            print("{}")
            print("Agent2Topic hook unavailable. Check the event, workspace and recording queue.", file=sys.stderr)
            return 0
        if args.subcommand == "append" and reserved_id:
            try:
                stage = recording_queue.task_status(vault_dir, task_id)
            except RuntimeError:
                stage = None
            if stage in ("pending", "saved"):
                message = f"{exc} Recording queued. Use 'a2t recover --task-id {task_id}' to retry."
                _emit(dict(status="error", queued=True, stage=stage, task_id=task_id,
                           source_id=reserved_id, message=message), args.json, [message])
                return 1
        if getattr(args, "compact", False) or (hasattr(args, "compact") and args.json):
            error = serialize(dict(status="error", message=str(exc)), True)
            if args.subcommand == "recap" and args.max_chars and 0 < args.max_chars < len('{"status":"error"}'):
                print("Increase --max-chars to fit the summary and one candidate.", file=sys.stderr)
                return 1
            if args.max_chars and 0 < args.max_chars < len(error):
                error = next((msg for msg in ('{"status":"error","message":"Increase --max-chars"}',
                                             '{"status":"error"}', '{}', '0')
                              if len(msg) <= args.max_chars), "")
            print(error)
        elif getattr(args, "json", False):
            print(json.dumps({"status": "error", "message": str(exc)}, ensure_ascii=False))
        else:
            print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
