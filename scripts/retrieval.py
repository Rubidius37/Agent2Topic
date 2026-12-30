"""Query matching and bounded, deterministic JSON pages. No workspace I/O."""

from decimal import Decimal, InvalidOperation
import json
import re


def serialize(value, compact):
    if compact:
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    return json.dumps(value, ensure_ascii=False, indent=2)


def clip(text, width, center=0):
    if len(text) <= width:
        return text
    if width < 2:
        return "…"[:width]
    start = min(max(0, center - width // 3), len(text) - width + 1)
    if not start:
        return text[:width - 1] + "…"
    if start + width - 1 == len(text):
        return "…" + text[start:]
    return "…" + text[start:start + width - 2] + "…"


def _fold(text):
    return "".join(text.casefold().split())


# Keep the sign, exponent and unit on one token. An ASCII boundary allows a
# Korean particle immediately after the unit while excluding partial numbers.
_UNIT = r"[A-Za-zµμΩΩ°%]+(?:[²³]|\^[+-]?[0-9]+)?"
_QUANTITY = re.compile(
    r"(?<![A-Za-z0-9_.+−±-])(?<![0-9],)"
    r"([+−-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+−-]?[0-9]+)?)"
    rf"\s*({_UNIT}(?:[/·]{_UNIT})*)(?![A-Za-z0-9_µμΩΩ°%²³^])"
)
_UNIT_ALIASES = str.maketrans({"µ": "u", "μ": "u", "Ω": "Ω"})


def _quantity_value(match):
    return Decimal(match[1].replace("−", "-")), match[2].translate(_UNIT_ALIASES)


class Query:
    """AND across words, optional OR within explicitly supplied alias groups."""

    def __init__(self, query, aliases=(), flexible=True, quantity=None):
        self.flexible = flexible
        self.quantity = None
        if quantity is not None:
            match = _QUANTITY.fullmatch(quantity.strip())
            if not match:
                raise ValueError("Use --quantity with a number and a case-sensitive unit, e.g. '200 ms'.")
            try:
                self.quantity = _quantity_value(match)
            except InvalidOperation as exc:
                raise ValueError("Invalid number for --quantity.") from exc
        groups = {}
        for spec in aliases or ():
            variants = {self.normalize(v) for v in spec.split("=")}
            if "" in variants or len(variants) < 2:
                raise ValueError("Use --alias word=alternative with distinct, nonempty terms.")
            for word in variants:
                groups.setdefault(word, set()).update(variants)
        words = [self.normalize(w) for w in (query or "").split()]
        self.terms = [sorted(groups.get(w, {w})) for w in dict.fromkeys(words)]
        self.phrase = self.normalize(query or "")

    def normalize(self, text):
        return _fold(text) if self.flexible else text.casefold()

    def _quantity_hit(self, text):
        for match in _QUANTITY.finditer(text):
            try:
                if _quantity_value(match) == self.quantity:
                    return match
            except InvalidOperation:
                continue
        return None

    def match(self, heading, categories, meta):
        if not self.terms and self.quantity is None:
            return 0, ""
        fields = [
            ("title", heading, 9),
            ("file", "\0".join(meta["files"]), 7),
            ("text", meta["search_text"], 4),
            ("metadata", "\0".join(meta[k] or "" for k in ("kind", "commit", "agent", "session")), 3),
            ("topic", "\0".join("/".join(cat) for cat in categories), 1),
        ]
        score, labels = 0, []
        missing = list(self.terms)
        need_quantity = self.quantity is not None
        for label, value, weight in fields:
            field = self.normalize(value) if missing else ""
            rest = [variants for variants in missing if not any(word in field for word in variants)]
            hits = len(missing) - len(rest)
            if need_quantity and self._quantity_hit(value):
                need_quantity = False
                hits += 1
            if hits:
                score += weight * hits
                if self.phrase and self.phrase in field:
                    score += weight
                labels.append(label)
            missing = rest
            if not missing and not need_quantity:
                return score, "+".join(labels)
        return None

    def excerpt(self, text, width):
        text = " ".join(text.split())
        if len(text) <= width:
            return text
        if self.quantity is not None:
            match = self._quantity_hit(text)
            if match:
                return clip(text, width, match.start())
        if not self.terms:
            return clip(text, width)
        folded = self.normalize(text)
        # Prefer an exact phrase, then the longest matched term.
        words = sorted({w for group in self.terms for w in group}, key=lambda w: (-len(w), w))
        for term in [self.phrase, *words]:
            pos = folded.find(term)
            if pos >= 0:
                for idx, char in enumerate(text):
                    pos -= len(self.normalize(char))
                    if pos < 0:
                        return clip(text, width, idx)
        return clip(text, width)


def _fit_field(payload, row, key, value, fits):
    row[key] = value
    if fits():
        return
    payload["budget_truncated"] = True
    low, high = 0, len(value)
    while low < high:
        mid = (low + high + 1) // 2
        row[key] = clip(value, mid)
        if fits():
            low = mid
        else:
            high = mid - 1
    row[key] = clip(value, low)


def pack_page(payload, key, rows, total, offset, budget, compact=False, *, require_details=False):
    """Consume only the requested rows. Never issue a non-advancing cursor."""
    def fits():
        return budget is None or len(serialize(payload, compact)) <= budget

    def cursor():
        count = len(payload[key])
        more = offset + count < total
        payload.update(returned_entries=count, has_more=more,
                       next_offset=offset + count if more else None)

    payload[key] = []
    payload.update(offset=offset, budget_truncated=False)
    cursor()
    if not fits():
        raise ValueError("Increase --max-chars or use --compact.")
    for raw in rows:
        row = dict(raw)
        payload[key].append(row)
        cursor()
        if row.get("truncated"):
            payload["budget_truncated"] = True
        if fits():
            continue
        payload["budget_truncated"] = True
        if len(payload[key]) > 1 and (compact or require_details):
            payload[key].pop()
            cursor()
            break
        if require_details:
            # A recap needs the ID, date, project and state even on a short page.
            row["truncated"] = True
            row["title"] = clip(raw["title"], 1)
            if not fits():
                raise ValueError("Increase --max-chars to fit the summary and one candidate.")
            _fit_field(payload, row, "title", raw["title"], fits)
            break
        fields = ("content", "summary", "hint")
        strings = {k: row[k] for k in fields if k in row}
        row.update({k: "" for k in strings})
        row["truncated"] = True
        if not fits():
            if len(payload[key]) > 1:
                payload[key].pop()
                cursor()
                break
            # Keep the pointer even when paths, file lists or a title do not fit.
            if "source_id" not in row:
                raise ValueError("Increase --max-chars for this topic path.")
            row.clear()
            row.update(source_id=raw["source_id"], title="", truncated=True)
            if not fits():
                raise ValueError("Increase --max-chars or use --compact.")
            _fit_field(payload, row, "title", raw["title"], fits)
            break
        for field, value in strings.items():
            _fit_field(payload, row, field, value, fits)
        break
    if payload["has_more"] and not payload[key]:
        raise ValueError("Increase --limit or --max-chars.")
    return payload


def add_review(payload, text, budget, compact):
    if text:
        _fit_field(payload, payload, "review_markdown", text,
                   lambda: budget is None or len(serialize(payload, compact)) <= budget)


def source_window(source_id, entry, text, budget, offset=None, around=None, compact=True):
    """Return an exact, resumable slice in Python character offsets, without markers added."""
    start = offset or 0
    result = dict(status="ok", source_id=source_id, source_path=entry["source_path"],
                  source_line=entry.get("source_line"), length=len(text))
    for field in ("state", "superseded_by", "supersedes"):
        if entry.get(field):
            result[field] = entry[field]
    if around is not None:
        match = re.search(re.escape(around), text, re.IGNORECASE) if around else None
        if not match:
            raise ValueError("Phrase not found in source. Try a shorter literal or omit --around.")
        result["hit"] = match.start()
        start = max(0, match.start() - min(120, budget // 6))
    if not 0 <= start <= len(text):
        raise ValueError("Offset outside source.")
    result["start"] = start
    low, high, best = start, min(len(text), start + budget), None
    while low <= high:
        end = (low + high) // 2
        more = end < len(text)
        page = dict(result, content=text[start:end], truncated=start > 0 or more,
                    next_offset=end if more else None)
        if len(serialize(page, compact)) <= budget:
            best = page
            low = end + 1
        else:
            high = end - 1
    if (best is None or (start < len(text) and not best["content"])
            or (around and start + len(best["content"]) < match.end())):
        raise ValueError("Increase --max-chars for this source or phrase.")
    return best
