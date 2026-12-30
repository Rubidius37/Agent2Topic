"""Calendar recaps from policy-filtered index rows. No journal or output file I/O."""

from collections import defaultdict, deque
from dataclasses import dataclass
from itertools import islice
import re

from document_utils import ENTRY_STATES, source_date_key
from hierarchical_classifier import METADATA_SCHEMA_VERSION, normalize_name
from retrieval import clip, pack_page, serialize
from visibility import topic_keys


@dataclass(frozen=True)
class Period:
    label: str
    months: tuple[str, ...]

    @classmethod
    def parse(cls, value):
        match = re.fullmatch(r"([0-9]{4})(?:-(0[1-9]|1[0-2])|-Q([1-4]))?", value)
        if not match or match[1] == "0000":
            raise ValueError("Use --period YYYY-MM, YYYY-Q1 through YYYY-Q4, or YYYY (0001–9999).")
        year, month, quarter = match.groups()
        start = int(month) if month else 3 * (int(quarter or 1) - 1) + 1
        length = 1 if month else 3 if quarter else 12
        return cls(value, tuple(f"{year}-{i:02d}" for i in range(start, start + length)))

    def contains(self, day):
        # ISO calendar months are half-open intervals, including December 9999.
        return day[:7] in self.months


def replacements_for(entries):
    links = {}
    for sid, entry in entries.items():
        old = entry.get("supersedes") if isinstance(entry, dict) else None
        if not old:
            continue
        if old == sid or old in links:
            raise ValueError("Conflicting replacements in the index. Check the Markdown and run update.")
        links[old] = sid
    checked = set()
    for start in links:
        chain = set()
        while start in links and start not in checked:
            if start in chain:
                raise ValueError("Circular replacement links. Check the Markdown and run update.")
            chain.add(start)
            start = links[start]
        checked.update(chain)
    return links


def candidates(entries, topic):
    prefix = tuple(normalize_name(p) for p in topic)
    replacements = replacements_for(entries)
    for sid, entry in entries.items():
        if not isinstance(entry, dict):
            continue
        if sid in replacements:
            entry = dict(entry, state="superseded", superseded_by=replacements[sid])
        cats = [tuple(m["path"]) for m in entry.get("matched_categories", [])
                if isinstance(m, dict) and m.get("path")]
        if prefix and not any(tuple(normalize_name(c) for c in cat[:len(prefix)]) == prefix
                              for cat in cats):
            continue
        path = entry.get("source_path", "")
        key = (entry.get("date") or source_date_key(path), path, entry.get("source_order", 0),
               entry.get("source_line", 0), sid)
        yield key, entry, cats


def _path(value):
    return isinstance(value, list) and all(isinstance(p, str) and p.strip() for p in value)


def validate_index(metadata):
    """Do not report broken or incompatible input as a quiet month."""
    entries = metadata.get("entries")
    if metadata.get("schema_version") != METADATA_SCHEMA_VERSION or not isinstance(entries, dict):
        raise ValueError("Missing or incompatible index. Check the workspace and run update.")
    stats = metadata.get("stats", {})
    if not isinstance(stats, dict) or stats.get("source_units", len(entries)) != len(entries):
        raise ValueError("Inconsistent index counts. Check the workspace and run update.")
    positions = set()
    for sid, entry in entries.items():
        if not re.fullmatch("[a-f0-9]{8,64}", sid) or not isinstance(entry, dict):
            raise ValueError("Invalid indexed source. Check the workspace and run update.")
        path, line = entry.get("source_path"), entry.get("source_line")
        categories = entry.get("matched_categories")
        previous = entry.get("supersedes")
        if (not isinstance(path, str) or not path or type(line) is not int or line < 1
                or (path, line) in positions or not isinstance(entry.get("source_heading"), str)
                or "superseded_by" in entry
                or not _path(entry.get("primary_category"))
                or not isinstance(categories, list) or not categories
                or not all(isinstance(m, dict) and m.get("path") and _path(m["path"]) for m in categories)
                or entry.get("date") != source_date_key(path)
                or entry.get("state") not in (None, *ENTRY_STATES)
                or any(entry.get(k) is not None and not isinstance(entry[k], str) for k in ("kind", "session"))
                or (previous is not None and not (isinstance(previous, str)
                                                  and re.fullmatch("[a-f0-9]{8,64}", previous)))):
            raise ValueError("Invalid or duplicate index entry. Check the workspace and run update.")
        positions.add((path, line))
    return entries


def pending_count(rows, period, topic, access, entries, *, through=None):
    """Count unfinished work without returning requests, task IDs or message bodies."""
    wanted = topic_keys(topic)[-1] if topic else None
    count = 0
    session_exclusions = any(k == "session" and choice == "exclude" for (k, _), choice in access.choices.items())
    for row in rows:
        sid = row["source_id"]
        session_ref = None
        if sid in entries:
            entry = entries[sid]
            day = entry["date"]
            paths = [m["path"] for m in entry["matched_categories"]]
            session = entry.get("session")
            refs = set()
        else:
            if any(row[k] is not None and not isinstance(row[k], str)
                   for k in ("log_path", "day", "topic", "session", "session_ref")):
                raise ValueError("Invalid pending recording metadata.")
            path = (row["log_path"] or row["day"] or "").replace("\\", "/")
            day = source_date_key(path if path.casefold().endswith(".md") else path + ".md")
            paths = [re.split(r"[/>]", row["topic"])] if row["topic"] else []
            session = row["session"]
            origin = access.origins.get(sid)
            session_ref = row["session_ref"]
            # Older saved receipts dropped the session before indexing.
            if row["stage"] == "saved" and not origin and not row["known_session"] and session_exclusions:
                continue
            refs = {part for path in origin.topics for part in path} if origin else set()
        if not period.contains(day) or (through and day > through):
            continue
        refs.update(part for path in paths for part in topic_keys(path))
        if wanted and wanted not in refs:
            continue
        if access.in_recap_scope(sid, paths, session, refs=refs, session_ref=session_ref):
            count += 1
    return count


def _rotate(groups, order):
    active = deque(iter(groups[name]) for name in order)
    while active:
        group = active.popleft()
        row = next(group, None)
        if row is not None:
            yield row
            active.append(group)


def _candidate(key, entry, name, compact):
    title = " ".join(entry["source_heading"].split())
    row = dict(source_id=key[-1], date=key[0], topic=name,
               title=clip(title, 56) if compact else title, state=entry.get("state"))
    if row["title"] != title:
        row["truncated"] = True
    if entry.get("kind") and not compact:
        row["kind"] = entry["kind"]
    return row


def summarize(period, rows, access, pending, *, limit, offset, budget, compact, scoped=None):
    """Aggregate before paging. A multi-topic source has just one owner."""
    months = dict.fromkeys(period.months, 0)
    groups = defaultdict(list)
    undated = 0
    corrections = {}
    allowed_dates = {}
    for key, entry, paths in rows:
        day, _, _, _, sid = key
        allowed = sid in scoped if scoped is not None else access.in_recap_scope(sid, paths, entry.get("session"))
        if not allowed:
            continue
        if day == "0000-00-00":
            undated += 1
            continue
        allowed_dates[sid] = day
        if not period.contains(day):
            continue
        months[day[:7]] += 1
        if entry.get("superseded_by"):
            corrections[sid] = entry["superseded_by"]
        if not access.is_candidate(entry):
            continue
        primary = entry["primary_category"] or paths[0]
        name = "/".join(primary[:2])
        groups[name].append((key, entry, name))

    # Date descending, then path, physical line and ID ascending. Append order
    # is a different concept and must not influence a historical recap.
    for group in groups.values():
        group.sort(key=lambda r: (r[0][1], r[0][3], r[0][-1]))
        group.sort(key=lambda r: r[0][0], reverse=True)
    order = sorted(groups, key=lambda name: (normalize_name(name), name))
    order.sort(key=lambda name: groups[name][0][0][0], reverse=True)
    total = sum(map(len, groups.values()))
    payload = dict(status="ok", period=period.label, record_count=sum(months.values()),
                   month_counts=months, undated_in_scope=undated, pending_in_scope=pending,
                   project_count=len(order), total_entries=total)
    page = islice(_rotate(groups, order), min(offset, total), min(offset + limit, total))
    candidates = (_candidate(*row, compact) for row in page)
    pack_page(payload, "entries", candidates, total, offset, budget, compact, require_details=True)

    # Keep the mandatory summary and advancing cursor even on a tiny page.
    def optional(key, value):
        payload[key] = value
        if budget is not None and len(serialize(payload, compact)) > budget:
            del payload[key]
            return False
        return True

    links = [dict(source_id=sid, superseded_by=target, date=allowed_dates[target])
             for sid, target in sorted(corrections.items()) if target in allowed_dates]
    if links:
        optional("corrections", links if budget is None else links[:3 if compact else 10])
    projects = order if budget is None else order[:5 if compact else 10]
    counts = {name: len(groups[name]) for name in projects}
    while counts and not optional("project_counts", counts):
        counts.popitem()
    return payload


def lines(result):
    yield (f"{result['period']} | Records {result['record_count']} | "
           f"Candidates {result['total_entries']} | Projects {result['project_count']}")
    yield "Records by month  " + "  ".join(f"{k} {v}" for k, v in result["month_counts"].items())
    yield f"Undated in scope {result['undated_in_scope']} | Pending in period {result['pending_in_scope']}"
    if result["pending_in_scope"]:
        yield "Pending work may make this index incomplete."
    counts = result.get("project_counts", {})
    if counts:
        yield "Candidates by project  " + "  ".join(f"{k} {v}" for k, v in counts.items())
    if len(counts) < result["project_count"]:
        yield "Use --topic to narrow the project list."
    if not result["total_entries"]:
        yield "No eligible candidates in this index for the selected period."
        if not result["record_count"]:
            yield "Check the period, topic and recap permissions with 'a2t privacy list'."
    for row in result["entries"]:
        yield (f"- {row['date']} [{row['source_id']}] {row['topic']} "
               f"({row['state'] or 'unknown'}) {row['title']}")
    for link in result.get("corrections", []):
        yield f"Correction  {link['source_id']} -> {link['superseded_by']} ({link['date']})"
    if result["has_more"]:
        yield f"Continue with --offset {result['next_offset']}"
