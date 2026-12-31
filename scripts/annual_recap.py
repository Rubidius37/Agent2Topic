"""Local year-in-review. Source labels are references, never imports or awarded outcomes."""

from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal, localcontext
import re

from atomic_io import load_json_state
from collection_content import safe_reply
from dashboard_groups import bucket
import hierarchical_classifier as hc
import visibility as vis


def _read(path, year):
    notes = load_json_state(path, None)
    if notes is None:
        return dict(period=year, revision=0, sources=[], no_results={})
    if (not isinstance(notes, dict) or set(notes) != {"period", "revision", "sources", "no_results"}
            or notes["period"] != year
            or type(notes["revision"]) is not int or notes["revision"] < 1
            or not isinstance(notes["sources"], list) or not isinstance(notes["no_results"], dict)):
        raise ValueError("Invalid annual annotations. Check the private file.")
    return notes


def _references(batch, period, sources, *, editing=False):
    if not isinstance(sources, list):
        raise ValueError("Expected a list of dated references.")
    if not sources:
        return []
    tree = hc.parse_rules_from_markdown(batch.rules)
    if tree.errors:
        raise ValueError("Check classification rules before reviewing references.")
    result = []
    for item in sources:
        if (not isinstance(item, dict) or set(item) != {"date", "source", "topic"}
                or any(not isinstance(v, str) or not v.strip() for v in item.values())):
            raise ValueError("Supply only a date, a short source label and a scope topic.")
        day, title, topic = item["date"], item["source"], item["topic"]
        if (not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day) or not period.contains(day)
                or date.fromisoformat(day).isoformat() != day or len(title) > 120 or not safe_reply(title)
                or re.search(r"[/\\:@<>\x00-\x1f]", title)):
            raise ValueError("Use a date in the selected year and a plain work label without a path or URL.")
        path = tree.resolve_manual_path(topic.split("/"))
        # No implicit consent for material that did not come from an indexed session.
        allowed = (path and batch.access.in_recap_scope(None, [path], None)
                   and not batch.blocked_text({"source": title}) and day <= batch.through)
        if not allowed:
            if editing:
                raise ValueError("Choose a past or current date and a topic included in recaps.")
            continue
        source = dict(date=day, topic="/".join(path), source=title.strip())
        if source not in result:
            result.append(source)
    return sorted(result, key=lambda s: (s["date"], s["topic"], s["source"]))


def _review_digest(part, references):
    month = part["period"]
    evidence = part.get("evidence_digest", part["input_digest"])
    return vis.digest([evidence, [s for s in references if s["date"][:7] == month]])


def annotate(batch, period, path, changes, revision):
    old = _read(path, period.label)
    if old["revision"] != revision:
        raise ValueError("Annual annotations changed. Reopen before saving.")
    if not isinstance(changes, dict) or not changes or set(changes) - {"sources", "no_results"}:
        raise ValueError("Specify sources or no_results. Each supplied list replaces that field.")
    sources = old["sources"]
    if "sources" in changes:
        sources = _references(batch, period, changes["sources"], editing=True)
    empty = old["no_results"]
    if "no_results" in changes:
        months = changes["no_results"]
        if (not isinstance(months, list) or any(m not in period.months or m > batch.through[:7] for m in months)):
            raise ValueError("Use reviewed months from the selected year.")
        empty = {}
        catalog, excluded = batch.catalog()
        credited = {case["fields"].get("credit_period") for sid, case in catalog.items()
                    if case["review_state"] == "confirmed" and sid not in excluded}
        references = _references(batch, period, sources)
        for month in months:
            part = batch.prepare(month)[0]
            if month in credited or part["pending_in_scope"]:
                raise ValueError("Cannot mark a month with credited cases or pending work as empty.")
            empty[month] = _review_digest(part, references)
    batch.check()
    if old != _read(path, period.label):
        raise ValueError("Annual annotations changed. Reopen before saving.")
    return dict(period=period.label, revision=revision + 1, sources=sources, no_results=empty)


def _metrics(credited):
    """Only deliberately additive, comparable observations. No annual extrapolation."""
    groups = defaultdict(list)
    keys = ("metric", "unit", "baseline", "conditions", "sample_size", "exclusions")
    for item in credited:
        fields = item["fields"]
        if fields.get("aggregation") != "sum" or not all(fields.get(k, "").strip() for k in keys[:4]):
            continue
        if not all(re.fullmatch(r"[+-]?[0-9]{1,20}(?:\.[0-9]{1,12})?", fields.get(k, ""))
                   for k in ("before", "after")):
            continue
        key = tuple(fields.get(k, "").strip() for k in keys)
        if re.search(r"%|percent|백분율|퍼센트|ratio|비율|dB|등급|평균|average", " ".join(key[:2]), re.I):
            continue
        groups[key].append(item)
    totals = []
    with localcontext() as context:
        context.prec = 48
        for key, items in sorted(groups.items()):
            if len(items) < 2:
                continue
            values = {k: sum(Decimal(c["fields"][k]) for c in items) for k in ("before", "after")}
            totals.append(dict(zip(keys, key), before=format(values["before"], "f"),
                               after=format(values["after"], "f"),
                               case_ids=[case["case_id"] for case in items]))
    return totals


def select_details(year, rows, project, sid, all_rows):
    if project or sid:
        ids = {row["case_id"] for row in rows}
        refs = {ref for row in rows for ref in row["sources"]}
        year["statements"] = [s for s in year["statements"] if s["case_id"] in ids]
        year["representative_ids"] = [case_id for case_id in year["representative_ids"] if case_id in ids]
        year["metrics"] = _metrics([r for r in rows if r["credited_here"]])
        year["corrections"] = [c for c in year["corrections"] if c["superseded_by"] in refs]
        year["manual_sources"] = [s for s in year["manual_sources"]
                                  if not sid and "/".join(s["topic"].split("/")[:2]) == project]
    if not all_rows:
        # A whole year of evidence can dwarf the three-case CLI preview.
        for key in ("statements", "manual_sources", "corrections"):
            if len(year[key]) > 3:
                year.setdefault("more", {})[key] = len(year[key]) - 3
                year[key] = year[key][:3]


def _representatives(cases, counts):
    """Prefer credited work. Cover distinct groups or projects before repeating one."""
    eligible = (c for c in cases if c["review_state"] not in ("needs_review", "excluded"))
    ranked = sorted(eligible, key=lambda c: (not c["credited_here"], -counts.get(bucket(c), 0)))
    selected, seen = [], set()
    for item in ranked:
        if bucket(item) not in seen:
            seen.add(bucket(item))
            selected.append(item["case_id"])
            if len(selected) == 3:
                return selected
    return (selected + [item["case_id"] for item in ranked if item["case_id"] not in selected])[:3]


def summarize(batch, period, report, parts, path):
    notes = _read(path, period.label)
    references = _references(batch, period, notes["sources"])
    portfolio = report["portfolio"]
    cases = portfolio["cases"]
    credited = [c for c in cases if c["credited_here"]]
    by_credit = Counter(c["credit_period"] for c in credited)
    by_reference = Counter(s["date"][:7] for s in references)
    _, excluded = batch.catalog()
    corrections = [link for part in parts for link in part.get("corrections", [])
                   if link["superseded_by"] not in excluded]
    flow = []
    for part in parts:
        month, count = part["period"], part["record_count"]
        if month > batch.through[:7]:
            status = "future"
        elif part["pending_in_scope"]:
            status = "pending"
        elif by_credit[month]:
            status = "credited"
        elif notes["no_results"].get(month) == _review_digest(part, references):
            status = "no_results"
        elif count or by_reference[month]:
            status = "unreviewed"
        else:
            status = "unknown"
        flow.append(dict(month=month, status=status, records=count, credited=by_credit[month],
                         manual_sources=by_reference[month]))
    active = [m for m in flow if m["records"]]
    first = active[0] if active else None
    last = active[-1] if active else None
    if len(active) >= 2:
        delta = last["records"] - first["records"]
        direction = "늘었음" if delta > 0 else "줄었음"
        change = (f'{int(last["month"][-2:])}월 기록은 {last["records"]:,}건으로 '
                  f'첫 기록 월인 {int(first["month"][-2:])}월보다 {abs(delta):,}건 {direction}.' if delta else
                  f'첫 기록 월과 마지막 기록 월의 기록 수가 각각 {first["records"]:,}건으로 같음.')
    elif active:
        change = f'{int(first["month"][-2:])}월에만 기록 {first["records"]:,}건이 확인됨.'
    else:
        change = "선택한 범위에 확인 가능한 일지 기록이 없음."
    # Carry only explicit, confirmed statements. Keep their evidence discoverable by case ID.
    statements = []
    for item in credited:
        fields = item["fields"]
        statements.append(dict(case_id=item["case_id"], topic=item["topic"],
                               turning_point=fields.get("turning_point") or None,
                               decision=fields.get("decision") or None,
                               career_statement=fields.get("career_statement") or fields["outcome"],
                               role=fields["my_role"], sources=item["sources"]))
        if "group_topic" in item:
            statements[-1]["group_topic"] = item["group_topic"]
    top = sorted(report["project_counts"].items(), key=lambda pair: (-pair[1], pair[0]))
    return dict(year=period.label, change=change, months=flow,
                top_projects=[dict(topic=t, candidates=n) for t, n in top[:5]],
                recorded_months=len(active), no_result_months=sum(m["status"] == "no_results" for m in flow),
                unknown_months=[m["month"] for m in flow if m["status"] == "unknown"],
                annotations_revision=notes["revision"], manual_sources=references,
                manual_source_count=len(references), evidence_count=portfolio["evidence_count"] + len(references),
                credited_count=len(credited), statements=statements, metrics=_metrics(credited),
                corrections=corrections, representative_ids=_representatives(cases, report["project_counts"]),
                card=dict(records=report["record_count"], credited=len(credited), projects=report["project_count"],
                          active_months=len(active)))
