"""Local calendar for Rewind. Persist only the first opening date per year."""

from collections import Counter, defaultdict
from datetime import date
import re

from dashboard_groups import bucket, category
import recap_highlights
import recording_queue as queue
import visibility
import wrapped_stories


def state(vault, year, *, today=None):
    with queue._database(vault) as db:
        return edition(db, year, today or date.today())


def _dates(db):
    return opening_dates(visibility.get(db, "rewind_opened", {}))


def opening_dates(dates):
    if not isinstance(dates, dict):
        raise ValueError("Invalid Rewind history.")
    for year, stamp in dates.items():
        if not isinstance(stamp, str) or not re.fullmatch(r"[0-9]{4}", year):
            raise ValueError("Invalid Rewind history.")
        when = date.fromisoformat(stamp)
        if (not 1 <= int(year) <= when.year or stamp != when.isoformat()
                or when.month != 12 or when.day < 20):
            raise ValueError("Invalid Rewind history.")
    return dates


def edition(db, year, today):
    if not isinstance(year, str) or not re.fullmatch(r"[0-9]{4}", year) or year == "0000":
        raise ValueError("Select a calendar year.")
    try:
        dates = _dates(db)
    except ValueError:
        return dict(status="unavailable", year=year, opened_years=[])
    return calendar_state(year, today, dates)


def calendar_state(year, today, dates):
    """Shared opening window for independent journal and local agent editions."""
    start = date(max(int(year), today.year), 12, 20)
    opened = sorted((y for y, stamp in dates.items() if stamp <= today.isoformat()), reverse=True)
    return dict(year=year, today=today.isoformat(), through=year + "-12-20", opened_years=opened,
                available_on=start.isoformat(), days_left=max(0, (start - today).days),
                status="opened" if year in opened else "ready" if today >= start else "locked")


def remember(vault, year, revision):
    """Serialize simultaneous openings and recheck permissions before the receipt."""
    with queue.transaction(vault) as db:
        current = visibility.snapshot(db)
        current.check()
        if revision != current.revision + current.choices_version + current.cases_version:
            raise ValueError("Recap permissions changed.")
        today = date.today()
        status = edition(db, year, today)["status"]
        if status == "opened":
            return
        if status != "ready":
            raise ValueError("Rewind unavailable.")
        dates = _dates(db)
        dates[year] = today.isoformat()
        visibility.put(db, "rewind_opened", dates)


def _contents(eligible, entries, leaders, labels=None):
    """Count each eligible record once, without journal titles or identifiers."""
    chapters = {name: defaultdict(list) for name in leaders}
    labels = labels or {}
    for row in eligible:
        topic = bucket(row)
        if topic not in chapters:
            continue
        path = category(entries[row["source_id"]])
        parts = path[2:] if "/".join(path[:2]) == row["topic"] else []
        if "group_topic" in row:
            project = labels.get(row["topic"], {}).get("name") or row["topic"].removeprefix("Projects/")
            parts = [project, *parts]
        branch = " / ".join(parts)
        chapters[topic][branch].append(row["date"])
    return {topic: [
        dict(branch=key, records=len(dates), days=len(set(dates)), start=min(dates), end=max(dates))
        for key, dates in sorted(parts.items(), key=lambda item: (-len(item[1]), item[0].casefold(), item[0]))
    ] for topic, parts in chapters.items()}


def _leaders(days, counts):
    return sorted(days, key=lambda topic: (-days[topic], -counts[topic], topic.casefold(), topic))[:4]


def eligible_rows(report, rows):
    """Use the same cutoff and review exclusions for the invitation and playback."""
    year = report["period"]
    unavailable = {ref for case in report["portfolio"]["cases"] if case["review_state"] == "needs_review"
                   for ref in case["sources"]}
    for row in rows:
        if row.get("review_state") in ("excluded", "needs_review"):
            unavailable.update(row.get("sources", ()))
            unavailable.add(row["source_id"])
    eligible = [r for r in rows if year + "-01-01" <= r["date"] <= year + "-12-20"
                and r["source_id"] not in unavailable and r.get("kind") != "recap"
                and r.get("state") not in ("superseded", "rejected", "deferred")]
    return eligible, unavailable


def attach(report, rows, entries):
    """Separate the film, theme and highlights from the full calendar portfolio."""
    year = report["period"]
    eligible, unavailable = eligible_rows(report, rows)
    report["wrapped_stories"] = wrapped_stories.select(year, eligible, unavailable=unavailable)
    months = Counter(row["date"][:7] for row in eligible)
    # A late-December entry must not displace a highlight from the edition.
    groups = defaultdict(list)
    for r in eligible:
        groups[r["date"][:7]].append(r.copy())
    highlights = 0
    for group in groups.values():
        part = {"entries": group}
        recap_highlights.arrange(part, entries)
        highlights += part["highlight_count"]
    calendar = sorted({r["date"] for r in eligible})
    activity = defaultdict(set)
    for row in eligible:
        activity[bucket(row)].add(row["date"])
    counts = dict(Counter(bucket(row) for row in eligible))
    days = {k: len(v) for k, v in activity.items()}
    labels = report.get("topic_labels", {})
    leaders = _leaders(days, counts)
    report["rewind_counts"] = dict(period=year, active_days=len(calendar),
        calendar_days=calendar, project_days=days,
        month_counts={m: months[m] for m in report["month_counts"]},
        project_counts=counts, book_pages=_contents(eligible, entries, leaders, labels),
        highlight_count=highlights)
    # A late or excluded project's alias must not enter an earlier edition.
    visible = set(leaders)
    for story in report["wrapped_stories"]:
        visible.update(story["topics"][:4])
    if report.get("grouped"):
        report["rewind_counts"]["grouped"] = True
    if visible.intersection(labels):
        report["rewind_counts"]["topic_labels"] = {k: v for k, v in labels.items() if k in visible}


def personal_edition(report):
    """Project aggregate facts into the private player. Never pass rows or evidence IDs."""
    days = report["project_days"]
    counts = report["project_counts"]
    leaders = _leaders(days, counts)
    stories = []
    for fact in report["wrapped_stories"]:
        evidence = {key: fact[key] for key in (
            "month", "before", "after", "days", "shared", "gap", "count", "occurrences",
            "activity", "total") if key in fact}
        topics = fact["topics"][:4]
        dates = fact["dates"]
        if dates:
            evidence.update(start=dates[0], end=dates[-1])
        if fact["kind"] == "streak":
            evidence.update(active_days=days[topics[0]], record_count=counts[topics[0]])
        stories.append(dict(kind=fact["kind"], topics=topics, evidence=evidence))
    return dict(period=report["period"], topic_count=len(days), active_days=report["active_days"],
                record_count=sum(counts.values()), calendar_days=report["calendar_days"],
                leaders=[dict(topic=k, active_days=days[k], record_count=counts[k]) for k in leaders],
                book_pages=report.get("book_pages", {}),
                stories=stories, **{k: report[k] for k in ("grouped", "topic_labels") if k in report})
