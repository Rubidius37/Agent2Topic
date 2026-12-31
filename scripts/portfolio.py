"""Build private quarterly and annual proposals from the current, permission-checked journal.

Case identity is explicit. Neither a similar title nor a shared file/commit merges work.
The generated document is structured text, never executable markup or a public export.
"""

from collections import Counter
from itertools import chain

from dashboard_groups import bucket
import recap


SECTIONS = ("problem", "constraints", "decision", "action", "my_role", "team_role", "ai_role",
            "metric", "before", "after", "unit", "baseline", "conditions", "sample_size", "exclusions", "aggregation",
            "outcome", "limitations", "verification", "evidence", "turning_point", "career_statement")
FOCUS = {"general": (), "engineering": ("problem", "constraints", "decision", "action"),
         "validation": ("conditions", "baseline", "before", "after", "unit", "sample_size", "verification")}
PRIORITY = ("needs_review", "verification_changed", "updated", "new", "candidate")


def quarter(day):
    return day[:4] + "-Q" + str((int(day[5:7]) - 1) // 3 + 1)


def document(item, focus="general"):
    fields = item["fields"]
    keys = dict.fromkeys((*FOCUS[focus], *SECTIONS))
    return [{"section": k, "text": fields[k]} for k in keys if fields.get(k)]


def _prior(case):
    return next((v for v in reversed(case.get("history", []))
                 if v["review_state"] == "confirmed"), None)


def in_period(batch, case, period):
    """Use the same dates for regular cases and explicit requests to restore exclusions."""
    credit = case["fields"].get("credit_period")
    verified = case["fields"].get("verified_on")
    return (any(period.contains(batch.eligible[ref]["date"]) for ref in case["sources"])
            or bool(credit and credit <= batch.through[:7] and period.contains(credit))
            or bool(verified and verified <= batch.through and period.contains(verified)))


def _case(batch, case, period):
    if not in_period(batch, case, period):
        return None
    label = period.label
    annual = len(period.months) == 12

    def covers(q):
        return q is not None and (q[:4] == label if annual else q == label)

    sid, fields = case["case_id"], case["fields"]
    entry = batch.eligible[sid]
    origin = quarter(entry["date"])
    credit = fields.get("credit_period")
    credited = quarter(credit) if credit and credit <= batch.through[:7] else None
    dates = {ref: batch.eligible[ref]["date"] for ref in case["sources"]}
    additions = [ref for ref, day in dates.items() if period.contains(day) and ref != sid]
    verified = fields.get("verified_on")
    verified_in = quarter(verified) if verified and verified <= batch.through else None
    prior = _prior(case)
    verification_changed = bool(prior and fields.get("verification") != prior["fields"].get("verification"))
    changed = batch.inspect_case(case)
    status = "needs_review" if changed else case["review_state"]
    if changed:
        change = "needs_review"
    elif verification_changed and covers(verified_in or quarter(max(dates.values()))):
        change = "verification_changed"
    elif covers(origin) and (not credited or covers(credited)) and not prior:
        change = "new"
    else:
        change = "updated"
    # Comparison never promotes a proposed or changed sentence to a confirmed result.
    previous = {}
    if prior and prior["sources"].keys() <= dates.keys() and not batch.blocked_text(prior["fields"]):
        previous = prior["fields"]
    new_refs = [ref for ref in additions if not prior or ref not in prior["sources"]]
    visible = {k: v for k, v in fields.items() if not k.startswith("public_")}
    item = dict(case_id=sid, source_id=sid, topic="/".join(entry["primary_category"][:2]),
                title=entry["source_heading"], revision=case["revision"], review_state=status,
                origin_period=origin, credit_period=credit, credit_quarter=credited,
                credited_here=status == "confirmed" and covers(credited),
                verification_period=verified_in, verification_changed=verification_changed,
                change=change, sources=list(dates), source_dates=dates, added_sources=additions,
                changed_sources=changed, fields=visible, previous_outcome=previous.get("outcome"),
                confirmed_outcome=fields.get("outcome") if status == "confirmed" else None,
                previous_verification=previous.get("verification"), new_evidence=new_refs,
                suggestion="check_evidence" if changed else "review_additions" if new_refs and status != "confirmed" else
                           "set_credit" if not credit else "review_case" if status != "confirmed" else None)
    item["document"] = document(item)
    return item


def build(batch, period, rows):
    catalog, excluded = batch.catalog()
    items = []
    used = set()
    # Older files can predate the one-owner check. Flag overlaps instead of awarding double credit.
    owners = Counter(ref for sid, case in catalog.items() if sid not in excluded for ref in case["sources"])
    for sid, case in catalog.items():
        if sid in excluded:
            continue
        used.update(case["sources"])
        item = _case(batch, case, period)
        if not item:
            continue
        if any(owners[ref] > 1 for ref in case["sources"]):
            item.update(change="needs_review", review_state="needs_review", credited_here=False,
                        confirmed_outcome=None, suggestion="check_evidence", overlapping_evidence=True)
        items.append(item)
    for r in rows:
        sid = r["source_id"]
        if sid in used or not r.get("selection_reasons"):
            continue
        items.append(dict(case_id=sid, source_id=sid, topic=r["topic"], title=r["title"],
                          revision=0, review_state="candidate", origin_period=quarter(r["date"]), credit_period=None,
                          credit_quarter=None, credited_here=False, change="candidate", sources=[sid],
                          source_dates={sid: r["date"]}, added_sources=[], changed_sources=[],
                          fields={}, confirmed_outcome=None, suggestion="review_case", document=[]))
    items.sort(key=lambda item: (item["review_state"] not in ("confirmed", "needs_review") and
                                 not item.get("previous_outcome"), PRIORITY.index(item["change"]),
                                 item["topic"], item["case_id"]))
    summary = dict(case_count=len(items), evidence_count=len({ref for i in items for ref in i["sources"]}),
                   confirmed_count=sum(i["review_state"] == "confirmed" for i in items),
                   credited_count=sum(i["credited_here"] for i in items),
                   unassigned_count=sum(i["review_state"] == "confirmed" and not i["credit_period"] for i in items),
                   changes={key: sum(i["change"] == key for i in items) for key in PRIORITY})
    return dict(**summary, cases=items)


def preview(batch, period):
    """Longer periods work without any saved monthly drafts or monthly scheduling."""
    parts = [batch.prepare(m)[0] for m in period.months]
    rows = [r for part in reversed(parts) for r in part["entries"]]
    totals = {key: sum(p[key] for p in parts) for key in
              ("record_count", "candidate_count", "highlight_count", "confirmed_cases", "active_days")}
    counts = Counter(bucket(r) for r in rows)
    pending = recap.pending_count(batch.pending, period, (), batch.access, batch.entries, through=batch.through)
    result = dict(status="ok", period=period.label, entries=rows, **totals,
                  month_counts={p["period"]: p["record_count"] for p in parts},
                  project_counts=dict(counts), project_count=len(counts), pending_in_scope=pending,
                  portfolio=build(batch, period, rows))
    # A saved case may originate outside this period. Use its own primary source,
    # not the date or group of a later verification or linked piece of evidence.
    batch.grouping.apply(result, chain(rows, result["portfolio"]["cases"]), batch.entries)
    return result, parts
