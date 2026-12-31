"""Vault-local visibility, separate from write admission and recap selection."""

from dataclasses import dataclass, field
from hashlib import sha256
import json
from pathlib import Path

import collection_policy as policy
import recording_queue as queue
from hierarchical_classifier import normalize_name


def digest(value):
    return sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def topic_keys(path):
    # Existing hand-written rule names may predate collection content screening.
    import unicodedata
    parts = [normalize_name(unicodedata.normalize("NFKC", part)) for part in path]
    return [policy.key("/".join(parts[:i])) for i in range(1, len(parts) + 1)]


def prefixes(path):
    return set(topic_keys(path))


def paths(entry):
    return [tuple(m["path"]) for m in entry.get("matched_categories", ()) if m.get("path")]


def initialize(db):
    db.execute("""CREATE TABLE IF NOT EXISTS privacy_rules(
        kind TEXT, ref TEXT, choice TEXT, PRIMARY KEY(kind,ref))""")
    db.execute("CREATE TABLE IF NOT EXISTS privacy_state(name TEXT PRIMARY KEY, value TEXT NOT NULL)")


def put(db, name, value):
    initialize(db)
    db.execute("INSERT OR REPLACE INTO privacy_state VALUES (?,?)", (name, json.dumps(value)))


def get(db, name, default=None):
    if policy._table(db, "privacy_state"):
        row = db.execute("SELECT value FROM privacy_state WHERE name=?", (name,)).fetchone()
        if row:
            return json.loads(row[0])
    return default


def advance(db):
    put(db, "revision", get(db, "revision", 0) + 1)


@dataclass
class Visibility:
    config: dict = field(default_factory=dict)
    origins: dict = field(default_factory=dict)
    choices: dict = field(default_factory=dict)
    retired: set = field(default_factory=set)
    revision: int = 0
    choices_version: int = 0
    cases_version: int = 0
    deleting: bool = False
    pause_all: bool = False
    restricted_assets: list = field(default_factory=list)

    @property
    def restricted(self):
        return bool(self.config.get("topics") or self.config.get("sessions") or self.config.get("projects"))

    @property
    def stamp(self):
        if not self.restricted and not self.revision:
            return None
        return digest([self.revision, *(self.config.get(k, []) for k in ("topics", "sessions", "projects"))])

    def session(self, sid, legacy):
        origin = self.origins.get(sid)
        if origin and origin.session:
            return origin.session
        return policy.key(legacy) if legacy else None

    def hidden(self, sid, categories, session):
        if not self.restricted:
            return False
        source = self.origins.get(sid)
        topics = set(self.config["topics"])
        return (self.session(sid, session) in self.config["sessions"]
                or bool(source and (set(source.projects).intersection(self.config["projects"])
                                    or any(topics.intersection(p) for p in source.topics)))
                or any(topics.intersection(prefixes(path)) for path in categories))

    def in_recap_scope(self, sid, categories, legacy, *, refs=None, session_ref=None):
        """Explicit exclusions win. Unattributed history requires opt-in."""
        if self.hidden(sid, categories, legacy) or session_ref in self.config.get("sessions", ()):
            return False
        if not self.choices:
            return sid in self.origins
        if refs is None:
            refs = {p for path in categories for p in prefixes(path)}
        keys = [("session", self.session(sid, legacy)), ("source", sid)]
        if session_ref:
            keys.append(("session", session_ref))
        keys.extend(("topic", ref) for ref in refs)
        choices = {self.choices.get(k) for k in keys}
        return "exclude" not in choices and ("include" in choices or sid in self.origins)

    @staticmethod
    def is_candidate(entry):
        return (entry.get("kind") != "recap"
                and entry.get("state") not in ("superseded", "deferred", "rejected"))

    def recap(self, sid, entry):
        return self.is_candidate(entry) and self.in_recap_scope(sid, paths(entry), entry.get("session"))

    def check(self, metadata=None):
        if self.deleting:
            raise RuntimeError("Privacy cleanup in progress. Run 'a2t privacy resume'.")
        if metadata and metadata.get("visibility") != self.stamp:
            raise RuntimeError("Visibility changed. Run 'a2t update' before reading the index.")


def snapshot(db, *, details=True):
    config = policy.read(db) or {}
    state = Visibility(config=config, revision=get(db, "revision", 0),
                       choices_version=get(db, "choices_version", 0),
                       cases_version=get(db, "cases_version", 0),
                       deleting=bool(get(db, "job")), pause_all=bool(get(db, "pause_all")),
                       restricted_assets=get(db, "assets", []))
    if config and (details or state.restricted):
        for sid, raw in db.execute("SELECT source_id, data FROM collection_origins"):
            state.origins[sid] = policy.Origin.decode(raw)
    # A confirmed history import has provenance even in a manual journal.
    # It grants no future hook permission and has no live task to recover.
    if (details or state.restricted) and policy._table(db, "history_imports"):
        for sid, raw in db.execute("SELECT source_id, origin FROM history_imports WHERE origin IS NOT NULL"):
            state.origins[sid] = policy.Origin.decode(raw)
    if policy._table(db, "privacy_rules"):
        for kind, ref, choice in db.execute("SELECT * FROM privacy_rules"):
            if kind == "retired":
                state.retired.add(ref)
            elif details:
                state.choices[kind, ref] = choice
    return state


def current(vault, metadata=None, *, details=False):
    with queue._database(vault) as db:
        state = snapshot(db, details=details)
    state.check(metadata)
    return state


def revision(vault):
    with queue._database(vault) as db:
        policy.read(db)
        if get(db, "job"):
            raise RuntimeError("Cleanup pending.")
        return get(db, "revision", 0) + get(db, "choices_version", 0) + get(db, "cases_version", 0)


def allowed_files(metadata):
    allowed = set(metadata.get("documents", {}))
    allowed.update(entry["source_path"] for entry in metadata.get("entries", {}).values())
    return allowed


def verified_document(metadata, name, raw):
    return metadata.get("documents", {}).get(name) == sha256(raw).hexdigest()


def verify_unit(state, sid, entry, unit):
    if not state.restricted:
        return
    from hierarchical_classifier import source_unit_fingerprint
    if (entry.get("source_fingerprint") != source_unit_fingerprint(unit)
            or list(unit.heading_path) != entry.get("source_heading_path")
            or state.hidden(sid, [unit.category_path, unit.heading_path, *paths(entry)], entry.get("session"))):
        raise RuntimeError("Source visibility changed. Run 'a2t update'.")


def visible_daily(vault, metadata, state, path, raw):
    """Render only indexed, unchanged units. Never splice untrusted gaps."""
    from hierarchical_classifier import parse_markdown_into_units, parse_rules_from_markdown, iter_active_source_id_matches
    tree = parse_rules_from_markdown(Path(vault) / "Classification_Rules.md")
    if tree.errors:
        raise RuntimeError("Cannot verify topic paths.")
    _, units = parse_markdown_into_units(path, tree, content=raw)
    relative = path.relative_to(Path(vault).resolve()).as_posix()
    entries = metadata.get("entries", {})
    output, previous = [], ()
    for unit in units:
        ids = [m[1].lower() for m in iter_active_source_id_matches(unit.content)]
        if len(ids) != 1 or ids[0] not in entries:
            continue
        sid = ids[0]
        entry = entries[sid]
        if entry["source_path"] != relative:
            continue
        verify_unit(state, sid, entry, unit)
        if unit.content.startswith("###### "):
            common = 0
            while (common < min(len(previous), len(unit.heading_path))
                   and previous[common] == unit.heading_path[common]):
                common += 1
            if common == len(unit.heading_path) and common < len(previous):
                common = max(0, common - 1)
            output.extend("#" * (i + 1) + " " + name for i, name in enumerate(unit.heading_path) if i >= common)
            previous = unit.heading_path
        else:
            previous = ()
        output.append(unit.content)
    return "\n\n".join(output)
