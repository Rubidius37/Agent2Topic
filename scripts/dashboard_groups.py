"""Local dashboard preferences. Only the viewer's visible category prefixes are editable."""

import json
import re
import unicodedata

import recording_queue
import visibility
from collection_policy import _table
from review_ops import ReviewError


def _read(db):
    if not _table(db, "dashboard_groups"):
        return dict(revision=0, groups=[], rules={}, aliases={})
    return json.loads(db.execute("SELECT data FROM dashboard_groups WHERE id=1").fetchone()[0])


def _paths(rows):
    result = {}
    for path in {tuple(row["category"]) for row in rows}:
        for depth, key in enumerate(visibility.topic_keys(path), 1):
            if depth >= 2 or len(path) == 1:
                result[key] = list(path[:depth])
    return result


def _visible(config, paths):
    def expand(items, field):
        return [{"path": paths[key], field: value}
                for key, value in items.items() if key in paths]

    return dict(revision=config["revision"], groups=config["groups"],
                rules=expand(config["rules"], "group"), aliases=expand(config["aliases"], "name"))


def preferences(vault, rows):
    with recording_queue._database(vault) as db:
        config = _read(db)
    return _visible(config, _paths(rows))


def category(entry):
    """Use the same path in the editor and in recaps, excluding an entry-title leaf."""
    paths = entry.get("matched_categories") or []
    primary = entry.get("primary_category") or (
        paths[0]["path"] if paths else (entry.get("source_heading_path") or [])[:-1])
    if len(primary) > 2 and primary[-1] == entry.get("source_heading"):
        primary = primary[:-1]
    return list(primary)


class RecapGroups:
    """Resolve one settings snapshot, only for rows that passed the recap's privacy checks."""

    def __init__(self, db):
        config = _read(db)
        self.groups = {g["id"]: {k: g[k] for k in ("name", "color", "shape")} for g in config["groups"]}
        self.rules = config["rules"]
        self.aliases = config["aliases"]
        self.cache = {}

    def _resolve(self, path):
        if path not in self.cache:
            keys = visibility.topic_keys(path)
            # Empty is an explicit override. A deeper override always wins.
            group = next((self.rules[k] for k in reversed(keys) if k in self.rules), "")
            alias = self.aliases.get(keys[min(2, len(keys)) - 1]) if keys else None
            self.cache[path] = group, alias
        return self.cache[path]

    def apply(self, report, rows, entries):
        if not self.groups and not self.aliases:
            return
        labels = {}
        for row in rows:
            path = category(entries[row["source_id"]])
            group, alias = self._resolve(tuple(path))
            if alias:
                labels[row["topic"]] = dict(name=alias)
            if self.groups:
                topic = row["group_topic"] = "group:" + group
                labels[topic] = self.groups.get(group, dict(name="", shape=1, color=10))
        if self.groups:
            report["grouped"] = True
        if self.groups or labels:
            report["topic_labels"] = labels


def bucket(row):
    """The display identity is separate from the original, filterable project path."""
    return row.get("group_topic", row["topic"])


def _require(condition):
    if not condition:
        raise ReviewError("Invalid dashboard groups.")


def _name(value):
    _require(isinstance(value, str))
    name = unicodedata.normalize("NFC", value.strip())
    _require(0 < len(name) <= 60 and not any(unicodedata.category(c) in {"Cc", "Cf", "Cs"} for c in name))
    return name


def _validate(body, current, paths):
    groups = body["groups"]
    _require(isinstance(groups, list) and len(groups) <= 100)
    ids, names = set(), set()
    for group in groups:
        _require(isinstance(group, dict) and group.keys() == {"id", "name", "shape", "color"})
        key = group["id"]
        _require(isinstance(key, str) and re.fullmatch(r"g[a-z0-9]{1,32}", key) and key not in ids)
        ids.add(key)
        group["name"] = _name(group["name"])
        name = group["name"].casefold()
        _require(name not in names)
        names.add(name)
        for field in ("shape", "color"):
            _require(type(group[field]) is int and 0 <= group[field] < 12)

    by_path = {tuple(p): key for key, p in paths.items()}

    def mappings(section, column):
        entries = body[section]
        _require(isinstance(entries, list) and len(entries) <= len(paths))
        # Preserve assignments outside this view, without returning their paths or names.
        values = {k: v for k, v in current[section].items()
                  if k not in paths and (column == "name" or not v or v in ids)}
        for entry in entries:
            _require(isinstance(entry, dict) and entry.keys() == {"path", column})
            path = entry["path"]
            _require(isinstance(path, list) and all(isinstance(part, str) for part in path))
            key = by_path.get(tuple(path))
            _require(key and key not in values)
            value = entry[column]
            if column == "name":
                _require(len(path) <= 2)
                value = _name(value)
            else:
                _require(isinstance(value, str) and (not value or value in ids))
            values[key] = value
        return values

    return dict(revision=current["revision"] + 1, groups=groups,
                rules=mappings("rules", "group"), aliases=mappings("aliases", "name"))


def save(vault, body, rows, expected_visibility):
    _require(body.keys() == {"revision", "visibility", "groups", "rules", "aliases"})
    _require(type(body["revision"]) is int and type(body["visibility"]) is int)
    paths = _paths(rows)
    with recording_queue.transaction(vault) as db:
        access = visibility.snapshot(db, details=False)
        access.check()
        version = access.revision + access.choices_version + access.cases_version
        current = _read(db)
        if (version != expected_visibility or version != body["visibility"]
                or current["revision"] != body["revision"]):
            raise ReviewError("Dashboard changed. Reload before saving.", 409)
        result = _validate(body, current, paths)
        db.execute("CREATE TABLE IF NOT EXISTS dashboard_groups(id INTEGER PRIMARY KEY, data TEXT NOT NULL)")
        db.execute("INSERT OR REPLACE INTO dashboard_groups VALUES(1, ?)", (json.dumps(result),))
    return dict(visibility=version, grouping=_visible(result, paths))
