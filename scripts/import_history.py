"""Local history -> reviewed, attributed activity summaries. No transcript storage."""

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, datetime
import json
import os
from pathlib import Path
import re
import sqlite3
import time

import agent_cli as cli
import agent_rewind as native
import collection_policy as policy
from collection_content import collection_entry, eligible_prompt, safe_reply
from dashboard_start import _component, _local
import hierarchical_classifier as hc
from import_common import byte_lines
import import_databases
import import_files
import import_terminals
import privacy_cleanup
from process_lock import VaultProcessLock, get_vault_lock_path
import recording_queue as queue
from review_ops import resolve_ui_language
import visibility as vis


READERS = {name: module for module in (import_databases, import_files, import_terminals)
           for name in module.AGENTS}
AGENTS = (*native.SOURCES, *READERS)
# Only vocabulary from this list, existing rules or a checked project label may
# appear in a summary. A prompt is evidence of an activity, not its result.
ACTIONS = {
    "Documentation": r"\b(?:docs?|document\w*|report|readme|slides?)\b|보고서|문서|발표|가이드",
    "Debugging": r"\b(?:debug\w*|fix\w*|bugs?|errors?|patch|crash\w*)\b|디버깅|오류|버그|고쳐|에러|실패",
    "Testing": r"\b(?:tests?|verify|validate|benchmark|qa)\b|테스트|검증|시험|벤치마크",
    "Measurement": r"\b(?:measure\w*|calibrat\w*|simulate|simulation)\b|측정|시뮬레이션|해석",
    "Review": r"\b(?:review|audit|inspect)\b|리뷰|검토|점검",
    "Refactoring": r"\b(?:refactor\w*|migrate|migration|cleanup)\b|리팩터링|마이그레이션",
    "Release": r"\b(?:deploy|publish|release|commit|push|build)\b|배포|릴리즈|커밋|푸시|빌드",
    "Analysis": r"\b(?:analy[sz]e|analysis|research)\b|분석|조사|연구",
    "Implementation": r"\b(?:implement|update|change|add|create|remove)\b|구현|수정|기능|변경|추가",
    "Planning": r"\b(?:plan|design|architecture)\b|기획|계획|설계",
}
SIGNALS = {
    "Dashboard": r"\bdashboard\b|대시보드", "UI": r"\b(?:ui|ux|layout|css)\b|화면|디자인",
    "API": r"\bapi\b", "CLI": r"\bcli\b", "Parser": r"\bparser\b|파서",
    "Search": r"\bsearch\b|검색", "Database": r"\b(?:sql\w*|databases?)\b|데이터베이스",
    "Performance": r"\b(?:speed|performance|optimi[sz]\w*)\b|성능|최적화",
    "Modeling": r"\bmodel(?:ing|ling)?\b|모델링|모델", "Export": r"\bexport\b|내보내기",
    "Import": r"\bimport\b|가져오기", "Automation": r"\bautomat\w*\b|자동화",
    "Installation": r"\binstall\w*\b|설치", "Regression": r"\bregression\b|회귀",
    "Visualization": r"\b(?:plot|chart|graph)\b|그래프|시각화",
}
PERSONAL = {"Travel": r"여행|\btravel\b", "Interests": r"취미|\bhobb(?:y|ies)\b",
            "Daily Life": r"가족|생일|점심|저녁|\b(?:family|birthday|lunch|dinner)\b"}


KOREAN = {
    "Documentation": "문서 작성", "Debugging": "오류 수정", "Testing": "테스트",
    "Measurement": "측정·해석", "Review": "검토", "Refactoring": "리팩터링",
    "Release": "빌드·배포", "Analysis": "분석", "Implementation": "구현", "Planning": "설계",
    "Dashboard": "대시보드", "Parser": "파서", "Search": "검색", "Database": "데이터베이스",
    "Performance": "성능", "Modeling": "모델링", "Export": "내보내기", "Import": "가져오기",
    "Automation": "자동화", "Installation": "설치", "Regression": "회귀", "Visualization": "시각화",
    "Travel": "여행", "Interests": "관심사", "Daily Life": "일상", "Conversation": "대화",
    "Development": "개발",
}


def _matches(patterns, prompt):
    return [key for key, pattern in patterns.items() if re.search(pattern, prompt, re.I)]


def _local_time(value):
    if isinstance(value, str) and re.fullmatch(r"\d{10,19}(?:\.\d+)?", value):
        value = float(value)
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if not 0 < value < 1e20:
            raise ValueError()
        while value >= 1e11:
            value /= 1000
        when = datetime.fromtimestamp(value)
    elif isinstance(value, str) and len(value) <= 64:
        when = datetime.fromisoformat(value.removesuffix("Z") + ("+00:00" if value.endswith("Z") else ""))
    else:
        raise ValueError()
    day = when.astimezone().date()
    if day.year < 2000 or day > date.today():
        raise ValueError()
    return day.isoformat(), when.astimezone().strftime("%H:%M")


def _native_events(session, warn):
    path = session.source
    if native._linked(path) or not path.is_file():
        raise ValueError()
    with native._stream(path) as stream:
        def objects():
            for line in byte_lines(stream):
                if line.strip():
                    row = json.loads(line)
                    if isinstance(row, dict):
                        yield row
        if session.agent == "codex":
            header = native._read_header(stream, path)
            pairs = native.codex_prompts(byte_lines(stream))
        elif session.agent == "claude":
            rows = objects()
            header, first = native._claude_start(rows, path)
            pairs = native.claude_prompts(first, rows)
        else:
            header = native._gemini_start(stream, path)
            if path.suffix == ".json" and path.stat().st_size > 16 << 20:
                warn("unsupported")
                return
            pairs = native.gemini_prompts(stream, header, lines=objects())
        if (not header or header.day != session.day or header.folder != session.folder
                or not set(header.refs).issubset(session.refs)):
            raise ValueError()
        for event, prompt in pairs:
            yield event.get("timestamp"), prompt


def _keys(folder):
    # Metadata is untrusted. Never stat project paths from a transcript.
    if not folder:
        return []
    path = Path(os.path.normpath(folder))
    if not path.is_absolute():
        return []
    return [policy.key(os.path.normcase(str(part))) for part in (path, *path.parents)]


def _label(folder):
    name = native._label(folder)
    if (name and _component(name) and re.fullmatch(r"[\w .+&()#-]{1,60}", name)
            and any(c.isalnum() for c in name) and not hc.is_category_header([name])
            and name.casefold() not in {"desktop", "downloads", "documents", "users", "home", "tmp"}):
        return name
    return "Unassigned"


def fixed_mode(root, state):
    if state.config:
        return state.config["mode"]
    if (any((p / "Classification_Rules.md").exists() for p in root.parents)
            or root.exists() and any(p.name != "scripts" for p in root.iterdir())
            or (root / "scripts").exists() and any(
                p.name != ".runtime" for p in (root / "scripts").iterdir())):
        return "work"
    return None


def _rules(root, mode):
    path = root / "Classification_Rules.md"
    if _local(path, directory=False):
        return path.read_bytes().decode("utf-8")
    return cli.DEFAULT_RULES_TEMPLATE + (cli.PERSONAL_RULES if mode == "personal" else "")


def _snapshot(db, root, mode):
    state = vis.snapshot(db)
    state.check()
    if (mode not in ("work", "personal") or fixed_mode(root, state) not in (None, mode)
            or state.pause_all or state.config.get("paused")):
        raise ValueError("Check the journal mode and recording policy.")
    raw = _rules(root, mode)
    marker = vis.digest([str(root), mode, state.config, state.revision, state.choices_version,
                         sorted(state.choices.items()), sorted(state.origins), raw,
                         vis.get(db, "policy_version", 0)])
    return state, raw, marker


def _fingerprint(agent, paths, owner):
    """Only stat previously discovered files. Never access a transcript's project paths."""
    stamps = []
    try:
        for p in sorted(set(paths)):
            if native._linked(p) or not p.is_file():
                return None
            if p.suffix in (".db", ".sqlite3", ".vscdb"):
                # Immutable SQLite reads can't account for outstanding writes.
                if any(os.path.lexists(str(p) + ext) for ext in ("-wal", "-journal")):
                    return None
            st = p.stat()
            stamps.append((os.fsencode(p).hex(), st.st_dev, st.st_ino, st.st_ctime_ns, st.st_mtime_ns, st.st_size))
    except (OSError, ValueError):
        return None
    if stamps:
        return vis.digest([agent, owner, stamps]), len(stamps), sum(row[-1] for row in stamps)


@dataclass
class Summary:
    receipt: str
    agent: str
    day: str
    path: tuple
    session: str
    projects: list
    tags: set
    times: set

    def request(self, language):
        ko = language == "ko"
        def label(tag):
            return KOREAN.get(tag, tag) if ko else tag

        tags = ", ".join(label(t) for t in sorted(self.tags))
        start, end = min(self.times), max(self.times)
        span = start if start == end else f"{start} – {end}"
        more = sorted(self.tags - {self.path[-1]})
        title = " · ".join([label(self.path[-1]), *(label(t) for t in more[:3]), self.agent, start])
        if ko:
            body = (f"**가져온 활동** · {self.day} · {span} (현지 시각)\n\n"
                    f"- 요청에서 확인한 주제는 {tags}임.\n- 작업 완료 여부는 확인되지 않음.")
        else:
            body = (f"**Imported activity** · {self.day} · {span} (local)\n\n"
                    f"- Request topics include {tags}.\n- Completion has not been verified.")
        return dict(raw_category_path="/".join(self.path), title=title, content=body,
                    log_file=f"{self.day[:7]}/{self.day}.md", date_str=self.day, kind="activity",
                    auto_create_rule=False, escape_headings=True, merge_same_topic=True, files=None,
                    agent=self.agent, session=None, state=None, supersedes=None, commit=None)


class Plan:
    """In-memory plan retains labels and opaque references, never raw messages."""
    def __init__(self, root, mode, year=None):
        self.root = Path(root).absolute()
        _check_paths(self.root)
        self.language = resolve_ui_language()
        self.year = year
        if year is not None and (type(year) is not int or not 2000 <= year <= date.today().year):
            raise ValueError("Use a year from 2000 through the current year.")
        with queue._database(self.root) as db:
            state, raw, self.marker = _snapshot(db, self.root, mode)
            # Unrelated hook submissions change origins but not the read policy.
            # Consent still uses the full marker when the user confirms a plan.
            self.permissions = vis.digest([str(self.root), mode, state.config, state.revision,
                                           state.choices_version, sorted(state.choices.items()),
                                           vis.get(db, "policy_version", 0)])
            self.seen = set()
            self.erased = set()
            if policy._table(db, "history_imports"):
                for key, sid in db.execute("SELECT receipt, source_id FROM history_imports"):
                    self.seen.add(key)
                    if sid is None:
                        self.erased.add(key)
        self.mode = mode
        self.config = state.config
        self.rules = raw
        self.tree = hc.parse_rule_lines(raw.splitlines())
        if self.tree.errors:
            raise ValueError("Check your classification rules before importing.")
        self.topics = {vis.topic_keys(path)[-1]: path for path in self.tree.nodes}
        self.excluded = set(state.config.get("topics", ()))
        self.blocked = set(state.config.get("sessions", ()))
        self.excluded.update(k for (kind, k), choice in state.choices.items()
                             if choice == "exclude" and kind == "topic")
        self.blocked.update(k for (kind, k), choice in state.choices.items()
                            if choice == "exclude" and kind == "session")
        self.buckets = {}
        self.canonical = {}
        self.duplicates = set()
        self.warnings = Counter()
        self.skipped = Counter()
        self.known = defaultdict(set)
        meta = hc.load_metadata(privacy_cleanup.state_dir(self.root) / "organizer_metadata.json")
        state.check(meta)
        self.index_marker = vis.digest(meta.get("entries", {}))
        for sid, entry in meta.get("entries", {}).items():
            ref = state.session(sid, entry.get("session"))
            if ref:
                if state.choices.get(("source", sid)) == "exclude":
                    self.blocked.add(ref)
                if entry.get("kind") != "activity":
                    self.known[ref].add(entry.get("date"))
        self.filter = {"topics": list(self.excluded)}
        self.unchanged_files = self.unchanged_bytes = 0
        self.cached, self.scanned = {}, {}
        self.has_erased = False
        with queue._database(self.root) as db:
            if policy._table(db, "history_scan_cache"):
                self.cached = {key: (dup, filtered) for key, dup, filtered in db.execute(
                    "SELECT fingerprint, duplicates, filtered FROM history_scan_cache WHERE scope=?",
                    (self._cache_scope(raw),))
                    if all(type(n) is int and n >= 0 for n in (dup, filtered))}

    def _cache_scope(self, rules):
        # Bump for changes in reader semantics, filters, tag vocabulary or grouping.
        return vis.digest([1, self.permissions, rules, sorted(self.seen), self.year, self.language,
                           sorted(self.blocked), os.environ.get("TZ"), time.tzname, time.timezone,
                           time.altzone, native.zstd is not None])

    def _read_group(self, agent, inputs, consume, owner=None):
        """Process one complete session, or one store whose files depend on each other."""
        first = _fingerprint(agent, inputs(), owner)
        if first and first[0] in self.cached:
            key, count, size = first
            duplicates, filtered = self.scanned[key] = self.cached[key]
            if duplicates:
                self.skipped["duplicate"] += duplicates
            if filtered:
                self.skipped["filtered"] += filtered
            self.unchanged_files += count
            self.unchanged_bytes += size
            return
        before = self.skipped.copy()
        warnings = self.warnings.copy()
        previous = len(self.buckets)
        self.has_erased = False
        consume()
        if (first and self.warnings == warnings and self.skipped["policy"] == before["policy"]
                and not self.has_erased and first == _fingerprint(agent, inputs(), owner)):
            # The next run sees each newly inserted group once as a duplicate.
            self.scanned[first[0]] = (len(self.buckets) - previous + self.skipped["duplicate"] - before["duplicate"],
                                      self.skipped["filtered"] - before["filtered"])

    def _save_cache(self, db, rules):
        # Bounded to the last confirmed scan. No names, paths, messages, session IDs
        # or receipt IDs are persisted in this disposable cache.
        db.execute("""CREATE TABLE IF NOT EXISTS history_scan_cache(
            scope TEXT, fingerprint TEXT PRIMARY KEY, duplicates INTEGER, filtered INTEGER)""")
        db.execute("DELETE FROM history_scan_cache")
        scope = self._cache_scope(rules)
        db.executemany("INSERT INTO history_scan_cache VALUES (?, ?, ?, ?)",
                       ((scope, key, *counts) for key, counts in self.scanned.items()))

    def warm_cache(self):
        """Only an authorized --sync may refresh an existing journal without additions."""
        if self.scanned == self.cached or not self.config.get("allow") or self.buckets:
            return
        with VaultProcessLock(self.root, "history-import", command="a2t import --sync"):
            with queue.transaction(self.root) as db:
                _, _, marker = _snapshot(db, self.root, self.mode)
                if self.marker == marker:
                    self._save_cache(db, self.rules)

    def warn(self, reason):
        self.warnings[reason] += 1

    def route(self, folder, refs):
        if not refs or self.blocked.intersection(refs):
            return None
        projects = _keys(folder)
        if self.config and not policy.permits(self.config, refs[-1], projects):
            return None
        label = _label(folder)
        if not safe_reply(label, self.mode):
            return None
        base = ("Projects", label)
        if self.config:
            # Use the most specific permitted existing topic for this project.
            for key in projects:
                paths = [self.topics[ref[-1]] for p, ref in self.config["allow"]
                         if p == key and ref[-1] in self.topics and not self.excluded.intersection(ref)]
                if paths:
                    if len(paths) > 1:
                        paths = [p for p in paths if len(p) > 1 and p[1].casefold() == label.casefold()]
                    if len(paths) != 1:
                        return None
                    base = paths[0]
                    break
            else:
                return None
        if (self.excluded.intersection(vis.topic_keys(base))
                or self.excluded.intersection(vis.topic_keys(("Projects", label)))):
            return None
        return base, projects

    def add(self, agent, refs, route, stamp, prompt):
        try:
            day, clock = _local_time(stamp)
        except (ValueError, OverflowError, OSError):
            self.warn("missing_date")
            return
        if self.year and day[:4] != str(self.year):
            return
        if any(day in self.known.get(ref, ()) for ref in (refs if agent == "codex" else refs[-1:])):
            self.skipped["duplicate"] += 1
            return
        if (not isinstance(prompt, str) or not eligible_prompt(prompt, self.mode)
                or re.search(r"[\ud800-\udfff]", prompt)
                or policy.mentions_blocked(self.filter, self.tree, prompt)):
            self.skipped["filtered"] += 1
            return
        base, projects = route
        actions = _matches(ACTIONS, prompt)
        if self.mode == "personal" and not eligible_prompt(prompt, "work"):
            actions = _matches(PERSONAL, prompt) or ["Conversation"]
            if not self.config:
                base = ("Personal", actions[0])
        actions = actions or ["Development"]
        topic = actions[0]
        # Prefer a user's unambiguous keyword rule below the selected project.
        text = hc.clean_match_text(prompt)
        compact = re.sub(r"\s+", "", text)
        if self.config and len(base) > 2:
            node = self.tree.nodes[base]
            if (not hc.node_matches(node, text, compact)
                    and hc.normalize_name(base[-1]) not in {hc.normalize_name(s) for s in actions}
                    and not hc.keyword_matches_text(hc.normalize_name(base[-1]), text, compact)):
                self.skipped["policy"] += 1
                return
        hits = [path for path, node in self.tree.iter_keyword_nodes(base[0])
                if path[:len(base)] == base and hc.node_matches(node, text, compact)]
        hits = hc.remove_ancestor_candidates(hits)
        path = hits[0] if len(hits) == 1 else base
        if not hits and len(path) < hc.CATEGORY_LEVELS and path[-1] != topic:
            path = (*path, topic)
        canonical = ()
        for name in path:
            matched = self.tree.match_child(canonical, name)
            canonical = matched or self.canonical.setdefault((canonical, hc.normalize_name(name)),
                                                               (*canonical, name))
        path = canonical
        try:
            keys = policy.topic(path)
        except policy.Denied:
            self.skipped["filtered"] += 1
            return
        if self.excluded.intersection(keys) or any("," in part or not _component(part) for part in path):
            self.skipped["policy"] += 1
            return
        ref = refs[0] if agent == "codex" else refs[-1]
        labels = [hc.normalize_name(p) for p in path]
        receipt = vis.digest([agent, ref, day, labels])
        # An older or archived rollout discovered later can move the first ID.
        # Match any original receipt (including an erasure) before importing.
        if agent == "codex" and len(refs) > 1:
            for alias in refs:
                previous = vis.digest([agent, alias, day, labels])
                if previous in self.seen:
                    receipt = previous
                    break
        if receipt in self.seen:
            if receipt not in self.duplicates:
                self.skipped["duplicate"] += 1
                self.duplicates.add(receipt)
            if receipt in self.erased:
                self.has_erased = True
            return
        item = self.buckets.setdefault(receipt, Summary(receipt, agent, day, path, ref, projects, set(), set()))
        item.times.add(clock)
        item.tags.update(actions + _matches(SIGNALS, prompt))

    def scan(self, *, home=None, codex_home=None, archived=False):
        if ((home is not None and not str(home).strip()) or
                (codex_home is not None and not str(codex_home).strip())):
            raise ValueError("Specify a nonempty source directory.")
        if home is not None and codex_home is not None:
            raise ValueError("Use just one source directory.")
        base = Path(home).absolute() if home is not None else Path.home()
        self.scope = [str(base), archived, codex_home is not None]
        if home is not None and (not base.is_dir() or native._linked(base)):
            raise ValueError("Choose a local profile directory.")
        for agent in native.SOURCES:
            if codex_home is not None and agent != "codex":
                continue
            folder = base / ("." + agent)
            if home is None and agent in ("codex", "claude"):
                folder = Path(os.environ.get("CODEX_HOME" if agent == "codex" else "CLAUDE_CONFIG_DIR") or folder)
            if codex_home is not None:
                folder = Path(codex_home).absolute()
                if not folder.is_dir() or native._linked(folder):
                    raise ValueError("Choose a local Codex directory.")
            self.scope.append(str(folder.absolute()))
            if native._linked(folder):
                continue
            # A resumed thread may have several files (even across years).
            # Unify session aliases for policy checks, then process every fragment.
            sessions, counts = native.scan(folder, archived, agent=agent, fragments=True)
            for key, count in counts.items():
                if key in ("compressed", "invalid"):
                    self.warnings["compressed" if key == "compressed" else "unreadable"] += count
            # Always read headers for ownership and alias checks. A changed or
            # newly discovered fragment invalidates the whole resumed session.
            groups = defaultdict(list)
            for session in sessions:
                groups[session.refs].append(session)
            for refs, group in groups.items():
                owner = [refs, [(s.folder, s.day) for s in group],
                         [sorted(self.known.get(ref, ()), key=str) for ref in refs]]
                self._read_group(agent, lambda: (s.source for s in group),
                                 lambda: self._read_native(agent, group), owner)
        if codex_home is None:
            # Other stores expose session IDs only after parsing their bodies.
            coverage = vis.digest({ref: sorted(days, key=str) for ref, days in self.known.items()})
            for agent, module in READERS.items():
                try:
                    self._read_group(agent, lambda: module.inputs(agent, base),
                                     lambda: self._read_store(agent, module.events(agent, base, self.warn)), coverage)
                except (*native.READ_ERRORS, sqlite3.Error, KeyError, AttributeError, IndexError):
                    self.warn("unreadable")
        return self.finish()

    def _read_native(self, agent, group):
        for session in group:
            route = self.route(session.folder, session.refs)
            if not route:
                self.skipped["policy"] += 1
                continue
            try:
                for stamp, prompt in _native_events(session, self.warn):
                    self.add(agent, session.refs, route, stamp, prompt)
            except native.READ_ERRORS:
                self.warn("unreadable")

    def _read_store(self, agent, events):
        for event in events:
            if not event.session or re.search(r"[\ud800-\udfff]", event.session):
                self.warn("unsupported")
                continue
            refs = (policy.key(event.session), policy.session_key(agent, event.session))
            route = self.route(event.folder, refs)
            if not route:
                self.skipped["policy"] += 1
                continue
            self.add(agent, refs, route, event.stamp, event.prompt)

    def finish(self):
        # Resolve the candidate paths before evaluating their explicit Category lines.
        planned = hc.parse_rule_lines(self.rules.splitlines())
        for row in self.buckets.values():
            planned.ensure_path(row.path, explicit=True)
        for key, row in list(self.buckets.items()):
            try:
                self._validate(row, planned)
            except policy.Denied:
                self.scanned.clear()
                self.skipped["policy"] += 1
                del self.buckets[key]
        counts = Counter("/".join(row.path) for row in self.buckets.values())
        self.token = vis.digest([self.marker, self.index_marker, self.scope, self.year, self.language,
                                 [(k, sorted(r.tags), sorted(r.times), r.projects, r.path) for k, r in sorted(self.buckets.items())]])[:24]
        return dict(status="ok", count=len(self.buckets), days=len({r.day for r in self.buckets.values()}),
                    unchanged_files=self.unchanged_files, unchanged_bytes=self.unchanged_bytes,
                    years=sorted({int(r.day[:4]) for r in self.buckets.values()}),
                    agents=dict(Counter(r.agent for r in self.buckets.values())),
                    topics=[dict(path=path, count=n) for path, n in counts.most_common()],
                    token=self.token if counts else None, skipped=dict(self.skipped), warnings=dict(self.warnings))

    def _validate(self, row, tree):
        request = row.request(self.language)
        # Imported topics describe requests, not completed outcomes. Screen
        # the fixed summary as a note, then verify every inferred category.
        if not collection_entry(request, self.mode, automatic=False):
            raise policy.Denied()
        origin = policy.Origin(row.session, row.projects, row.agent + "-" + row.receipt[:32], [])
        title = request["title"]
        body, meta, *_ = cli._entry_body(request["content"], None, "activity", None, row.agent,
                                        None, None, None)
        # Pin a reviewed route. A generated word such as "Parser" must not
        # populate a second project's keyword branch unmentioned in the preview.
        body = "Category: " + "/".join(row.path) + "\n" + body
        unit = hc.SourceUnit(title, [f"###### {title}", "", body], row.path, row.path, 1)
        if policy.mentions_blocked(self.filter, tree, unit.content):
            raise policy.Denied()
        paths = hc.classify_unit(unit, tree)["paths"]
        if paths != [row.path]:
            raise policy.Denied()
        for path in paths:
            ref = policy.topic(path)
            if self.excluded.intersection(ref):
                raise policy.Denied()
            if ref not in origin.topics:
                origin.topics.append(ref)
        if self.config:
            origin.check(self.config)
        return origin, title, body, meta

    def _extend(self, raw):
        missing = sorted({r.path for r in self.buckets.values()} - set(self.tree.nodes))
        lines = raw.splitlines(keepends=True)
        where = max(i for i, line in enumerate(lines) if line.strip().startswith("|")) + 1
        eol = "\r\n" if "\r\n" in raw else "\n"
        if missing and not lines[where - 1].endswith("\n"):
            lines[where - 1] += eol
        for path in reversed(missing):
            cells = [*path, *([""] * (hc.CATEGORY_LEVELS + 1 - len(path)))]
            lines.insert(where, "| " + " | ".join(cells) + " |" + eol)
        tree = hc.parse_rule_lines(lines)
        if tree.errors or not all(r.path in tree.nodes for r in self.buckets.values()):
            raise ValueError("Check the proposed topic paths.")
        return "".join(lines), tree

    def _write(self, db):
        root = self.root
        _, raw, marker = _snapshot(db, root, self.mode)
        meta = hc.load_metadata(privacy_cleanup.state_dir(root) / "organizer_metadata.json")
        if self.marker != marker or self.index_marker != vis.digest(meta.get("entries", {})):
            raise ValueError("Workspace or permissions changed. Preview again.")
        updated, tree = self._extend(raw)
        db.execute("""CREATE TABLE IF NOT EXISTS history_imports(
            receipt TEXT PRIMARY KEY, source_id TEXT UNIQUE, origin TEXT)""")
        # Serialize against new hook submissions. A retry can encounter an
        # already durable daily file whose SQLite transaction was interrupted.
        existing = {r[0] for r in db.execute("SELECT receipt FROM history_imports")}
        if existing.intersection(self.buckets):
            raise ValueError("History already imported. Preview again.")
        by_day = defaultdict(list)
        for row in self.buckets.values():
            by_day[row.day].append(row)
        edits, receipts = {}, []
        daily = root / "Daily_Logs"
        _local(daily, directory=True)
        for day, rows in sorted(by_day.items()):
            _local(daily / day[:7], directory=True)
            target = daily / day[:7] / (day + ".md")
            flat = daily / (day + ".md")
            if _local(flat, directory=False) and not target.exists():
                target = flat
            original = target.read_bytes().decode() if _local(target, directory=False) else ""
            data = original
            ids = {m[1].lower() for m in hc.iter_active_source_id_matches(original)}
            for row in sorted(rows, key=lambda r: (min(r.times), r.receipt)):
                origin, title, body, meta = self._validate(row, tree)
                sid = row.receipt[:16]
                if sid in ids:
                    found = [unit for key, unit in privacy_cleanup.units(target, original, tree) if key == sid]
                    if (len(found) != 1 or found[0].title != title or found[0].category_path != row.path
                            or not found[0].content.endswith(body)):
                        raise ValueError("An existing entry differs from the import. Check the journal.")
                else:
                    data, _, _ = cli._compose_entry(str(target), tree, row.path, data, True, title, meta, sid, body)
                receipts.append((row.receipt, sid, origin.encode()))
            if data != original:
                edits[target] = (original, data)
        db.executemany("INSERT INTO history_imports VALUES (?, ?, ?)", receipts)
        vis.initialize(db)
        cli.ensure_workspace_initialized(root, mode=self.mode)
        rules = root / "Classification_Rules.md"
        if rules.read_bytes().decode() != raw:
            raise ValueError("Rules changed. Preview again.")
        if updated != raw:
            cli.atomic_write_text(rules, updated)
        for target, (old, new) in edits.items():
            if (target.read_bytes().decode() if _local(target, directory=False) else "") != old:
                raise ValueError("A daily journal changed. Preview again.")
            cli.atomic_write_text(target, new)
        if self.mode != "personal" or self.config:
            self.seen.update(self.buckets)
            self._save_cache(db, updated)

    def apply(self, token):
        if not self.buckets or not token or token != self.token:
            raise ValueError("No matching import preview. Check the scope and preview again.")
        root = self.root
        _check_paths(root)
        with VaultProcessLock(root, "history-import", command="a2t import"):
            if self.mode == "personal" and not self.config:
                # Keep the private mode durable even if writing the journal fails.
                with queue.transaction(root) as db:
                    if _snapshot(db, root, self.mode)[2] != self.marker:
                        raise ValueError("Workspace changed. Preview again.")
                    policy.enable(db, "personal")
                    self.marker = _snapshot(db, root, self.mode)[2]
            with queue.transaction(root) as db:
                self._write(db)
            result = dict(status="saved", count=len(self.buckets),
                          unchanged_files=self.unchanged_files, unchanged_bytes=self.unchanged_bytes,
                          years=sorted({int(row.day[:4]) for row in self.buckets.values()}))
            try:
                rebuilt = cli.run_production_classifier(str(root), lock_held_by_parent=True,
                                                        extra_args=("--incremental",))
                if rebuilt["ok"]:
                    entries = hc.load_metadata(privacy_cleanup.state_dir(root) / "organizer_metadata.json")["entries"]
                    if all(key[:16] in entries for key in self.buckets):
                        result["status"] = "ok"
            except (OSError, RuntimeError, ValueError, KeyError):
                pass
            return result


def _check_paths(root):
    if root == root.parent or ".." in root.parts:
        raise ValueError("Choose a local workspace.")
    lock = Path(get_vault_lock_path(root))
    for parent in reversed(lock.parents):
        _local(parent, directory=True)
    _local(lock, directory=False)
    store = lock.parent / "recordings"
    if _local(store, directory=True):
        for path in store.iterdir():
            _local(path, directory=False)
    _local(root / "Classification_Rules.md", directory=False)
    for name in ("Daily_Logs", "Subject", "Topic_Reviews"):
        for path in privacy_cleanup.files(root / name):
            _local(path, directory=False)
    _local(privacy_cleanup.state_dir(root) / "organizer_metadata.json", directory=False)


def run(vault, args):
    mode = args.mode or policy.status(vault)["mode"]
    plan = Plan(vault, mode, args.year)
    if args.sync and not plan.config.get("allow"):
        raise ValueError("Sync requires an allowed project and topic. Use 'a2t policy allow' or preview without --sync.")
    result = plan.scan(home=args.home, codex_home=args.codex_home, archived=args.include_archived)
    unchanged = f"Unchanged files: {plan.unchanged_files} ({plan.unchanged_bytes} bytes)"
    if args.sync and not result["count"]:
        plan.warm_cache()
        return result, ["No new activities in allowed projects.", unchanged, "Warnings: " + json.dumps(result["warnings"])]
    if args.sync or args.confirm is not None:
        saved = plan.apply(result["token"] if args.sync else args.confirm)
        saved.update(agents=result["agents"], warnings=result["warnings"], skipped=result["skipped"])
        result = saved
        return result, [f"Imported {result['count']} activities.", unchanged,
                        "Warnings: " + json.dumps(result["warnings"]),
                        "Open a2t rewind to see the journal." if result["status"] == "ok" else
                        "Journal saved. Run a2t update to finish indexing."]
    lines = [f"Local preview ({mode}) | {result['count']} new activities on {result['days']} days",
             unchanged,
             "Only topic summaries and local times enter the journal and recaps. Completion is unverified.",
             "Agents: " + json.dumps(result["agents"])]
    lines.extend(f"  {entry['path']} ({entry['count']})" for entry in result["topics"])
    for key in ("skipped", "warnings"):
        if result[key]:
            lines.append(f"{key}: " + json.dumps(result[key]))
    if result["token"]:
        lines.append("To save, repeat this command with --confirm " + result["token"])
    return result, lines


def dashboard(server, vault, path, payload):
    """Local dashboard: never accept filesystem paths, event bodies or topic labels."""
    if not isinstance(payload, dict) or not server.history_lock.acquire(blocking=False):
        raise ValueError("Invalid request or scan in progress.")
    try:
        if path == "/api/history/preview":
            server.history_plan = None
            if set(payload) != {"mode", "year", "archived"} or type(payload["archived"]) is not bool:
                raise ValueError("Invalid scope.")
            plan = Plan(vault, payload["mode"], payload["year"])
            result = plan.scan(archived=payload["archived"])
            server.history_plan = (time.monotonic(), plan)
            return result
        saved, server.history_plan = server.history_plan, None
        if set(payload) != {"token"} or not saved or time.monotonic() - saved[0] > 900:
            raise ValueError("Preview again.")
        return saved[1].apply(payload["token"])
    finally:
        server.history_lock.release()
