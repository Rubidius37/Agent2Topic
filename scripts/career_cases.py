"""Private monthly drafts and separately authored, revision-checked cases."""

import argparse
from datetime import date, datetime
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

from atomic_io import atomic_write_json, load_json_state
from collection_content import safe_reply
import collection_policy as policy
import hierarchical_classifier as hc
from privacy_cleanup import files
from process_lock import VaultProcessLock
import recap
import recap_highlights
import recording_queue as queue
from review_ops import locate_source_unit, ReviewError
import visibility as vis


FIELDS = ("problem", "my_role", "team_role", "ai_role", "outcome", "evidence", "limitations",
          "public_copy", "work_period", "verified_on", "credit_period", "verification",
          "before", "after", "unit", "baseline", "sample_size", "conditions", "exclusions")
STATES = ("draft", "confirmed", "excluded")


def parser(actions):
    for name, help_text in (
        ("refresh", "Save a private monthly draft without changing the schedule."),
        ("show", "Read current monthly candidates and saved cases."),
        ("review", "Save a selected case or exclude a candidate from the draft."),
    ):
        p = actions.add_parser(name, help=help_text)
        p.add_argument("--period", dest="month", required=True, help="Calendar month YYYY-MM.")
        p.add_argument("--json", action="store_true", default=argparse.SUPPRESS)
        if name == "show":
            p.add_argument("--project", help="Exact two-level project from this month's draft.")
            p.add_argument("--id", help="Show one candidate or saved case, including an exclusion.")
            p.add_argument("--all", action="store_true", help="Show more than the first three candidates.")
        if name == "review":
            p.add_argument("--id", required=True, help="Primary source ID, also the stable case ID.")
            p.add_argument("--add-id", action="append", default=[], help="Attach another eligible source.")
            p.add_argument("--revision", type=int, required=True, help="Expected case revision, initially 0.")
            p.add_argument("--state", choices=STATES, default="draft")
            p.add_argument("--stdin", action="store_true",
                           help="Merge a JSON object of text fields from stdin: " + ", ".join(FIELDS))


def month(value):
    period = recap.Period.parse(value)
    if len(period.months) != 1:
        raise ValueError("Monthly drafts require YYYY-MM.")
    return period


def _private(vault, *parts, create=False):
    root = vault / "Career" / "private"
    path = root.joinpath(*parts)
    if path.resolve() != path or path.is_symlink():
        raise ValueError("Private recap paths must stay inside the workspace.")
    if create:
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        ignore = root / ".gitignore"
        try:
            with ignore.open("xb") as stream:
                stream.write(b"*\n")
        except FileExistsError:
            if ignore.is_symlink() or ignore.read_bytes().strip() != b"*":
                raise ValueError("Check the ignore rule in Career/private before saving.")
    return path


def _fields(data):
    if (not isinstance(data, dict) or set(data).difference(FIELDS)
            or any(not safe_reply(v) for v in data.values())):
        raise ValueError("Use supported case text fields without private identifiers or credentials.")
    if data.get("verified_on"):
        date.fromisoformat(data["verified_on"])
    if data.get("credit_period"):
        month(data["credit_period"])
    return data


def _check_case(item, path):
    sources = item.get("sources")
    if (item.get("schema_version") != 1 or item.get("case_id") != path.stem
            or item.get("period") != path.parent.name
            or type(item.get("revision")) is not int or item["revision"] < 1
            or item.get("review_state") not in STATES or not isinstance(sources, dict)
            or path.stem not in sources
            or not all(re.fullmatch("[a-f0-9]{8,64}", k) and isinstance(v, str)
                       and re.fullmatch("[a-f0-9]{64}", v) for k, v in sources.items())):
        raise ValueError("Invalid private case. Check the original before saving.")
    _fields(item.get("fields"))
    return item


def _stamp(path):
    info = path.stat()
    return info.st_mtime_ns, info.st_size, info.st_ino


def _read_draft(path):
    old = load_json_state(path, None)
    if old is None:
        return {}
    payload = old.get("payload")
    if (set(old) != {"generator", "kind", "payload", "digest"} or old["generator"] != "a2t"
            or old["kind"] != "draft" or not isinstance(payload, dict)
            or payload.get("schema_version") != 1 or payload.get("period") != path.stem
            or not all(isinstance(payload.get(k), str) for k in ("as_of", "timezone", "input_digest"))
            or old["digest"] != vis.digest(payload)):
        raise ValueError("Edited monthly file preserved. Move it aside before refreshing.")
    return payload


class Monthly:
    """One consistent index and policy snapshot per manual or scheduled batch."""

    def __init__(self, vault, metadata_path, db, *, now=None):
        self.vault = Path(vault).resolve()
        self.db = db
        self.access = vis.snapshot(db)
        self.now = now or datetime.now().astimezone()
        self.through = self.now.date().isoformat()
        self.index = Path(metadata_path)
        self.rules = self.vault / "Classification_Rules.md"
        self.inputs = {p: _stamp(p) for p in (self.index, self.rules)}
        data = hc.load_metadata(metadata_path)
        self.access.check(data)
        self.entries = recap.validate_index(data)
        if data.get("rules_digest") != sha256(self.rules.read_bytes()).hexdigest():
            raise ValueError("Rules changed. Check the workspace and run update.")
        self.pending = list(queue.pending_scopes(db))
        # Resolve replacements globally before hiding dates beyond the cutoff.
        self.rows = [row for row in recap.candidates(self.entries, ()) if row[0][0] <= self.through]
        self.scoped = {key[-1] for key, entry, paths in self.rows
                       if self.access.in_recap_scope(key[-1], paths, entry.get("session"))}
        self.tree = None
        self.cache = {"visibility": self.access}
        self.known = vis.get(db, "monthly_periods", [])
        self.policy = vis.digest([self.access.stamp, self.access.choices_version,
                                  vis.get(db, "policy_version", 0)])

    def check(self):
        if any(_stamp(path) != stamp for path, stamp in self.inputs.items()):
            raise ChangedInputs("Recap inputs changed during this operation. Retry.")

    def verify(self, sid):
        return self.verified_unit(sid) is not None

    def verified_unit(self, sid):
        entry = self.entries[sid]
        if self.tree is None:
            self.tree = hc.parse_rules_from_markdown(self.rules)
            if self.tree.errors:
                raise ValueError("Check classification rules before reviewing evidence.")
        try:
            *_, unit = locate_source_unit(self.vault, self.tree, sid, entry, parse_cache=self.cache)
        except (ReviewError, OSError, RuntimeError):
            return None
        if (hc.source_unit_fingerprint(unit) == entry["source_fingerprint"]
                and list(unit.heading_path) == entry.get("source_heading_path")):
            return unit
        return None

    def blocked_text(self, fields):
        return bool(self.access.config and policy.blocked_message(
            self.vault, self.access.config, "\n".join(fields.values())))

    def prepare(self, label):
        period = month(label)
        pending = recap.pending_count(self.pending, period, (), self.access, self.entries, through=self.through)
        result = recap.summarize(period, self.rows, self.access, pending, limit=len(self.entries),
                                 offset=0, budget=None, compact=False, scoped=self.scoped)
        by_id = {row["source_id"]: row for row in result["entries"]}
        fingerprints = {}
        for key, entry, paths in self.rows:
            day, rel, _, _, sid = key
            if not period.contains(day) or sid not in self.scoped:
                continue
            fp = entry.get("source_fingerprint")
            if not isinstance(fp, str) or not re.fullmatch("[a-f0-9]{64}", fp):
                raise ValueError("Missing evidence fingerprint. Check the workspace and run update.")
            fingerprints[sid] = [fp, paths, entry["primary_category"], entry.get("state"),
                                 entry.get("supersedes"), entry.get("superseded_by")]
            if sid not in by_id:
                continue
            path = self.vault / rel
            if (not rel.startswith("Daily_Logs/") or path.resolve() != path
                    or not path.is_relative_to(self.vault / "Daily_Logs") or not path.is_file()):
                raise ValueError("Evidence missing or moved. Check the workspace and run update.")
            if path not in self.inputs:
                self.inputs[path] = _stamp(path)
            stamp = self.inputs[path]
            if stamp[0] > self.inputs[self.index][0] and not self.verify(sid):
                raise ValueError("Evidence changed. Check the workspace and run update.")
            by_id[sid].update(revision=0, review_state="candidate", evidence_check="unverified")

        cases = {}
        excluded = set()
        for path in files(_private(self.vault, "cases", label), "*.json"):
            if path.stem not in by_id:
                continue
            self.inputs[path] = _stamp(path)
            case = _check_case(load_json_state(path, {}), path)
            sources = case["sources"]
            if not sources.keys() <= by_id.keys() or self.blocked_text(case["fields"]):
                # Never return prose or references from a partially hidden case.
                excluded.add(path.stem)
                continue
            if case["review_state"] == "excluded":
                excluded.add(path.stem)
            cases[path.stem] = case

        excluded_refs = set(excluded)
        for sid, case in cases.items():
            row = by_id[sid]
            if excluded_refs.intersection(case["sources"]) - {sid}:
                excluded.add(sid)
                continue
            changed = [ref for ref, fp in case["sources"].items()
                       if fp != self.entries[ref]["source_fingerprint"] or not self.verify(ref)]
            state = case["review_state"]
            row.update(revision=case["revision"], case_id=sid, sources=list(case["sources"]),
                       review_state="needs_review" if changed and state != "excluded" else state,
                       evidence_check="changed" if changed else "matched", changed_sources=changed)
            if state != "excluded":
                row["fields"] = case["fields"]
        result["entries"] = [r for sid, r in by_id.items() if sid not in excluded]
        recap_highlights.arrange(result, self.entries)
        result["active_days"] = len({self.entries[sid]["date"] for sid in fingerprints})
        result.update(returned_entries=len(result["entries"]), has_more=False)
        result["candidate_count"] = len(result["entries"])
        result["confirmed_cases"] = sum(r["review_state"] == "confirmed" for r in result["entries"])
        result["weekly_records"] = [0] * 5
        for sid in fingerprints:
            day = int(self.entries[sid]["date"][-2:])
            result["weekly_records"][(day - 1) // 7] += 1
        result["review_fields"] = list(FIELDS)
        result["schema_version"] = 1
        result["input_digest"] = vis.digest([self.policy, fingerprints, cases, result])
        return result, by_id, cases

    def draft(self, label, *, save=False, zone="local", selected=None):
        result, _, cases = self.prepare(label)
        path = _private(self.vault, "monthly", label + ".json", create=save)
        payload = _read_draft(path)
        changed = payload.get("input_digest") != result["input_digest"]
        if changed:
            result["as_of"] = self.now.isoformat(timespec="seconds")
            result["timezone"] = zone
        else:
            result.update(as_of=payload["as_of"], timezone=payload["timezone"])
        self.check()
        if save and changed:
            atomic_write_json(path, dict(generator="a2t", kind="draft", payload=result, digest=vis.digest(result)))
        if save and label not in self.known:
            self.known = sorted([*self.known, label])
            vis.put(self.db, "monthly_periods", self.known)
        result.update(saved=save or not changed, changed=changed, written=save and changed)
        if selected:
            row = next((r for r in result["entries"] if r["source_id"] == selected), None)
            if row is None:
                case = cases.get(selected)
                if case and case["review_state"] == "excluded":
                    row = dict(source_id=selected, review_state="excluded", revision=case["revision"])
            result["entries"] = [row] if row else []
        return result

    def review(self, label, sid, revision, state, changes, others):
        _, by_id, cases = self.prepare(label)
        if sid not in by_id or any(ref not in by_id for ref in others):
            raise ValueError("Choose eligible evidence from this month.")
        previous = cases.get(sid, {})
        path = _private(self.vault, "cases", label, sid + ".json", create=True)
        if (previous.get("revision", 0) != revision or path.exists() != bool(previous)
                or load_json_state(path, {}) != previous):
            raise ValueError("Case revision changed or unavailable. Reopen before saving.")
        refs = dict.fromkeys([sid, *previous.get("sources", {}), *others])
        if any(ref != sid and cases.get(ref, {}).get("review_state") == "excluded" for ref in refs):
            raise ValueError("Cannot cite an excluded source.")
        if not all(self.verify(ref) for ref in refs):
            raise ValueError("Evidence needs review. Check the original and run update.")
        fields = _fields({**previous.get("fields", {}), **_fields(changes)})
        if self.blocked_text(fields):
            raise ValueError("Check case text against blocked topics.")
        if state == "confirmed" and not all(fields.get(k, "").strip() for k in ("my_role", "outcome")):
            raise ValueError("Describe your role and the observed outcome before confirming.")
        case = dict(schema_version=1, case_id=sid, revision=revision + 1, period=label,
                    sources={ref: self.entries[ref]["source_fingerprint"] for ref in refs},
                    fields=fields, review_state=state, approved_revision=None)
        draft_path = _private(self.vault, "monthly", label + ".json")
        cached = _read_draft(draft_path)
        self.check()
        # Revoke the old generated copy before committing a user edit or exclusion.
        if cached:
            draft_path.unlink()
        atomic_write_json(path, case)
        vis.put(self.db, "cases_version", self.access.cases_version + 1)
        if label not in self.known:
            vis.put(self.db, "monthly_periods", sorted([*self.known, label]))
        return dict(status="ok", period=label, case_id=sid, revision=case["revision"], review_state=state)


class ChangedInputs(RuntimeError):
    pass


def refresh(vault, metadata_path, db, periods, now, zone):
    """Retry an external edit once. Policy writers serialize on the same transaction."""
    for attempt in range(2):
        try:
            batch = Monthly(vault, metadata_path, db, now=now)
            receipts = []
            for label in sorted(set(periods).union(batch.known)):
                data = batch.draft(label, save=True, zone=zone)
                if label in periods or data["written"]:
                    receipts.append({k: data[k] for k in ("period", "as_of", "timezone", "written",
                                                         "candidate_count", "highlight_count",
                                                         "confirmed_cases", "pending_in_scope")})
            return receipts
        except ChangedInputs:
            if attempt:
                raise


def _viewer_excerpt(monthly, row):
    """Only a short plain-text quote from the current, verified unit. Never persist it."""
    sid = row["source_id"]
    if row.get("fields", {}).get("outcome") or not row.get("selection_reasons"):
        return
    unit = monthly.verified_unit(sid)
    if unit is None:
        return
    _, _, content = hc.extract_manual_categories(unit.content, monthly.tree)
    body = hc.extract_entry_metadata(hc.replace_active_source_id_comments(content, ""))["search_text"]
    line, _ = recap_highlights.evidence_line(body[:2048])
    text = line.replace("**", "").replace("`", "")
    text = text.strip()
    if text and safe_reply(text) and not monthly.blocked_text({"excerpt": text}):
        row["excerpt"] = text if len(text) <= 160 else text[:159] + "…"


def _quarter_preview(monthly, period):
    """Combine the three private previews under one index and visibility snapshot."""
    parts = [monthly.draft(m) for m in period.months]
    rows = [r for part in reversed(parts) for r in part["entries"]]
    totals = {k: sum(p[k] for p in parts) for k in
              ("record_count", "candidate_count", "highlight_count", "confirmed_cases", "active_days")}
    counts = {}
    for part in parts:
        for name, count in part["project_counts"].items():
            counts[name] = counts.get(name, 0) + count
    pending = recap.pending_count(monthly.pending, period, (), monthly.access, monthly.entries,
                                  through=monthly.through)
    return dict(status="ok", period=period.label, entries=rows, **totals,
                month_counts={p["period"]: p["record_count"] for p in parts},
                project_counts=counts, project_count=len(counts), pending_in_scope=pending,
                changed=any(p["changed"] for p in parts), saved=False, written=False,
                as_of=monthly.now.isoformat(timespec="seconds"), timezone="local")


def _previous_activity(monthly, period, topics):
    """Return counts only, for the same visible projects as the requested month."""
    first = date.fromisoformat(period.label + "-01")
    if first == date.min:
        return None
    previous = date.fromordinal(first.toordinal() - 1).isoformat()[:7]
    try:
        report, _, _ = monthly.prepare(previous)
    except (ValueError, OSError, RuntimeError):
        # Missing previous evidence must not prevent opening the selected month.
        return None
    days = {}
    for row in report["entries"]:
        days.setdefault(row["topic"], set()).add(row["date"])
    return dict(period=previous, count=report["candidate_count"],
                days=sum(map(len, days.values())),
                projects={name: {"count": report["project_counts"][name], "days": len(days[name])}
                          for name in days if name in topics})


def show(vault, metadata_path, label, *, project=None, sid=None, all_rows=False, viewer=False):
    period = recap.Period.parse(label)
    if len(period.months) != 1 and not (viewer and len(period.months) == 3):
        raise ValueError("Expected a month or a viewer quarter.")
    with queue._database(vault) as db:
        if db is not None:
            db.execute("BEGIN")
        monthly = Monthly(vault, metadata_path, db)
        result = (monthly.draft(label, selected=sid) if len(period.months) == 1
                  else _quarter_preview(monthly, period))
        result["periods"] = monthly.known
        rows = result["entries"]
        if project:
            rows = [r for r in rows if r.get("topic") == project]
        result["entries"] = rows if all_rows else rows[:3]
        if viewer:
            access = monthly.access
            result["visibility"] = access.revision + access.choices_version + access.cases_version
            result["through"] = monthly.through
            if len(period.months) == 1 and result["candidate_count"]:
                result["previous"] = _previous_activity(monthly, period, result["project_counts"])
            for row in result["entries"]:
                _viewer_excerpt(monthly, row)
        result.update(returned_entries=len(result["entries"]), has_more=len(rows) > len(result["entries"]))
        monthly.check()
        return result


def execute(vault, metadata_path, args):
    label = month(args.month).label
    if args.recap_action == "show":
        return show(vault, metadata_path, label, project=args.project, sid=args.id, all_rows=args.all)
    if args.recap_action == "review":
        changes = json.load(sys.stdin) if args.stdin else {}
    with VaultProcessLock(vault, "monthly-" + args.recap_action), queue.transaction(vault) as db:
        if args.recap_action == "review":
            return Monthly(vault, metadata_path, db).review(
                label, args.id, args.revision, args.state, changes, args.add_id)
        return dict(status="ok", drafts=refresh(vault, metadata_path, db, [label],
                                               datetime.now().astimezone(), "local"))
