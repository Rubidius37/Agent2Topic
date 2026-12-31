"""Plan exact edits before acquiring approval. The journal contains no Markdown."""

from dataclasses import dataclass
from hashlib import sha256
import json
import os
from pathlib import Path
from fnmatch import fnmatch
import re

from atomic_io import atomic_write_text
import backup_storage
import collection_policy as policy
import document_utils as documents
import hierarchical_classifier as hc
import recording_queue as queue
import visibility as vis
from workspace_paths import resolve_workspace_state_dir


def state_dir(vault):
    return Path(resolve_workspace_state_dir(os.path.dirname(hc.__file__), str(vault)))


def preserved_documents(vault, metadata, *roots):
    """Keep authored files, edits and renamed copies out of generated output."""
    vault = Path(vault).resolve()
    known = metadata.get("documents", {})
    old_edits = set(metadata.get("preserved", []))
    preserved = set()
    for root in roots:
        for path in files(vault / root, "*.md"):
            rel = path.relative_to(vault).as_posix()
            data = path.read_bytes()
            if rel in known:
                if not vis.verified_document(metadata, rel, data):
                    preserved.add(rel)
            elif (rel in old_edits or "documents" in metadata
                  or not data.startswith((hc.AUTO_GENERATED_SUBJECT.encode(), hc.AUTO_GENERATED_REVIEW.encode()))):
                preserved.add(rel)
    return preserved


def output_impact(vault):
    changed = {}
    total = 0
    for index, roots in (("organizer_metadata.json", ("Subject", "Topic_Reviews")),
                         (hc.DEFAULT_METADATA_FILE, (hc.DEFAULT_OUTPUT_DIR, hc.DEFAULT_REVIEW_DIR))):
        metadata = hc.load_metadata(str(state_dir(vault) / index))
        protected = preserved_documents(vault, metadata, *roots)
        total += len(protected)
        for name in protected:
            changed[vis.digest(name)] = sha256((vault / name).read_bytes()).hexdigest()
    return total, changed


def files(root, pattern="*"):
    """Never follow redirects into another vault, including Windows junctions."""
    if root.resolve() != root.absolute():
        raise ValueError("Linked privacy target. Check vault paths.")
    if not root.exists():
        return

    def failed(error):
        raise error

    for parent, dirs, names in os.walk(root, onerror=failed):
        dirs.sort()
        for name in dirs + sorted(names):
            path = Path(parent) / name
            if path.is_symlink() or path.resolve() != path.absolute():
                raise ValueError("Linked privacy target. Check vault paths.")
            if name not in dirs and fnmatch(name.casefold(), pattern):
                yield path


def units(path, raw, tree):
    for unit in hc.parse_markdown_into_units(str(path), tree, content=raw)[1]:
        if hc.is_meaningless_content(unit.content) or hc.is_document_preamble(unit):
            continue
        markers = list(hc.iter_active_source_id_matches(unit.content))
        yield (markers[0][1].lower() if len(markers) == 1 else None), unit


@dataclass
class Record:
    sid: str
    path: Path
    unit: hc.SourceUnit
    categories: list
    meta: dict
    session: str | None

    def hidden(self, state):
        return state.hidden(self.sid, [self.unit.category_path, self.unit.heading_path, *self.categories],
                            self.meta.get("session"))

    def eligible(self, state):
        entry = dict(self.meta, matched_categories=[{"path": p} for p in self.categories])
        return not self.hidden(state) and state.recap(self.sid, entry)

    def matches(self, kind, ref):
        if kind == "session":
            return self.session == ref
        if kind == "source":
            return self.sid == ref
        return any(ref in vis.prefixes(p) for p in self.categories)


class Inventory:
    def __init__(self, vault, db):
        self.vault = vault
        self.state = vis.snapshot(db)
        self.choices_version = vis.get(db, "choices_version", 0)
        self.policy_version = vis.get(db, "policy_version", 0)
        rules = vault / "Classification_Rules.md"
        self.tree = hc.parse_rules_from_markdown(rules)
        if self.tree.errors:
            raise ValueError("Invalid classification rules.")
        self.digest = {"rules": sha256(rules.read_bytes()).hexdigest()}
        self.raw, self.records = {}, {}
        self.unidentified = 0
        for path in files(vault / "Daily_Logs", "*.md"):
            raw = path.read_bytes().decode()
            self.raw[path] = raw
            self.digest[str(path)] = vis.digest(raw)
            for sid, unit in units(path, raw, self.tree):
                if sid is None:
                    self.unidentified += 1
                    continue
                if sid in self.records:
                    raise ValueError("Duplicate Source ID. Resolve before managing records.")
                meta = documents.extract_entry_metadata(unit.content)
                categories = hc.classify_unit(unit, self.tree)["paths"]
                self.records[sid] = Record(sid, path, unit, categories, meta,
                                           self.state.session(sid, meta.get("session")))
        retired = self.state.retired.union(r.meta["supersedes"] for r in self.records.values())
        for sid in retired.intersection(self.records):
            self.records[sid].meta["state"] = "superseded"
        self.receipts = {}
        if policy._table(db, "recordings"):
            for row in db.execute("SELECT * FROM recordings"):
                self.receipts[row["source_id"]] = dict(row)

    def pending(self, kind, ref):
        for sid, receipt in self.receipts.items():
            if sid in self.records or receipt["stage"] not in ("pending", "held"):
                continue
            data = json.loads(receipt["data"])
            origin = self.state.origins.get(sid)
            if kind == "source" and sid == ref:
                yield sid
            if kind == "session" and self.state.session(sid, data.get("session")) == ref:
                yield sid
            if kind == "topic":
                path = re.split(r"[/>]", data.get("raw_category_path") or "")
                if ref in vis.prefixes(path) or (origin and any(ref in p for p in origin.topics)):
                    yield sid


def rewrite(raw, edits, detach=None):
    """Only remove complete units and their newly empty parent headings."""
    lines = raw.splitlines(keepends=True)
    original = raw.splitlines()
    removed = set()
    for unit, remaining in edits:
        start = unit.start_line - 1
        end = start + len(unit.lines)
        if original[start:end] != unit.lines:
            raise ValueError("Ambiguous source boundaries. No safe edit.")
        if not detach:
            removed.update(range(start, end))
            continue
        positions = [start + i for i, _ in hc.iter_active_category_lines("\n".join(unit.lines))]
        category = "Category: " + ", ".join("/".join(p) for p in remaining)
        newline = "\r\n" if "\r\n" in raw else "\n"
        if positions:
            lines[positions[0]] = category + newline
            removed.update(positions[1:])
        elif lines[start].startswith("###### "):
            lines[start] = lines[start].rstrip("\r\n") + newline + category + newline
        else:
            raise ValueError("Cannot safely detach this source. Use classify.")
    if not detach:
        branch = []
        headings = []
        for i, (line, code) in enumerate(hc.source_lines_with_code_context(raw)):
            match = None if code else hc.HEADING_RE.match(line)
            if match:
                level = len(match[1])
                while branch and level <= branch[-1][1]:
                    headings.append((branch.pop()[0], i))
                branch.append((i, level))
        headings.extend((i, len(lines)) for i, _ in reversed(branch))
        for start, end in headings:
            if (start not in removed and any(i in removed for i in range(start + 1, end))
                    and all(i in removed or not lines[i].strip() for i in range(start + 1, end))):
                removed.add(start)
    return "".join(line for i, line in enumerate(lines) if i not in removed)


def _assets(record, vault):
    content = record.unit.content
    targets = {m[1] or m[3] for m in documents.IMAGE_TOKEN_RE.finditer(content)}
    targets.update(m[1] for m in re.finditer(r"(?<!!)\[[^\]\n]*\]\(([^)\n]+)\)", content)
                   if "attachments/" in m[1].replace("\\", "/").casefold())
    for target in targets:
        resolved = documents._resolve_source_image_path(target, record.path, vault)
        if resolved:
            name = Path(resolved).relative_to(vault).as_posix().casefold()
            yield vis.digest(name), sha256(Path(resolved).read_bytes()).hexdigest()
        else:
            yield vis.digest(target), None


def _edits(path, raw, tree, selected, detach):
    changes = []
    keep = []
    for sid, unit in units(path, raw, tree):
        if sid not in selected:
            keep.append((sid, hc.source_unit_fingerprint(unit)))
            continue
        remaining = []
        if detach:
            remaining = [p for p in hc.classify_unit(unit, tree)["paths"] if detach not in vis.prefixes(p)]
            if not remaining:
                raise ValueError("Cannot detach the last classification.")
        changes.append((unit, remaining))
    edited = rewrite(raw, changes, detach)
    after = list(units(path, edited, tree))
    if keep != [(s, hc.source_unit_fingerprint(u)) for s, u in after if s not in selected]:
        raise ValueError("Edit would change unrelated sources.")
    for sid, unit in after:
        if sid in selected and (not detach or any(detach in vis.prefixes(p)
                                                  for p in hc.classify_unit(unit, tree)["paths"])):
            raise ValueError("Cannot safely isolate this entry.")
    if detach and sum(s in selected for s, _ in after) != len(changes):
        raise ValueError("Cannot verify classification change.")
    return edited


def _copies(vault):
    for path in files(state_dir(vault) / "source_id_backups"):
        if path.name.casefold().endswith((".md", ".md.gz")):
            yield path
    yield from files(vault / "Daily_Logs", "*.md")


def _read_copy(path):
    if path.suffix.casefold() == ".gz":
        return backup_storage.read_gzip(path)
    return path.read_bytes().decode()


def _private(vault):
    """Unknown or user-edited exports are never automatic cleanup targets."""
    for path in files(vault / "Career" / "private"):
        data = path.read_bytes()
        if path == vault / "Career" / "private" / ".gitignore" and data == b"*\n":
            continue
        try:
            obj = json.loads(data)
        except (ValueError, UnicodeError):
            obj = None
        managed = (isinstance(obj, dict) and obj.get("generator") == "a2t"
                   and obj.get("kind") in ("draft", "cache", "preview")
                   and "payload" in obj and obj.get("digest") == vis.digest(obj["payload"]))
        yield path, sha256(data).hexdigest(), managed


def invalidate_private(vault):
    for path, _, managed in _private(vault):
        if managed:
            path.unlink()


def plan(inv, action, kind, ref):
    if inv.unidentified:
        raise ValueError("Missing or ambiguous Source IDs. Check originals and run update before deletion.")
    detach = ref if action == "detach" else None
    matches = [r for r in inv.records.values() if r.matches(kind, ref)]
    shared = [r for r in matches if len(r.categories) > 1]
    if detach:
        matches = [r for r in shared if any(ref not in vis.prefixes(p) for p in r.categories)]
    selected = sorted(r.sid for r in matches)
    pending = [] if detach else sorted(inv.pending(kind, ref))
    if action == "delete-block":
        # A block retires legacy requests whose origin cannot be checked, too.
        pending = sorted(set(pending).union(
            sid for sid, row in inv.receipts.items()
            if row["stage"] in ("held", "pending") and sid not in inv.state.origins and sid not in inv.records
        ))
    assets, others = {}, set()
    for r in inv.records.values():
        refs = dict(_assets(r, inv.vault))
        if r.sid in selected:
            assets.update(refs)
        else:
            others.update(refs)
    impacts = dict(source_count=len(selected), source_ids=selected, pending_count=len(pending),
                   shared_count=sum(len(r.categories) > 1 for r in matches),
                   associated_topics=sorted({"/".join(p) for r in matches for p in r.categories}),
                   unknown_session_count=sum(not r.session for r in inv.records.values()),
                   attachments=len(assets), shared_attachments=len(others.intersection(assets)),
                   backup_files=0, uncertain_backups=0, private_cache_files=0, preserved_private_files=0)
    edits = {}
    impacts["preserved_documents"], copies = output_impact(inv.vault)
    names = {r.path.name for r in matches}
    for path in _copies(inv.vault):
        backup = path not in inv.raw
        if backup and detach:
            continue
        raw = _read_copy(path) if backup else inv.raw[path]
        key = vis.digest(str(path))
        ids = [s for s, _ in units(path, raw, inv.tree)]
        if backup and (path.stem if path.suffix.casefold() == ".gz" else path.name) in names:
            copies[key] = vis.digest(raw)
            if None in ids or any(sid not in inv.records for sid in ids):
                impacts["uncertain_backups"] += 1
        if not set(selected).intersection(ids):
            continue
        if backup:
            impacts["backup_files"] += 1
        edited = _edits(path, raw, inv.tree, selected, detach)
        edits[key] = [vis.digest(raw), vis.digest(edited)]
    for path, signature, managed in _private(inv.vault):
        copies[vis.digest(str(path))] = signature
        impacts["private_cache_files" if managed else "preserved_private_files"] += 1
    impacts["receipt_count"] = len(set(selected).intersection(inv.receipts)) if not detach else 0
    job = dict(action=action, scope=[kind, ref], edits=edits, pending=pending, impacts=impacts,
               assets=sorted(assets), rules=inv.digest["rules"])
    token = vis.digest([str(inv.vault), job, inv.digest, copies, assets, inv.receipts,
                        inv.state.config, inv.state.revision, inv.choices_version, inv.policy_version,
                        sorted(inv.state.choices.items()), {s: o.encode() for s, o in inv.state.origins.items()}])
    return job, token[:24]


def begin(db, inv, job, topic):
    """Revoke work and persist the intent in a single transaction before editing files."""
    vis.initialize(db)
    kind, ref = job["scope"]
    ids = job["impacts"]["source_ids"] + job["pending"]
    if job["action"] != "detach":
        if policy._table(db, "history_scan_cache"):
            db.execute("DELETE FROM history_scan_cache")
        for sid in ids:
            if sid in inv.receipts:
                task = inv.receipts[sid]["task"]
                vis.put(db, "revoked:" + sha256(task.encode()).hexdigest(), True)
                if policy._table(db, "codex_turns"):
                    db.execute("DELETE FROM codex_turns WHERE task=? OR receipt=?", (task, task))
            db.execute("DELETE FROM recordings WHERE source_id=?", (sid,))
            if policy._table(db, "history_imports"):
                # Keep only the opaque deduplication key to prevent a future rescan
                # silently bringing the erased activity back.
                db.execute("UPDATE history_imports SET source_id=NULL, origin=NULL WHERE source_id=?", (sid,))
            db.execute("DELETE FROM privacy_rules WHERE kind='source' AND ref=?", (sid,))
            if inv.state.config:
                db.execute("DELETE FROM collection_origins WHERE source_id=?", (sid,))
                db.execute("DELETE FROM collection_suspended WHERE source_id=?", (sid,))
            if sid in inv.records:
                old = inv.records[sid].meta.get("supersedes")
                if old:
                    db.execute("INSERT OR REPLACE INTO privacy_rules VALUES ('retired',?,'retired')", (old,))
        vis.put(db, "assets", sorted(set(inv.state.restricted_assets).union(job["assets"])))
    if job["action"] == "delete-block":
        policy.configure(inv.vault, "block-" + kind, path=topic, db=db,
                         session_ref=ref if kind == "session" else None)
    vis.advance(db)
    # Never persist topic names in an interrupted operation.
    job["impacts"].pop("associated_topics", None)
    vis.put(db, "job", job)


def finish(vault, refresh):
    with queue._database(vault) as db:
        job = vis.get(db, "job")
    if not job:
        raise ValueError("No interrupted cleanup.")
    rules = vault / "Classification_Rules.md"
    if sha256(rules.read_bytes()).hexdigest() != job["rules"]:
        raise ValueError("Rules changed. Restore the confirmed rules before resuming.")
    tree = hc.parse_rules_from_markdown(rules)
    detach = job["scope"][1] if job["action"] == "detach" else None
    impacts = job["impacts"]
    ids = impacts["source_ids"]
    remaining = set(job["edits"])
    for path in _copies(vault):
        key = vis.digest(str(path))
        if key not in remaining:
            continue
        raw = _read_copy(path)
        before, after = job["edits"][key]
        if vis.digest(raw) != after:
            if vis.digest(raw) != before:
                raise ValueError("Source changed. Restore confirmed content before resuming.")
            edited = _edits(path, raw, tree, ids, detach)
            if vis.digest(edited) != after:
                raise ValueError("Unexpected source edit.")
            if path.suffix.casefold() == ".gz":
                backup_storage.write_gzip(path, edited.encode(), replace=True)
            else:
                atomic_write_text(path, edited)
        if vis.digest(_read_copy(path)) != after:
            raise RuntimeError("Source verification failed.")
        remaining.remove(key)
    if remaining:
        raise RuntimeError("A confirmed file is missing. Restore it before resuming.")
    if not detach:
        for path in _copies(vault):
            if any(sid in ids for sid, _ in units(path, _read_copy(path), tree)):
                raise RuntimeError("An unconfirmed copy appeared. Check logs and backups.")
    refresh(vault)
    metadata = hc.load_metadata(str(state_dir(vault) / "organizer_metadata.json"))
    if not detach and set(ids).intersection(metadata.get("entries", {})):
        raise RuntimeError("Index cleanup incomplete.")
    if any(managed for _, _, managed in _private(vault)):
        raise RuntimeError("Private cache cleanup incomplete.")
    impacts["preserved_documents"], _ = output_impact(vault)
    with queue.transaction(vault) as db:
        if metadata and metadata.get("visibility") != vis.snapshot(db, details=False).stamp:
            raise RuntimeError("Visibility changed during cleanup.")
        if not detach and any(db.execute("SELECT 1 FROM recordings WHERE source_id=?", (sid,)).fetchone()
                              for sid in ids + job["pending"]):
            raise RuntimeError("Recording cleanup incomplete.")
        vis.put(db, "job", None)
    residual = [] if detach else [k for k in ("attachments", "uncertain_backups", "preserved_private_files",
                                             "preserved_documents")
                                  if impacts[k]]
    locations = {"attachments": "attachments/", "uncertain_backups": "scripts/source_id_backups/",
                 "preserved_documents": "Subject/, Topic_Reviews/ and preview folders",
                 "preserved_private_files": "Career/private/"}
    return dict(status="partial" if residual else "ok", action=job["action"], residual=residual,
                check=[locations[k] for k in residual], **impacts)
