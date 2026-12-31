"""Deterministic monthly selections from eligible rows, never a claim of personal impact."""

from collections import defaultdict
import re
from unicodedata import normalize

from dashboard_groups import bucket


# Only metadata signals are exposed. A linked file or commit is not validation.
KINDS = {
    "release": "release", "deployment": "release",
    "feature": "delivery", "implementation": "delivery", "bugfix": "delivery",
    "verification": "verification", "validation": "verification", "result": "verification",
    "experiment": "experiment", "measurement": "experiment",
    "decision": "decision", "finding": "decision",
    "refactor": "change", "report": "change", "documentation": "change", "change": "change",
}
WEIGHTS = {"release": 7, "delivery": 6, "verification": 6, "experiment": 4, "decision": 4, "change": 3}
DELIVERY = re.compile(
    r"해결|배포(?!\s*전)|릴리[스즈]|구현|개선|원인 규명|오류 수정|"
    r"\b(?:released|shipped|implemented|resolved|reduced|fixed|deployed)\b", re.I)
CHECKS = re.compile(r"검증(?!\s*(?:범위|계획))|재현|통과|교차 확인|합격 근거|"
                    r"\b(?:verified|validated|passed|reproduced)\b", re.I)
PRELIMINARY = re.compile(
    r"계획|진행\s*중|예정|예약|인수인계|인계용|중간\s*점검|미완료|미검증|미해결|보류|"
    r"\b(?:plan(?:ned|ning)?|roadmap|handoff|pending|wip|in progress|unverified|incomplete|unresolved)\b", re.I)
RESULT_LABEL = re.compile(
    r"^(?:결과|검증|성과|측정|실험 결과|확인 결과|검증 결과|측정 결과|results?|outcome|validation|verification)$", re.I)


def evidence_line(text):
    """Prefer a result bullet in structured journals. Skip standalone section names."""
    fallback = ""
    in_result = False
    for line in text.splitlines():
        line = re.sub(r"^[-*+]\s+", "", line.strip())
        label = re.match(r"^\*\*([^*]{1,48})\*\*\s*:?\s*(.*)$", line)
        if label:
            name, rest = label.groups()
            if not rest or name.endswith(":") or RESULT_LABEL.fullmatch(name):
                in_result = bool(RESULT_LABEL.fullmatch(name.rstrip(":").strip()))
                line = rest
        if not line:
            continue
        if in_result:
            return line, True
        fallback = fallback or line
    return fallback, False


def _signals(row, entry):
    reasons = []
    reviewed = row["review_state"]
    kind = (row.get("kind") or "").casefold()
    title = row["title"]
    if reviewed == "confirmed":
        return 100, ["confirmed"]
    if reviewed in ("needs_review", "excluded"):
        return 0, []
    score = 0
    if reviewed == "draft" and row["fields"].get("outcome", "").strip():
        reasons.append("authored")
        score += 30
    if row["state"] == "completed":
        reasons.append("completed")
        score += 15
    if not score and (kind in {"plan", "progress", "checkpoint", "handoff"} or PRELIMINARY.search(title)):
        return 0, []
    category = KINDS.get(kind)
    if category:
        reasons.append(category)
        score += WEIGHTS[category]
    if DELIVERY.search(title):
        reasons.append("delivery_title")
        score += 2
    if CHECKS.search(title):
        reasons.append("check_title")
        score += 4
    # Older notes may have no kind or state, but a labeled result section.
    if not score and evidence_line(str(entry.get("search_text") or "")[:2048])[1]:
        reasons.append("result_section")
        score += 3
    if not score:
        return 0, []
    if re.fullmatch("[a-f0-9]{7,64}", str(entry.get("commit") or ""), re.I):
        reasons.append("commit")
        score += 2
    if entry.get("files"):
        reasons.append("files")
        score += 1
    return score, reasons


def _select(rows, entries, linked):
    ranked = []
    for row in rows:
        sid = row["source_id"]
        if sid in linked and row["review_state"] == "candidate":
            continue
        entry = entries[sid]
        score, reasons = _signals(row, entry)
        if score:
            # Projects with the same subtopic are distinct evidence within a shared group.
            topic = tuple(entry["primary_category"][0 if "group_topic" in row else 2:])
            title = " ".join(normalize("NFKC", row["title"]).casefold().split())
            ranked.append((score, reasons, topic, title, row))

    # Equal titles and overlapping case evidence share one spotlight only.
    # Independent work on the same commit stays eligible.
    selected, topics, titles, sources = [], set(), set(), set()
    while ranked and len(selected) < 3:
        def priority(item):
            score, _, topic, _, row = item
            # Preserve explicit confirmations above topic diversity.
            return (row["review_state"] == "confirmed", score - 6 * (topic in topics),
                    row["date"], row["source_id"])

        best = max(ranked, key=priority)
        _, reasons, topic, title, row = best
        row["selection_reasons"] = reasons
        selected.append(row)
        topics.add(topic)
        titles.add(title)
        sources.update(row.get("sources", [row["source_id"]]))
        ranked = [item for item in ranked if item[3] not in titles
                  and sources.isdisjoint(item[4].get("sources", [item[4]["source_id"]]))]
    return selected


def arrange(result, entries, linked=()):
    """Keep every eligible row alongside the shortlist for its current group or project."""
    groups = defaultdict(list)
    linked = set(linked)
    for row in result["entries"]:
        row.pop("selection_reasons", None)
        groups[bucket(row)].append(row)
        linked.update(set(row.get("sources", ())) - {row["source_id"]})
    order = sorted(groups, key=lambda name: (-len(groups[name]), name.casefold(), name))
    picks = [_select(groups[name], entries, linked) for name in order]
    # Round-robin across projects so a short CLI page covers several projects.
    highlights = [group[i] for i in range(3) for group in picks if i < len(group)]
    result.update(project_counts={name: len(groups[name]) for name in order},
                  project_count=len(order), highlight_count=len(highlights),
                  entries=highlights + [r for r in result["entries"] if "selection_reasons" not in r])
