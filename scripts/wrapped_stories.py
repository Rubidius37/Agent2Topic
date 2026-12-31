"""Private annual Wrapped. Resolve one fact per question from eligible, unpaged rows.

No journal text, wall clock, file access or scoring of personal achievements.
Ordering is part of the story format. Only the viewer resolves sample IDs to titles.
"""

from collections import Counter, defaultdict
from datetime import date
from itertools import combinations, groupby


# Only controlled event types with a label in both renderers may become a signature.
ACTIVITIES = ("experiment", "measurement", "feature", "bugfix", "decision", "release", "review")


def select(year, rows, *, unavailable=()):
    """Use the full, policy-filtered year, before paging or portfolio shortlisting."""
    blocked = set(unavailable)
    for row in rows:
        if row.get("review_state") in ("needs_review", "excluded"):
            blocked.update(row.get("sources", ()))
            blocked.add(row["source_id"])

    days = defaultdict(dict)  # topic -> date -> a stable example, not a count
    calendar = defaultdict(dict)
    monthly = defaultdict(Counter)
    kinds = defaultdict(dict)
    counts = Counter()
    seen = set()
    for row in sorted(rows, key=lambda r: (r["date"], r["source_id"])):
        sid, topic = row["source_id"], row.get("group_topic", row["topic"])
        if sid in seen or sid in blocked or row["date"][:4] != year:
            continue
        if row.get("kind") == "recap" or row.get("state") in ("superseded", "rejected", "deferred"):
            continue
        seen.add(sid)
        day = date.fromisoformat(row["date"])
        days[topic].setdefault(day, sid)
        calendar[day].setdefault(topic, sid)
        monthly[day.month][topic] += 1
        counts[topic] += 1
        if row.get("kind") in ACTIVITIES:
            kinds[row["kind"]].setdefault(day, sid)

    if not calendar:
        return []
    # Pick the strongest observation in each family. Ties retain the first
    # chronological example in the stable input order, then the first source ID.
    best = {}

    def offer(kind, rank, topics, dates, examples, **facts):
        if kind not in best or rank > best[kind][0]:
            best[kind] = rank, dict(kind=kind, topics=list(topics),
                                    dates=[d.isoformat() for d in dates],
                                    examples=list(dict.fromkeys(examples)), **facts)

    first_day = min(calendar)
    for topic, samples in days.items():
        dates = list(samples)
        for _, run in groupby(enumerate(dates), lambda pair: pair[1].toordinal() - pair[0]):
            streak = [d for _, d in run]
            if len(streak) >= 3:
                start, end = streak[0], streak[-1]
                offer("streak", len(streak), [topic], [start, end],
                      [samples[start], samples[end]], days=len(streak))
        for start, end in zip(dates, dates[1:]):
            gap = (end - start).days - 1
            if gap >= 14:
                offer("return", gap, [topic], [start, end], [samples[start], samples[end]], gap=gap)
        # First appearance *within this year*. Never infer the project's creation date.
        if len(dates) >= 2 and counts[topic] >= 3 and (dates[0] - first_day).days >= 14:
            offer("debut", (dates[0], len(dates)), [topic], [dates[0], dates[-1]],
                  [samples[dates[0]], samples[dates[-1]]], days=len(dates), count=counts[topic])

    # A switch requires neighboring calendar months and two unambiguous leaders.
    leaders = {}
    for month, by_topic in monthly.items():
        top = by_topic.most_common(2)
        if len(top) == 2 and top[0][1] >= 3 and top[0][1] > top[1][1]:
            leaders[month] = top[0][0]
    for month, new in leaders.items():
        old = leaders.get(month - 1)
        if not old or old == new:
            continue
        left, right = monthly[month - 1], monthly[month]
        if not left[new] or not right[old]:
            continue
        swing = ((left[old] - left[new]) / left.total() + (right[new] - right[old]) / right.total())
        samples = [next(sid for day, sid in days[t].items() if day.month == m)
                   for m in (month - 1, month) for t in (old, new)]
        offer("overtake", swing, [old, new], [], samples, month=month,
              before=[left[old], left[new]], after=[right[old], right[new]])

    # At most 366 bits per topic. No all-pairs table or cross-product of records.
    masks = {t: sum(1 << (d.toordinal() - first_day.toordinal()) for d in ds)
             for t, ds in days.items() if len(ds) >= 5}
    for a, b in combinations(masks, 2):
        small, large = sorted((a, b), key=lambda t: (len(days[t]), t))
        overlap = masks[small] & masks[large]
        shared, total = overlap.bit_count(), len(days[small])
        if shared < 5 or 5 * shared < 3 * total:
            continue
        sample = date.fromordinal(first_day.toordinal() + overlap.bit_length() - 1)
        offer("duet", (shared, shared / total), [small, large], [sample],
              [days[small][sample], days[large][sample]], shared=shared, days=total)

    peak = max(map(len, calendar.values()))
    if peak >= 4:
        peaks = [d for d, items in calendar.items() if len(items) == peak]
        sample = peaks[-1]
        topics = sorted(calendar[sample])[:4]
        offer("crossroads", peak, topics, [sample], [calendar[sample][t] for t in topics],
              count=peak, occurrences=len(peaks))

    ordered = sorted(kinds, key=lambda k: -len(kinds[k]))
    if ordered:
        activity = ordered[0]
        samples = kinds[activity]
        n = len(samples)
        if n >= 5 and n * 3 >= len(calendar) and (len(ordered) == 1 or n > len(kinds[ordered[1]])):
            offer("signature", n, [], [min(samples), max(samples)],
                  [samples[min(samples)], samples[max(samples)]],
                  activity=activity, days=n, total=len(calendar))

    order = ("streak", "overtake", "duet", "signature", "crossroads", "return", "debut")
    return [best[k][1] for k in order if k in best]
