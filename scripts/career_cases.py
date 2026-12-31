"""Private calendar drafts and separately authored, versioned cases."""

import argparse
from datetime import date, datetime
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

import annual_recap
import rewind_edition
import recap_export
from atomic_io import atomic_write_json, load_json_state
from collection_content import safe_reply
import collection_policy as policy
import dashboard_groups
import hierarchical_classifier as hc
from privacy_cleanup import files
from process_lock import VaultProcessLock
import recap
import recap_highlights
import portfolio
import recording_queue as queue
from review_ops import locate_source_unit, ReviewError
import visibility as vis


MONTHLY_FIELDS = ("problem", "my_role", "team_role", "ai_role", "outcome", "evidence", "limitations",
                  "public_copy", "work_period", "verified_on", "credit_period", "verification",
                  "before", "after", "unit", "baseline", "sample_size", "conditions", "exclusions")
FIELDS = (*MONTHLY_FIELDS, "constraints", "decision", "action", "turning_point", "career_statement",
          "metric", "aggregation", "public_title", "public_role", "public_evidence")
STATES = ("draft", "confirmed", "excluded")


def parser(actions):
    recap_export.parser(actions)
    for name, help_text in (
        ("refresh", "Save a private calendar draft without changing the schedule."),
        ("show", "Read monthly candidates, a quarterly portfolio or an annual recap."),
        ("review", "Save a selected case or exclude a candidate from the draft."),
    ):
        p = actions.add_parser(name, help=help_text)
        p.add_argument("--period", dest="month", required=True, help="Calendar month YYYY-MM, quarter YYYY-Qn or year YYYY.")
        p.add_argument("--json", action="store_true", default=argparse.SUPPRESS)
        if name == "show":
            p.add_argument("--project", help="Exact two-level project.")
            p.add_argument("--focus", choices=portfolio.FOCUS, help="Order a quarterly or annual case for a role.")
            p.add_argument("--id", help="Show one candidate or saved case, including an exclusion.")
            p.add_argument("--all", action="store_true", help="Show more than the first three candidates.")
        if name == "review":
            p.add_argument("--id", required=True, help="Primary source ID, also the stable case ID.")
            p.add_argument("--add-id", action="append", default=[], help="Attach another eligible source.")
            p.add_argument("--remove-id", action="append", default=[], help="Detach evidence for separate review.")
            p.add_argument("--revision", type=int, required=True, help="Expected case revision, initially 0.")
            p.add_argument("--state", choices=STATES, default="draft")
            p.add_argument("--stdin", action="store_true",
                           help="Merge a JSON object of text fields from stdin: " + ", ".join(FIELDS))
    p = actions.add_parser("annotate", help="Replace private annual source labels and reviewed empty months.")
    p.add_argument("--period", dest="month", required=True, help="Calendar year YYYY.")
    p.add_argument("--revision", type=int, required=True, help="Current annotations revision, initially 0.")
    p.add_argument("--stdin", required=True, action="store_true", help="JSON with sources and no_results.")
    p.add_argument("--json", action="store_true", default=argparse.SUPPRESS)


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
        if date.fromisoformat(data["verified_on"]).isoformat() != data["verified_on"]:
            raise ValueError("Use YYYY-MM-DD for verification dates.")
    if data.get("credit_period"):
        month(data["credit_period"])
    if data.get("aggregation") not in (None, "", "sum"):
        raise ValueError("Use sum only for explicitly additive measurements, or leave aggregation empty.")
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
    history = item.get("history", [])
    if not isinstance(history, list):
        raise ValueError("Check case history before saving.")
    for version in history:
        if (not isinstance(version, dict) or not isinstance(version.get("sources"), dict)
                or version.get("review_state") not in STATES or type(version.get("revision")) is not int):
            raise ValueError("Invalid case history.")
        _fields(version.get("fields"))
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
        raise ValueError("Edited recap file preserved. Move it aside before refreshing.")
    return payload


class Monthly:
    """One consistent index and policy snapshot per manual or scheduled batch."""

    def __init__(self, vault, metadata_path, db, *, now=None):
        self.vault = Path(vault).resolve()
        self.db = db
        self.access = vis.snapshot(db)
        self.grouping = dashboard_groups.RecapGroups(db)
        self.now = now or datetime.now().astimezone()
        self.through = self.now.date().isoformat()
        self.index = Path(metadata_path)
        self.rules = self.vault / "Classification_Rules.md"
        if not self.index.is_file():
            daily = self.vault / "Daily_Logs"
            if not daily.is_dir() or not hc.count_daily_markdown_files(str(daily)):
                raise ValueError("No journal entries yet. Open 'a2t dashboard' to connect agents or write a first entry.")
            raise ValueError("No workspace index yet. Run 'a2t update' in this workspace, then retry the recap.")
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
        self.quarters = vis.get(db, "quarterly_periods", [])
        self.years = vis.get(db, "annual_periods", [])
        self.eligible = {key[-1]: entry for key, entry, _ in self.rows if key[-1] in self.scoped
                         and key[0] != "0000-00-00" and self.access.is_candidate(entry)}
        self._cases = None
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

    def catalog(self):
        """Resolve cross-month evidence once. Never expose partial or excluded cases."""
        if self._cases is not None:
            return self._cases
        cases, hidden = {}, set()
        self._suppressed = {}
        for path in files(_private(self.vault, "cases"), "*.json"):
            sid = path.stem
            if sid not in self.eligible or path.parent.name != self.eligible[sid]["date"][:7]:
                continue
            if sid in cases or path.parent.parent != self.vault / "Career/private/cases":
                raise ValueError("Check for duplicate or misplaced cases.")
            self.inputs[path] = _stamp(path)
            case = _check_case(load_json_state(path, {}), path)
            if not case["sources"].keys() <= self.eligible.keys() or self.blocked_text(case["fields"]):
                self._suppressed[sid] = case
                hidden.add(sid)
                continue
            cases[sid] = case
            if case["review_state"] == "excluded":
                hidden.add(sid)
        # A nested reference cannot reintroduce a hidden source through another case.
        while True:
            blocked = {sid for sid, case in cases.items() if (set(case["sources"]) - {sid}) & hidden}
            for sid in blocked:
                self._suppressed[sid] = cases.pop(sid)
            if not blocked:
                break
            hidden.update(blocked)
        self._cases = cases, hidden
        return self._cases

    def inspect_case(self, case):
        changed = []
        for ref, fp in case["sources"].items():
            rel = self.entries[ref]["source_path"]
            path = self.vault / rel
            if (not rel.startswith("Daily_Logs/") or path.resolve() != path
                    or not path.is_relative_to(self.vault / "Daily_Logs") or not path.is_file()):
                raise ValueError("Missing or redirected case evidence. Check the workspace.")
            if path not in self.inputs:
                self.inputs[path] = _stamp(path)
            if fp != self.entries[ref]["source_fingerprint"] or not self.verify(ref):
                changed.append(ref)
        return changed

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

        catalog, excluded = self.catalog()
        cases = {sid: catalog[sid] for sid in by_id if sid in catalog}
        for sid, case in cases.items():
            row = by_id[sid]
            changed = self.inspect_case(case)
            state = case["review_state"]
            row.update(revision=case["revision"], case_id=sid, sources=list(case["sources"]),
                       review_state="needs_review" if changed and state != "excluded" else state,
                       evidence_check="changed" if changed else "matched", changed_sources=changed)
            if state != "excluded":
                row["fields"] = case["fields"]
        result["entries"] = [r for sid, r in by_id.items() if sid not in excluded]
        linked = {ref for sid, c in catalog.items() if sid not in excluded for ref in c["sources"] if ref != sid}
        recap_highlights.arrange(result, self.entries, linked)
        result["active_days"] = len({self.entries[sid]["date"] for sid in fingerprints})
        result.update(returned_entries=len(result["entries"]), has_more=False)
        result["candidate_count"] = len(result["entries"])
        result["confirmed_cases"] = sum(r["review_state"] == "confirmed" for r in result["entries"])
        result["weekly_records"] = [0] * 5
        for sid in fingerprints:
            day = int(self.entries[sid]["date"][-2:])
            result["weekly_records"][(day - 1) // 7] += 1
        # Keep the v1 digest stable when only the list of supported editor fields grows.
        # The actual fields and versions are already covered by cases below.
        result["review_fields"] = list(MONTHLY_FIELDS)
        result["schema_version"] = 1
        result["input_digest"] = vis.digest([self.policy, fingerprints, cases, result])
        # Preserve the original evidence digest for reviewed empty months, including
        # those annotated before grouping existed. Only a draft depends on presentation.
        self.grouping.apply(result, result["entries"], self.entries)
        if "topic_labels" in result:
            result["evidence_digest"] = result.pop("input_digest")
            if result.get("grouped"):
                recap_highlights.arrange(result, self.entries, linked)
            result["input_digest"] = vis.digest(result)
        result["review_fields"] = list(FIELDS)
        return result, by_id, cases

    def draft(self, label, *, save=False, zone="local"):
        result, _, _ = self.prepare(label)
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
        return result

    def excluded_in(self, sid, period):
        # Only an explicit review exclusion is recoverable here. The catalog has
        # already discarded cases with blocked, suppressed or out-of-scope sources.
        case = self.catalog()[0].get(sid)
        if not case or case["review_state"] != "excluded":
            return False
        if len(period.months) == 1:
            return period.contains(self.eligible[sid]["date"])
        return portfolio.in_period(self, case, period)

    def quarter(self, label, *, save=False, zone="local"):
        period = recap.Period.parse(label)
        if len(period.months) != 3:
            raise ValueError("Select a calendar quarter.")
        return self._portfolio(period, "quarterly", self.quarters, save, zone)

    def annual(self, label, *, save=False, zone="local"):
        period = recap.Period.parse(label)
        if len(period.months) != 12:
            raise ValueError("Select a calendar year.")
        return self._portfolio(period, "annual", self.years, save, zone)

    def _portfolio(self, period, cycle, known, save, zone):
        label = period.label
        result, parts = portfolio.preview(self, period)
        if cycle == "annual":
            notes = _private(self.vault, "annotations", label + ".json")
            if notes.exists():
                self.inputs[notes] = _stamp(notes)
            result["annual"] = annual_recap.summarize(self, period, result, parts, notes)
        months = [p["input_digest"] for p in parts]
        path = _private(self.vault, cycle, label + ".json", create=save)
        cached = _read_draft(path)
        # Store just the curated portfolio, not a copy of every unselected record.
        payload = {k: v for k, v in result.items() if k != "entries"}
        digest = vis.digest([months, payload])
        changed = cached.get("input_digest") != digest
        payload.update(schema_version=1, input_digest=digest,
                       as_of=self.now.isoformat(timespec="seconds") if changed else cached["as_of"],
                       timezone=zone if changed else cached["timezone"])
        self.check()
        if save and changed:
            if cached != _read_draft(path):
                raise ChangedInputs("Portfolio draft changed during refresh.")
            atomic_write_json(path, dict(generator="a2t", kind="draft", payload=payload, digest=vis.digest(payload)))
        if save and label not in known:
            known.append(label)
            known.sort()
            vis.put(self.db, cycle + "_periods", known)
        result.update(as_of=payload["as_of"], timezone=payload["timezone"], changed=changed,
                      written=save and changed, saved=save or not changed)
        return result

    def review(self, label, sid, revision, state, changes, others, remove=()):
        _, by_id, cases = self.prepare(label)
        catalog, hidden = self.catalog()
        if sid not in by_id or any(ref not in self.eligible or ref in hidden for ref in others):
            raise ValueError("Choose an eligible primary source and visible evidence.")
        previous = cases.get(sid, {})
        if sid in self._suppressed:
            # Only explicit replacement of superseded evidence can recover a case.
            # Privacy-hidden or deleted references never become readable this way.
            prior = self._suppressed[sid]
            unavailable = prior["sources"].keys() - self.eligible.keys()
            corrections = recap.replacements_for(self.entries)
            if (not unavailable or not unavailable <= set(remove) or self.blocked_text(prior["fields"])
                    or not unavailable <= self.scoped
                    or any(corrections.get(ref) not in others for ref in unavailable)):
                raise ValueError("Case evidence unavailable.")
            previous = prior
        path = _private(self.vault, "cases", label, sid + ".json", create=True)
        if (previous.get("revision", 0) != revision or path.exists() != bool(previous)
                or load_json_state(path, {}) != previous):
            raise ValueError("Case revision changed or unavailable. Reopen before saving.")
        old = previous.get("sources", {})
        if sid in remove or not set(remove) <= old.keys() or set(remove).intersection(others):
            raise ValueError("Detach only existing secondary evidence.")
        refs = dict.fromkeys(ref for ref in [sid, *old, *others] if ref not in remove)
        if state != "excluded" and any(
                other != sid and other not in hidden and refs.keys() & item["sources"].keys()
                for other, item in catalog.items()):
            raise ValueError("Evidence already belongs to another case. Detach it first.")
        if not refs.keys() <= self.eligible.keys() or not all(self.verify(ref) for ref in refs):
            raise ValueError("Evidence needs review. Check the original and run update.")
        fields = _fields({**previous.get("fields", {}), **_fields(changes)})
        if self.blocked_text(fields):
            raise ValueError("Check case text against blocked topics.")
        if state == "confirmed" and not all(fields.get(k, "").strip() for k in ("my_role", "outcome")):
            raise ValueError("Describe your role and the observed outcome before confirming.")
        history = list(previous.get("history", []))
        if previous:
            history.append({k: previous[k] for k in ("revision", "sources", "review_state", "fields")})
        case = dict(schema_version=1, case_id=sid, revision=revision + 1, period=label, history=history,
                    sources={ref: self.entries[ref]["source_fingerprint"] for ref in refs},
                    fields=fields, review_state=state, approved_revision=None)
        affected = {self.entries[ref]["date"][:7] for ref in {*refs, *old}}
        related = [c for c in (*catalog.values(), *self._suppressed.values()) if sid in c["sources"]]
        affected.update(c["period"] for c in related)
        paths = [_private(self.vault, "monthly", m + ".json") for m in affected]
        impacted = {portfolio.quarter(m) for m in affected}
        for version in (previous, case, *related):
            impacted.update(portfolio.quarter(self.entries[ref]["date"][:7])
                            for ref in version.get("sources", {}) if ref in self.eligible)
            for key in ("credit_period", "verified_on"):
                value = version.get("fields", {}).get(key)
                if value:
                    impacted.add(portfolio.quarter(value))
        paths.extend(_private(self.vault, "quarterly", q + ".json") for q in self.quarters if q in impacted)
        years = {q[:4] for q in impacted}
        paths.extend(_private(self.vault, "annual", y + ".json") for y in self.years if y in years)
        cached = [path for path in paths if _read_draft(path)]
        self.check()
        # Revoke the old generated copy before committing a user edit or exclusion.
        for draft_path in cached:
            draft_path.unlink()
        atomic_write_json(path, case)
        vis.put(self.db, "cases_version", self.access.cases_version + 1)
        if label not in self.known:
            vis.put(self.db, "monthly_periods", sorted([*self.known, label]))
        return dict(status="ok", period=label, case_id=sid, revision=case["revision"], review_state=state)


class ChangedInputs(RuntimeError):
    pass


def refresh(vault, metadata_path, db, periods, now, zone, *, batch=None):
    """Retry an external edit once. Policy writers serialize on the same transaction."""
    for attempt in range(2):
        try:
            if batch is None or attempt:
                batch = Monthly(vault, metadata_path, db, now=now)
            receipts = []
            annual = {p for p in periods if len(p) == 4}
            quarterly = {p for p in periods if "-Q" in p}
            monthly = set(periods) - quarterly - annual
            if monthly:
                monthly.update(batch.known)
            if quarterly:
                quarterly.update(batch.quarters)
            if annual:
                annual.update(batch.years)
            for label in sorted(monthly) + sorted(quarterly) + sorted(annual):
                method = batch.annual if label in annual else batch.quarter if label in quarterly else batch.draft
                data = method(label, save=True, zone=zone)
                if label in periods or data["written"]:
                    receipts.append({k: data[k] for k in ("period", "as_of", "timezone", "written",
                                                         "candidate_count", "highlight_count",
                                                         "confirmed_cases", "pending_in_scope")})
                    if label in quarterly or label in annual:
                        receipts[-1].update({k: data["portfolio"][k] for k in
                                             ("case_count", "evidence_count", "credited_count", "changes")})
                    if label in annual:
                        receipts[-1]["evidence_count"] = data["annual"]["evidence_count"]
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
        days.setdefault(dashboard_groups.bucket(row), set()).add(row["date"])
    return dict(period=previous, count=report["candidate_count"],
                days=sum(map(len, days.values())),
                projects={name: {"count": report["project_counts"][name], "days": len(days[name])}
                          for name in days if name in topics})


def show(vault, metadata_path, label, *, project=None, sid=None, all_rows=False, viewer=False, focus=None, opening=False):
    period = recap.Period.parse(label)
    if focus and len(period.months) == 1:
        raise ValueError("Role focus applies to quarters and years.")
    with queue._database(vault) as db:
        if db is not None:
            db.execute("BEGIN")
        monthly = Monthly(vault, metadata_path, db)
        result = (monthly.draft(label) if len(period.months) == 1
                  else monthly.quarter(label) if len(period.months) == 3 else monthly.annual(label))
        result["periods"] = [p for p in monthly.known + monthly.quarters + monthly.years
                             if p != label or result["saved"]]
        rows = result["entries"]
        if not viewer and len(period.months) > 1:
            rows = result["portfolio"].pop("cases")
        if sid:
            rows = [r for r in rows if r["source_id"] == sid]
        if project:
            rows = [r for r in rows if r.get("topic") == project]
        if focus and not viewer:
            for item in rows:
                item["document"] = portfolio.document(item, focus)
        if viewer and len(period.months) == 12:
            edition = rewind_edition.edition(db, label, date.today())
            if edition["status"] == "ready" and not rewind_edition.eligible_rows(result, rows)[0]:
                edition["status"] = "empty"
            result["edition"] = edition
            if edition["status"] == "opened" or (opening and edition["status"] == "ready"):
                rewind_edition.attach(result, rows, monthly.entries)
        if not viewer and "annual" in result:
            # Global counts describe the year. Filter private text and case links separately.
            annual_recap.select_details(result["annual"], rows, project, sid, all_rows)
        if not viewer and sid and not rows and monthly.excluded_in(sid, period):
            if not project or project == "/".join(monthly.eligible[sid]["primary_category"][:2]):
                # Never put the excluded title, sources or text into a draft or portfolio.
                rows = [dict(source_id=sid, review_state="excluded", revision=monthly.catalog()[0][sid]["revision"])]
        result["entries"] = rows if all_rows else rows[:3]
        if viewer:
            access = monthly.access
            # Count only attributed, in-scope journal rows. Old unlabelled
            # records are still part of the total, with no guessed provider.
            agents = {}
            for key, entry, _ in monthly.rows:
                if key[-1] not in monthly.scoped or not period.contains(key[0]):
                    continue
                origin = access.origins.get(key[-1])
                if origin and origin.turn:
                    agent = origin.turn.rsplit("-", 1)[0]
                    agents[agent] = agents.get(agent, 0) + 1
            result["agent_counts"] = agents
            result["visibility"] = access.revision + access.choices_version + access.cases_version
            result["through"] = monthly.through
            if len(period.months) == 1 and result["candidate_count"]:
                result["previous"] = _previous_activity(monthly, period, result["project_counts"])
            for row in result["entries"]:
                _viewer_excerpt(monthly, row)
            if "portfolio" in result:
                excerpts = {r["source_id"]: r["excerpt"] for r in rows if "excerpt" in r}
                for item in result["portfolio"]["cases"]:
                    if item["case_id"] in excerpts and item["review_state"] == "candidate":
                        item["excerpt"] = excerpts[item["case_id"]]
        result.update(returned_entries=len(result["entries"]), has_more=len(rows) > len(result["entries"]))
        monthly.check()
        return result


def execute(vault, metadata_path, args):
    period = recap.Period.parse(args.month)
    label = period.label
    if args.recap_action in ("approve", "revoke", "export"):
        return recap_export.execute(vault, metadata_path, period, args, Monthly, _private)
    if args.recap_action == "show":
        return show(vault, metadata_path, label, project=args.project, sid=args.id,
                    all_rows=args.all, focus=args.focus)
    if args.recap_action in ("review", "annotate"):
        changes = json.load(sys.stdin) if args.stdin else {}
    with VaultProcessLock(vault, "recap-" + args.recap_action), queue.transaction(vault) as db:
        if args.recap_action == "annotate":
            if len(period.months) != 12:
                raise ValueError("Annotations require YYYY.")
            batch = Monthly(vault, metadata_path, db)
            path = _private(batch.vault, "annotations", label + ".json", create=True)
            draft = _private(batch.vault, "annual", label + ".json")
            notes = annual_recap.annotate(batch, period, path, changes, args.revision)
            if _read_draft(draft):
                draft.unlink()
            atomic_write_json(path, notes)
            vis.put(db, "cases_version", batch.access.cases_version + 1)
            return dict(status="ok", period=label, revision=notes["revision"])
        if args.recap_action == "review":
            batch = Monthly(vault, metadata_path, db)
            if len(period.months) > 1:
                entry = batch.eligible.get(args.id)
                if not entry:
                    raise ValueError("Choose an eligible case.")
                label = entry["date"][:7]
                review = batch.annual if len(period.months) == 12 else batch.quarter
                if label not in period.months and not batch.excluded_in(args.id, period) and not any(
                        item["case_id"] == args.id for item in review(period.label)["portfolio"]["cases"]):
                    raise ValueError("Choose a case in this period.")
            return batch.review(label, args.id, args.revision, args.state, changes,
                                args.add_id, args.remove_id)
        return dict(status="ok", drafts=refresh(vault, metadata_path, db, [label],
                                               datetime.now().astimezone(), "local"))


def publication(vault, metadata_path, label, fmt, token=None, index=0):
    """Read-only viewer preview and downloads, always using fresh case and policy checks."""
    period = recap.Period.parse(label)
    with queue._database(vault) as db:
        if db is not None:
            db.execute("BEGIN")
        batch = Monthly(vault, metadata_path, db)
        view = recap_export.preview(batch, period, _private)
        if fmt == "preview":
            return dict(**view, visibility=batch.access.revision + batch.access.choices_version +
                        batch.access.cases_version)
        recap_export.check_preview(view, token)
        output = recap_export.render(view, fmt, index=index)
        batch.check()
    # Rendering can take time. A revocation or exclusion must also cancel an in-flight download.
    latest = publication(vault, metadata_path, label, "preview")
    recap_export.check_preview(latest, token)
    return output
