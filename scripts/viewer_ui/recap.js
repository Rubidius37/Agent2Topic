/* Read-only recap boards. No network or storage outside the local viewer. */
function createDashboardIcon(svg) {
  const paths = {
    library: "M4 4v16M8 4v16m4-16 2 16m1-16 5 15",
    storage: "M3 13 6 5h12l3 8m-18 0h18v5q0 1-1 1H4q-1 0-1-1ZM7 16h.1M10 16h.1",
    folder: "M3 6q0-1 1-1h5l2 2h9q1 0 1 1v10q0 1-1 1H4q-1 0-1-1ZM3 10h18",
    file: "M6 3h8l5 5v13H6zM14 3v6h5M9 13h7m-7 4h5",
    search: "M18 10.5a7.5 7.5 0 1 1-15 0 7.5 7.5 0 1 1 15 0Zm-2 5.5 5 5",
    outline: "M4 6h1m4 0h11M4 12h1m4 0h11M4 18h1m4 0h11",
    play: "M6 3 20 12 6 21Z",
    pause: "M8 4v16m8-16v16",
    sparkles: "M10 3c0 6-3 9-8 9 5 0 8 3 8 9 0-6 3-9 8-9-5 0-8-3-8-9ZM19 2v6m-3-3h6",
    book: "M12 6Q7 3 2 5v14q5-2 10 1 5-3 10-1V5q-5-2-10 1v14",
    refresh: "M20 12a8 8 0 1 1-2-5l2 2m0-6v6h-6",
    tiles: "M3 4h8v16H3z M14 4h7v7h-7z M14 14h7v6h-7z",
    lock: "M6 10h12a1 1 0 0 1 1 1v9H5v-9a1 1 0 0 1 1-1Zm2 0V7a4 4 0 0 1 8 0v3m-4 4v2",
    grid: "M4 4h6v6H4z M14 4h6v6h-6z M4 14h6v6H4z M14 14h6v6h-6z",
    columns: "M4 4h4v14H4z M11 4h3v9h-3z M17 4h3v16h-3z",
    left: "m15 6-6 6 6 6",
    right: "m9 6 6 6-6 6",
    down: "m6 9 6 6 6-6",
    arrow: "M4 12h16m-7-7 7 7-7 7",
    open: "M6 18 18 6M7 6h11v11",
    calendar: "M5 5h14q1 0 1 1v14H4V6q0-1 1-1ZM8 3v4m8-4v4M4 10h16",
    filter: "M3 7h4m4 0h10M3 17h11m4 0h3M11 7a2 2 0 1 1-4 0 2 2 0 1 1 4 0Zm7 10a2 2 0 1 1-4 0 2 2 0 1 1 4 0Z",
    close: "m6 6 12 12M6 18 18 6",
    launch: "M5 14c1 2 3 4 5 5l3-4c6-2 7-8 7-11-4 0-9 1-11 7Zm0 3-2 4 4-2m6-12 4 4",
    check: "m4 12 5 5L20 6",
    dot: "M7 12a5 5 0 1 1 10 0 5 5 0 1 1-10 0Z",
    test: "M8 3h8m-6 0v7l-6 9q-1 2 2 2h12q3 0 2-2l-6-9V3M8 14h8",
    code: "m7 7-5 5 5 5m10-10 5 5-5 5M14 4l-4 16",
    wrench: "M20 6l-4 4-2-2 4-4a6 6 0 0 0-8 7l-7 7 3 3 7-7a6 6 0 0 0 7-8Z",
    mark: "M6 4h12v16l-6-4-6 4Z",
  };
  function icon(parent, key) {
    const n = svg(parent, "svg", {
      viewBox: "0 0 24 24",
      width: 17,
      height: 17,
      fill: "none",
      stroke: "currentColor",
      "stroke-width": 1.8,
      "stroke-linecap": "round",
      "stroke-linejoin": "round",
      "aria-hidden": true,
    });
    svg(n, "path", { d: paths[key] });
  }
  return icon;
}

function createRecap(host) {
  "use strict";
  const { svg, identity, tone, mark } = createProjectMarks();
  const $ = (id) => document.getElementById(id);
  const icon = createDashboardIcon(svg);
  function el(tag, cls, text, parent) {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = text;
    if (parent) parent.append(n);
    return n;
  }
  $("recap")
    .querySelectorAll("[data-icon]")
    .forEach((i) => icon(i, i.dataset.icon));
  const kinds = {
    release: ["배포", "launch"],
    deployment: ["배포", "launch"],
    experiment: ["실험", "test"],
    measurement: ["측정", "test"],
    feature: ["기능", "code"],
    bugfix: ["오류 수정", "wrench"],
    refactor: ["구조 개선", "code"],
    implementation: ["구현", "code"],
    verification: ["검증", "check"],
    validation: ["검증", "check"],
    decision: ["의사결정", "mark"],
    report: ["보고서", "mark"],
    documentation: ["문서화", "mark"],
    note: ["기록", "mark"],
    finding: ["발견", "mark"],
  };
  const states = {
    confirmed: "사용자 확정",
    candidate: "검토 후보",
    draft: "검토 중",
    needs_review: "근거 변경 · 재검토",
  };
  const reasons = {
    confirmed: "사용자 확정",
    authored: "결과 작성",
    completed: "완료 상태",
    release: "배포 기록",
    delivery: "구현·수정 기록",
    verification: "검증 기록",
    experiment: "실험·측정 기록",
    decision: "판단·발견 기록",
    change: "변경·문서 기록",
    delivery_title: "제목에 구현·배포 언급",
    check_title: "제목에 검증 언급",
    result_section: "결과·검증 항목",
    files: "참조 파일",
    commit: "연결된 커밋",
  };
  const fieldLabels = {
    problem: "문제",
    constraints: "제약",
    decision: "내 판단",
    action: "실행",
    my_role: "내 역할",
    ai_role: "AI 역할",
    team_role: "팀 역할",
    outcome: "결과",
    evidence: "근거",
    limitations: "한계",
    public_copy: "공개용 초안",
    work_period: "작업 기간",
    verified_on: "검증일",
    credit_period: "귀속 월",
    verification: "검증 단계",
    before: "변경 전",
    after: "변경 후",
    unit: "단위",
    baseline: "비교 대상",
    sample_size: "표본 수",
    conditions: "조건",
    exclusions: "제외 범위",
    metric: "지표",
    aggregation: "집계 방식",
    turning_point: "판단이 바뀐 계기",
    career_statement: "커리어 문장",
    public_title: "공개용 제목",
    public_role: "공개용 역할",
    public_evidence: "공개용 검증 근거",
  };

  const englishReasons = {
    confirmed: "Confirmed by you",
    authored: "Outcome recorded",
    completed: "Marked complete",
    release: "Release record",
    delivery: "Implementation or fix",
    verification: "Verification record",
    experiment: "Experiment or measurement",
    decision: "Decision or finding",
    change: "Change or documentation",
    delivery_title: "Delivery terms in title",
    check_title: "Test terms in title",
    result_section: "Result or verification section",
    files: "File reference",
    commit: "Linked commit",
  };
  const englishStates = {
    confirmed: "Confirmed",
    candidate: "Candidate",
    draft: "Draft",
    needs_review: "Evidence changed",
  };
  const board = $("board");
  const page = $("recap");
  let data,
    mode,
    language,
    current,
    active,
    plots = [],
    groups = [],
    request = 0;
  const t = (ko, en) => (language === "ko" ? ko : en);
  const setup = createWelcome({ $, el, icon, t, host, matchesPeriod, fullLabel, selectPeriod });
  const number = (n) => n.toLocaleString(t("ko-KR", "en-US"));
  const date = (iso) => t(Number(iso.slice(5, 7)) + "월 " + Number(iso.slice(8)) + "일", iso);
  const quarter = (p) => p.includes("-Q");
  const annual = (p) => /^\d{4}$/.test(p);
  const overview = (p) => annual(p) || quarter(p);
  const valid = (p) => /^(?!0000)\d{4}(?:-(?:0[1-9]|1[0-2]|Q[1-4]))?$/.test(p);
  const viewFor = () => "map";
  const dayMode = () => $("area").value === "days";
  const quantity = (n, days = dayMode()) => number(n) + (days
    ? t("일", n === 1 ? " day" : " days")
    : t("건", n === 1 ? " record" : " records"));
  const sum = (a) => a.reduce((s, v) => s + v, 0);
  const pct = (v) => v.toFixed(1) + "%";
  const weight = (list) => (dayMode() ? new Set(list.map((r) => r.date)).size : list.length);
  const topics = createTopicLabels(() => data, t, identity);
  const grouping = createGrouping({ $, el, t, icon, identity, mark, tone, host, change(saved) {
    direct = false;
    trail = [];
    if (homeMode) return renderHome();
    if (saved) return load(current, mode);
    organize();
    fillProjects("");
    render();
  } });
  const monthNames = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  function label(p) {
    if (annual(p)) return t(p + "년", p);
    const m = Number(p.slice(-2));
    return quarter(p) ? t(p.at(-1) + "분기", p.slice(-2)) : t(m + "월", monthNames[m - 1]);
  }
  function fullLabel(p) {
    if (annual(p)) return label(p);
    return t(p.slice(0, 4) + "년 " + label(p), label(p) + " " + p.slice(0, 4));
  }
  function localMonth() {
    const now = new Date();
    return String(now.getFullYear()).padStart(4, "0") + "-" + String(now.getMonth() + 1).padStart(2, "0");
  }
  function periodOf(year, index, isQuarter) {
    return String(year).padStart(4, "0") + "-" + (isQuarter ? "Q" + index : String(index).padStart(2, "0"));
  }
  function shift(p, step) {
    if (annual(p)) {
      const next = Number(p) + step;
      return next < 1 || next > 9999 ? null : String(next).padStart(4, "0");
    }
    const isQ = quarter(p),
      length = isQ ? 4 : 12;
    const offset = Number(p.slice(0, 4)) * length + Number(p.slice(isQ ? 6 : 5)) - 1 + step;
    const year = Math.floor(offset / length);
    return year < 1 || year > 9999 ? null : periodOf(year, (offset % length) + 1, isQ);
  }
  function fillPeriodOptions() {
    const select = $("period");
    select.replaceChildren();
    const year = Number(current.slice(0, 4));
    function add(group, text, value) {
      el("option", "", text, group).value = value;
    }
    const years = new Set([year, Number(localMonth().slice(0, 4))]);
    if (data) for (const p of data.periods || []) if (valid(p)) years.add(Number(p.slice(0, 4)));
    for (const y of [...years].sort((a, b) => b - a)) {
      const group = el("optgroup", "", null, select);
      group.label = String(y);
      const whole = String(y).padStart(4, "0");
      add(
        group,
        label(whole) +
          t(" 종합 결산", " in review") +
          (data?.periods?.includes(whole) ? t(" · 저장", " · Saved") : ""),
        whole,
      );
      for (let q = 4; q >= 1; q--) {
        const p = periodOf(y, q, true);
        add(group, fullLabel(p) + (data?.periods?.includes(p) ? t(" · 저장", " · Saved") : ""), p);
        for (let m = q * 3; m >= q * 3 - 2; m--) {
          const month = periodOf(y, m, false);
          add(
            group,
            fullLabel(month) + (data?.periods?.includes(month) ? t(" · 저장", " · Saved") : ""),
            month,
          );
        }
      }
    }
    select.value = current;
    $("prev").disabled = !shift(current, -1);
    $("next").disabled = !shift(current, 1);
  }
  function translate() {
    const views = ["map-mode", "grid", "kanban"];
    $("modes").replaceChildren(...views.map($));
    const names = {
      "switch-section": t("내 결산", "My recaps"),
      "period-label": annual(current)
        ? t("연간 결산", "Annual recap")
        : quarter(current)
          ? t("분기 결산", "Quarterly recap")
          : t("월간 결산", "Monthly recap"),
      "private-label": t("비공개", "Private"),
      "doc-label": t("문서", "Documents"),
      "recap-lang": t("EN", "한글"),
      "projects-label": t("프로젝트", "Projects"),
      "label-grid": t("한눈에", "Cards"),
      "label-columns": t("칸반", "Kanban"),
      "label-tiles": t("히트맵", "Heatmap"),
      "directory-title": t("프로젝트별 비중", "Project shares"),
    };
    for (const [id, text] of Object.entries(names)) $(id).textContent = text;
    const actions = {
      "recap-lang": t("영어로 보기", "Switch to Korean"),
      "w-close": t("닫기", "Close"),
      documents: t("문서 보기", "Documents"),
      "recap-refresh": t("새로고침", "Refresh"),
      prev: t("이전 기간", "Previous period"),
      next: t("다음 기간", "Next period"),
      period: t("결산 기간", "Recap period"),
      area: t("면적 기준", "Size by"),
      project: t("프로젝트 필터", "Project"),
      modes: t("결산 보기", "Recap view"),
      back: t("이전 프로젝트", "Previous project"),
      forward: t("다음 프로젝트", "Next project"),
      panorama: t("프로젝트별 기록 분포", "Project activity"),
      close: t("상세 닫기", "Close details"),
    };
    for (const [id, text] of Object.entries(actions)) {
      $(id).setAttribute("aria-label", text);
      $(id).title = text;
    }
    $("area").options[0].textContent = t("후보 수 기준", "By candidates");
    $("area").options[1].textContent = t("기록일 수 기준", "By active days");
    if (!homeMode) fillPeriodOptions();
  }
  function yearFlow(year, panel) {
    const names = {
      unknown: ["미확인", "Unknown"],
      unreviewed: ["검토 전", "Unreviewed"],
      credited: ["확정 실적", "Credited"],
      no_results: ["실적 없음", "No results"],
      pending: ["기록 대기", "Pending"],
      future: ["예정", "Upcoming"],
    };
    const active = year.months.filter((m) => m.records);
    const first = active[0],
      last = active.at(-1);
    const change = !first
      ? "No records in scope."
      : first === last
        ? quantity(first.records, false) + " in " + label(first.month) + " only."
        : "Monthly records from " +
          label(first.month) +
          " (" +
          number(first.records) +
          ") to " +
          label(last.month) +
          " (" +
          number(last.records) +
          ").";
    const title = el("div", "flow-title", null, panel);
    el("strong", "", t("월별 기록", "Monthly records"), title);
    el("span", "", t(year.change, change), title);
    const strip = el("div", "months", null, panel);
    const peak = Math.max(1, ...active.map((m) => m.records));
    for (const m of year.months) {
      const button = el("button", "month " + m.status, null, strip);
      button.title =
        fullLabel(m.month) +
        " · " +
        t(...names[m.status]) +
        " · " +
        t("기록 ", "Records ") +
        number(m.records) +
        " · " +
        t("확정 실적 ", "Credited ") +
        number(m.credited);
      button.setAttribute("aria-label", button.title);
      button.onclick = () => load(m.month);
      el("b", "", m.records ? number(m.records) : "–", button);
      el("div", "volume", null, button).style.setProperty("--ratio", m.records / peak);
      el("span", "", label(m.month), button);
    }
    const keys = el("div", "flow-keys", null, panel);
    for (const [status, labels] of Object.entries(names)) {
      const count = year.months.filter((m) => m.status === status).length;
      if (count) el("span", status, t(...labels) + " " + count + t("개월", " mo"), keys);
    }
  }
  const reviewTitle = () =>
    data.annual ? t("연간 결산 상세", "Annual review") : t("분기 포트폴리오", "Quarterly portfolio");
  function summary() {
    dashboard.controls(data.period, false, null, data.edition);
    const q = overview(data.period);
    const year = data.annual;
    page.classList.toggle("yearly", !!year);
    $("headline").textContent = year
      ? label(data.period) + t(" 종합 결산", " in review")
      : t(label(data.period) + "의 하이라이트", fullLabel(data.period) + " highlights");
    document.title = fullLabel(data.period) + t(" 결산", " recap") + " · Agent2Topic";
    const items = year
      ? [
          [t("확정 실적", "Credited"), year.credited_count],
          [t("근거", "Evidence"), year.evidence_count],
          [t("전체 기록", "Records"), data.record_count],
          [data.grouped ? t("그룹", "Groups") : t("프로젝트", "Projects"), data.project_count],
        ]
      : [
          [t("대표 후보", "Highlights"), data.highlight_count],
          [t("전체 기록", "Records"), data.record_count],
          [t("기록일", "Active days"), data.active_days],
          [t("확정", "Confirmed"), data.confirmed_cases],
        ];
    $("metrics").replaceChildren();
    for (const [key, v] of items) {
      const m = el("div", "metric", null, $("metrics"));
      el("b", "", number(v), m);
      el("span", "", key, m);
    }
    const panel = $("year-flow"),
      chart = $("activity");
    panel.replaceChildren();
    chart.replaceChildren();
    panel.hidden = !year;
    chart.hidden = !!year;
    if (year) yearFlow(year, panel);
    else activity(chart, q);
    notices(q);
  }
  function activity(chart, q) {
    el(
      "div",
      "chart-title",
      q ? t("월별 기록 수", "Monthly records") : t("주차별 기록 수", "Weekly records"),
      chart,
    );
    const bars = el("div", "bars", null, chart);
    const counts = q ? Object.values(data.month_counts) : data.weekly_records;
    const max = Math.max(1, ...counts);
    const year = Number(data.period.slice(0, 4)),
      month = Number(data.period.slice(-2));
    const last = q ? 0 : new Date(2000 + (year % 400), month, 0).getDate();
    counts.forEach((v, i) => {
      const start = 7 * i + 1;
      if (!q && start > last) return;
      const stop = Math.min(start + 6, last);
      const cell = el("div", v === max ? "bar peak" : "bar", null, bars);
      el("strong", "", number(v), cell);
      el("div", "column", null, cell).style.setProperty("--ratio", v / max);
      el(
        "span",
        "",
        q
          ? label(Object.keys(data.month_counts)[i])
          : start + (start === stop ? "" : "–" + stop) + t("일", ""),
        cell,
      );
    });
  }
  function notices(q) {
    const notice = $("notice");
    notice.replaceChildren();
    if (data.pending_in_scope)
      el("span", "", t("기록 대기 ", "Pending recordings ") + number(data.pending_in_scope), notice);
    if (data.changed && data.record_count) el("code", "", (host.cli?.() || "a2t") + " recap refresh --period " + data.period, notice);
    notice.hidden = !notice.children.length;
    const portfolio = $("portfolio");
    const review = data.portfolio;
    portfolio.hidden = !q || !review;
    if (!portfolio.hidden) {
      portfolio.replaceChildren();
      icon(portfolio, "book");
      el("strong", "", reviewTitle(), portfolio);
      el(
        "span",
        "",
        t("사례·후보 " + number(review.case_count) + "건", number(review.case_count) + " cases & candidates"),
        portfolio,
      );
      el(
        "span",
        "",
        t(
          (data.annual ? "올해" : "이번 분기") + " 확정 실적 " + number(review.credited_count) + "건",
          number(review.credited_count) + " credited",
        ),
        portfolio,
      );
      if (review.changes.needs_review)
        el("b", "", t("재검토 ", "Review ") + number(review.changes.needs_review), portfolio);
      icon(portfolio, "arrow");
    }
    const info = data.changed ? t("미저장 미리보기", "Unsaved preview") : t("저장된 초안", "Saved draft");
    $("time").textContent =
      info + " · " + data.as_of.slice(0, 16).replace("T", " ") + " (" + data.timezone + ")";
  }
  // The private cards use the report's scoring scope even after drilling down or changing tabs.
  function recapBuckets(forCards = false) {
    grouping.sync();
    const paths = forCards ? null : new Map(host.rows().map(r => [r.source_id, r.category]));
    const buckets = new Map();
    for (const r of data.entries) {
      const category = paths?.get(r.source_id) || r.topic.split("/");
      if (!forCards && !grouping.inside(category, r.group_topic)) continue;
      const topic = r.group_topic;
      const item = topic && (forCards || grouping.atGroups())
        ? { topic, group: topic.slice("group:".length), name: topics.name(topic), ...topics.artwork(topic) }
        : grouping.root(category);
      if (!buckets.has(item.topic)) buckets.set(item.topic, { ...item, rows: [], picks: [] });
      const bucket = buckets.get(item.topic);
      bucket.rows.push(r);
      if (r.selection_reasons?.length) bucket.picks.push(r);
    }
    const result = [...buckets.values()].sort((a, b) => b.rows.length - a.rows.length || a.topic.localeCompare(b.topic));
    grouping.separate(result);
    return result;
  }
  function organize() {
    groups = recapBuckets();
  }
  function fillProjects(project) {
    $("project").replaceChildren();
    el("option", "", grouping.byProject() ? t("전체 프로젝트", "All projects") : t("전체", "All"), $("project")).value = "";
    for (const g of groups) el("option", "", g.name, $("project")).value = g.topic;
    $("project").value = groups.some((g) => g.topic === project) ? project : "";
  }
  function compute() {
    const months = Object.keys(data.month_counts);
    const previous = (data.grouped ? grouping.atGroups() : grouping.byProject()) && data.previous;
    const field = dayMode() ? "days" : "count";
    for (const g of groups) {
      g.count = weight(g.rows);
      g.series = months.map((m) => weight(g.rows.filter((r) => r.date.startsWith(m))));
    }
    const totals = months.map((_, i) => sum(groups.map((g) => g.series[i])));
    const total = sum(groups.map((g) => g.count));
    const sorted = [...groups].sort((a, b) => b.count - a.count);
    sorted.forEach((g, i) => {
      g.rank = i + 1;
      g.share = (100 * g.count) / total;
      g.points = g.series.map((v, j) => (totals[j] ? (100 * v) / totals[j] : 0));
      g.months = months.slice();
      if (previous && previous[field]) {
        const count = previous.projects[g.topic]?.[field] || 0;
        g.months.unshift(previous.period);
        g.series.unshift(count);
        g.points.unshift((100 * count) / previous[field]);
      }
      g.description = g.name + " · " + quantity(g.count) + " · " + pct(g.share);
    });
    return sorted;
  }
  function monthBars(g, parent, full = false) {
    const datesHere = g.months;
    if (data.annual && !full) {
      const bars = el("div", "spark", null, parent);
      for (const [i, v] of g.points.entries()) {
        const bar = el("span", "", null, bars);
        bar.style.setProperty("--ratio", v / 100);
        bar.title = label(datesHere[i]) + " · " + pct(v);
      }
      return;
    }
    const p = el("div", full ? "trend-panel" : "mini-bars", null, parent);
    if (full)
      el(
        "h4",
        "",
        dayMode()
          ? t("월별 기록일과 비중", "Monthly active days and share")
          : t("월별 후보 수와 비중", "Monthly candidates and share"),
        p,
      );
    for (const [i, v] of g.points.entries()) {
      const row = el("div", "trend-row", null, p);
      el("span", "", label(datesHere[i]), row);
      const line = el("div", "track", null, row);
      el("div", "fill", null, line).style.width = v + "%";
      if (full) el("span", "", quantity(g.series[i]), row);
      el("strong", "", pct(v), row);
    }
  }
  function decorate(parent, row) {
    const [name, shape] = Object.hasOwn(kinds, row.kind) ? kinds[row.kind] : ["기록", "mark"];
    const kind = el("span", "kind", null, parent);
    icon(kind, shape);
    el("span", "", t(name, row.kind || "Record"), kind);
    el("time", "", date(row.date), parent);
    if (row.review_state === "confirmed") el("b", "confirmed", t("확정", "Confirmed"), parent);
  }
  function cta(g) {
    if (g.group !== undefined) return t("프로젝트 보기", "Explore projects");
    if (homeMode) return t("기록 탐색", "Explore records");
    return g.picks.length
      ? t("대표 후보 " + g.picks.length + "건 보기", "View highlights (" + g.picks.length + ")")
      : t("기록 살펴보기", "View records");
  }
  function headline(row, g) {
    for (const prefix of [g.name + " · ", g.name + " "]) {
      if (row.title.startsWith(prefix) && row.title.length > prefix.length + 6)
        return row.title.slice(prefix.length);
    }
    return row.title;
  }
  function compact(g, host) {
    const card = el("button", "card", null, host);
    tone(card, g);
    if (g.group === undefined) card.setAttribute("aria-haspopup", "dialog");
    card.onclick = () => details(g);
    const top = el("div", "card-top", null, card);
    const title = el("h3", "", g.name, top);
    title.title = g.group === undefined ? g.topic : g.name;
    el(
      "span",
      "subcount",
      t("후보 " + number(g.rows.length) + "건", number(g.rows.length) + (g.rows.length === 1 ? " candidate" : " candidates")),
      top,
    );
    mark(card, g);
    const row = g.picks[0];
    const main = el("div", "card-main", null, card);
    if (row) {
      decorate(el("div", "meta", null, main), row);
      const txt = el("div", "lead", headline(row, g), main);
      txt.title = row.title;
    } else
      el(
        "p",
        "quiet",
        t("대표 후보를 고를 근거가 부족합니다.", "No highlights with sufficient evidence."),
        main,
      );
    const foot = el("div", "card-footer", null, card);
    el("span", "", cta(g), foot);
    icon(foot, "arrow");
  }
  function lane(g, host) {
    const col = el("section", "lane", null, host);
    tone(col, g);
    const header = el("button", "col-head", null, col);
    mark(header, g);
    el("h3", "", g.name, header);
    el(
      "span",
      "subcount",
      t(
        "대표 " + g.picks.length + "건 · 전체 후보 " + number(g.rows.length) + "건",
        g.picks.length + (g.picks.length === 1 ? " highlight · " : " highlights · ") +
          number(g.rows.length) + (g.rows.length === 1 ? " candidate" : " candidates"),
      ),
      header,
    );
    header.onclick = () => details(g);
    if (!g.picks.length)
      el(
        "p",
        "quiet",
        t("대표 후보를 고를 근거가 부족합니다.", "No highlights with sufficient evidence."),
        col,
      );
    g.picks.forEach((row) => {
      const b = el("button", "ticket", null, col);
      b.onclick = () => details(g, row);
      const meta = el("div", "meta", null, b);
      decorate(meta, row);
      icon(meta, "open");
      el("div", "lead", headline(row, g), b).title = row.title;
    });
    const all = el(
      "button",
      "all",
      t("전체 후보 " + number(g.rows.length) + "건 보기", "All candidates (" + number(g.rows.length) + ")"),
      col,
    );
    all.onclick = () => details(g, null, true);
  }
  const changes = {
    new: ["새 사례", "New case"],
    updated: ["기존 사례 갱신", "Updated case"],
    verification_changed: ["검증 단계 변경", "Verification changed"],
    needs_review: ["근거 재검토", "Recheck evidence"],
    candidate: ["대표 후보", "Highlight"],
  };
  const suggestions = {
    check_evidence: ["변경된 원문을 다시 확인하세요.", "Check the changed sources."],
    review_additions: [
      "추가된 근거를 기존 결과와 비교하세요.",
      "Compare the added evidence with the previous outcome.",
    ],
    set_credit: ["실적 귀속 월을 확인하세요.", "Review the credit month."],
    review_case: ["내 역할과 실제 결과를 확인하세요.", "Check your role and observed outcome."],
  };
  function reviewGuide(item, parent) {
    const id = item.case_id || item.source_id;
    const day = item.source_dates?.[id] || item.date;
    // Use the origin month so even a non-featured record opens in the CLI.
    if (!/^[a-f0-9]{8,64}$/i.test(id) || !/^\d{4}-\d{2}-\d{2}$/.test(day)) return;
    const period = day.slice(0, 7);
    const confirmed = item.review_state === "confirmed";
    const credit = item.credit_period || item.fields?.credit_period;
    const guide = el("details", "review-guide", null, parent);
    const heading = confirmed ? t("확정 내역 확인", "Review confirmed case") :
      item.review_state === "needs_review" ? t("근거 다시 확인하기", "Recheck evidence") :
      t("성과로 검토하기", "Review as an achievement");
    el("summary", "", heading, guide);
    const panel = el("div", "review-steps", null, guide);
    if (item.review_state === "needs_review")
      el("p", "", t("근거가 바뀌었습니다. 원문과 이전 결과를 대조한 뒤 다시 검토하세요.",
        "The evidence changed. Compare the original sources with the previous outcome before reviewing again."), panel);
    el("p", "", t("이 작업공간의 터미널에서 아래 명령으로 원문이 속한 달의 사례와 현재 버전을 확인하세요.",
      "Run this read-only command in this workspace to check the case and its current revision in the original month."), panel);
    const command = (host.cli?.() || "a2t") + " recap show --period " + period + " --id " + id;
    const bar = el("div", "review-command", null, panel);
    const text = el("code", "", command, bar);
    const copy = el("button", "", t("명령 복사", "Copy command"), bar);
    copy.type = "button";
    copy.setAttribute("aria-live", "polite");
    copy.onclick = async () => {
      try {
        await window.navigator.clipboard.writeText(command);
        copy.textContent = t("복사됨", "Copied");
      } catch {
        window.getSelection?.()?.selectAllChildren(text);
        copy.textContent = t("직접 복사하세요", "Copy manually");
      }
    };
    if (!confirmed)
      el("p", "", t("본인 역할(my_role)과 확인한 결과(outcome)를 JSON으로 작성하세요. 현재 버전으로 recap review --stdin을 실행하고, 확인이 끝나면 --state confirmed를 사용하세요.",
        "Write your role (my_role) and verified outcome (outcome) as JSON. Use the current revision with recap review --stdin. Add --state confirmed only after review."), panel);
    if (!credit)
      el("p", "", t("분기·연간 실적으로 집계하려면 귀속 월(credit_period)을 YYYY-MM 형식으로 지정하세요.",
        "Set credit_period to YYYY-MM to count the case in quarterly and annual results."), panel);
    else if (confirmed)
      el("p", "", t("이 사례는 비공개로 확정됐습니다. 제출용 문장은 recap approve에서 따로 검토하세요.",
        "This case is confirmed privately. Review any public wording separately with recap approve."), panel);
  }
  function caseArticle(item, parent) {
    const section = el("article", "case", null, parent);
    tone(section, topics.artwork(item.group_topic || item.topic));
    const meta = el("div", "meta", null, section);
    el("b", "kind", t(...changes[item.change]), meta);
    el("span", "", topics.context(item), meta).title = item.topic;
    el("span", "review", t(states[item.review_state], englishStates[item.review_state]), meta);
    el("h4", "", item.title, section);
    sourceButtons(item, section);
    function pair(key, value) {
      if (!value) return;
      el("strong", "", key, section);
      el("p", "", value, section);
    }
    if (item.previous_outcome && item.previous_outcome !== item.confirmed_outcome)
      pair(t("이전 확정 결과", "Previously confirmed"), item.previous_outcome);
    pair(t("확정 결과", "Confirmed outcome"), item.confirmed_outcome);
    if (!item.confirmed_outcome && item.fields?.outcome)
      pair(t("검토 중인 결과", "Draft outcome"), item.fields.outcome);
    if (item.excerpt) pair(t("원문 발췌", "Source excerpt"), item.excerpt);
    if (item.verification_changed && item.previous_verification)
      pair(
        t("검증 단계 변경", "Verification change"),
        item.previous_verification + " → " + (item.fields.verification || "—"),
      );
    if (item.suggestion) pair(t("검토 제안", "Suggested review"), t(...suggestions[item.suggestion]));
    const label = item.credit_period || t("미지정", "Unassigned");
    el(
      "p",
      "attribution",
      t("최초 기록 ", "First record ") +
        item.origin_period +
        t(" · 귀속 월 ", " · Credit month ") +
        label +
        (item.credited_here
          ? data.annual
            ? t(" · 올해 실적", " · Credited this year")
            : t(" · 이번 분기 실적", " · Credited this quarter")
          : ""),
      section,
    );
    const info = el("details", "", null, section);
    el("summary", "", t("사례 문서와 근거 ", "Case and sources ") + item.sources.length, info);
    for (const field of item.document) {
      el("strong", "", t(fieldLabels[field.section], field.section.replaceAll("_", " ")), info);
      el("p", "", field.text, info);
    }
    for (const id of item.sources) {
      const tag = item.changed_sources.includes(id)
        ? t("재검토", "Changed")
        : item.added_sources.includes(id)
          ? t("추가 근거", "Added evidence")
          : t("원문", "Source");
      el("code", "", tag + " · " + item.source_dates[id] + " · " + id, info);
    }
    el("code", "", t("사례 버전 ", "Revision ") + item.revision, info);
    reviewGuide(item, section);
  }
  function annualDetails(year, parent) {
    function block(title) {
      const section = el("article", "case", null, parent);
      el("h4", "", title, section);
      return section;
    }
    const scope = block(t("검토 범위", "Coverage"));
    el(
      "p",
      "",
      year.year +
        " · " +
        t(
          "기록 " + year.recorded_months + "개월 · 미확인 " + year.unknown_months.length + "개월",
          year.recorded_months + " months with records · " + year.unknown_months.length + " unknown",
        ),
      scope,
    );
    el(
      "p",
      "",
      t(
        "근거는 사례·후보의 중복을 뺀 원문과 직접 지정한 증빙을 합한 수입니다. 미확인 월에는 실적 유무를 판단하지 않습니다.",
        "Evidence counts distinct case and candidate sources plus manual references. Unknown months have no assumed outcome.",
      ),
      scope,
    );
    if (year.representative_ids.length) {
      const featured = block(t("대표 사례와 후보", "Featured cases and candidates"));
      featured.classList.add("annual-picks");
      for (const id of year.representative_ids) {
        const item = data.portfolio.cases.find((c) => c.case_id === id);
        const pick = el("details", "", null, featured);
        const title = topics.context(item) + " · " + item.title;
        el("summary", "", title, pick);
        caseArticle(item, pick);
      }
    }
    if (year.top_projects.length) {
      const projects = block(data.grouped ? t("후보가 많은 그룹", "Groups by candidate count")
        : t("후보가 많은 프로젝트", "Projects by candidate count"));
      for (const p of year.top_projects)
        el(
          "p",
          "",
          topics.name(p.topic) + " · " + number(p.candidates) + t("건", " candidates"),
          projects,
        );
    }
    if (!year.statements.length)
      el(
        "p",
        "quiet",
        t(
          "올해에 귀속된 확정 사례가 없습니다. 전체 탭에서 후보와 근거를 검토하세요.",
          "No confirmed cases credited this year. Check candidates and sources under All.",
        ),
        parent,
      );
    for (const s of year.statements) {
      const article = block(topics.context(s));
      for (const [title, value] of [
        [t("커리어 문장", "Career statement"), s.career_statement],
        [t("내 역할", "My role"), s.role],
        [t("판단이 바뀐 계기", "Turning point"), s.turning_point],
        [t("내 판단", "Decision"), s.decision],
      ]) {
        if (!value) continue;
        el("strong", "", title, article);
        el("p", "", value, article);
      }
      el("code", "", t("사례 ", "Case ") + s.case_id, article);
      el("code", "", t("근거 ", "Evidence ") + s.sources.join(" · "), article);
    }
    for (const m of year.metrics) {
      const article = block(m.metric + " · " + t("합계", "Total"));
      el("p", "", m.before + " → " + m.after + " " + m.unit, article);
      for (const k of ["baseline", "conditions", "sample_size", "exclusions"])
        if (m[k]) el("p", "", t(fieldLabels[k], k.replaceAll("_", " ")) + " · " + m[k], article);
      el("code", "", t("사례 ", "Cases ") + m.case_ids.join(" · "), article);
    }
    if (year.manual_sources.length) {
      const sources = block(t("직접 지정한 증빙", "Manual references"));
      for (const ref of year.manual_sources)
        el("p", "", ref.date + " · " + ref.topic + " · " + ref.source, sources);
    }
    if (year.corrections.length) {
      const updates = block(t("원문 정정", "Source corrections"));
      for (const link of year.corrections)
        el("code", "", link.date + " · " + link.source_id + " → " + link.superseded_by, updates);
    }
  }
  $("portfolio").onclick = () => {
    const review = data.portfolio;
    const dialog = $("drawer");
    tone(dialog, { color: 0 });
    $("drawer-label").textContent = fullLabel(current);
    $("drawer-title").textContent = reviewTitle();
    const host = $("entries");
    host.replaceChildren();
    el(
      "p",
      "attribution",
      t(
        "귀속 월을 지정한 확정 사례만 실적으로 집계합니다.",
        "Only confirmed cases with a credit month count toward totals.",
      ),
      host,
    );
    const tabs = el("div", "tabs", null, host);
    const results = el("div", "results", null, host);
    if (data.annual) {
      const tab = el("button", "", t("연간 요약", "Overview"), tabs);
      tab.onclick = () => {
        for (const b of tabs.children) b.setAttribute("aria-pressed", String(b === tab));
        results.replaceChildren();
        host.scrollTop = 0;
        annualDetails(data.annual, results);
      };
    }
    const filters = [
      [t("전체", "All"), () => true],
      [t("확정 실적", "Credited"), (c) => c.credited_here],
      [
        t("변경·재검토", "Changes"),
        (c) => ["updated", "verification_changed", "needs_review"].includes(c.change),
      ],
    ];
    for (const [label, matches] of filters) {
      const rows = review.cases.filter(matches);
      const tab = el("button", "", label + " " + rows.length, tabs);
      tab.onclick = () => {
        for (const b of tabs.children) b.setAttribute("aria-pressed", String(b === tab));
        results.replaceChildren();
        host.scrollTop = 0;
        if (!rows.length) el("p", "quiet", t("해당하는 사례가 없습니다.", "No matching cases."), results);
        const list = el("div", "", null, results);
        const more = el("button", "load", t("다음 20건 더 보기", "Next 20"), results);
        let start = 0;
        more.onclick = () => {
          rows.slice(start, start + 20).forEach((c) => caseArticle(c, list));
          start += 20;
          more.hidden = start >= rows.length;
        };
        more.onclick();
      };
    }
    tabs.children[0].onclick();
    dialog.showModal();
  };
  function details(g, focus, showAll = false) {
    if (g.group !== undefined && !focus && !showAll) return grouping.enter(g.group);
    const dialog = $("drawer");
    tone(dialog, g);
    $("drawer-label").textContent = g.group !== undefined ? t("그룹", "Group") : g.topic;
    $("drawer-title").textContent = g.name;
    const host = $("entries");
    host.replaceChildren();
    if (mode === "map") monthBars(g, host, true);
    const tabbar = el("div", "tabs", null, host);
    const all = el("button", "", t("전체 후보 ", "All candidates ") + number(g.rows.length), tabbar);
    const picks = el("button", "", t("대표 후보 ", "Highlights ") + g.picks.length);
    tabbar.prepend(picks);
    const box = el("div", "results", null, host);
    function show(more) {
      picks.setAttribute("aria-pressed", String(!more));
      all.setAttribute("aria-pressed", String(more));
      const rows = more
        ? [...g.rows].sort(
            (a, b) =>
              Number(b.review_state === "needs_review") - Number(a.review_state === "needs_review") ||
              b.date.localeCompare(a.date),
          )
        : g.picks;
      box.replaceChildren();
      if (!rows.length) el("p", "quiet", t("선별된 대표 후보가 없습니다.", "No highlights selected."), box);
      let count = 0;
      const list = el("div", "", null, box);
      const moreBtn = el("button", "load", t("다음 20건 더 보기", "Next 20"), box);
      moreBtn.onclick = () => {
        rows.slice(count, count + 20).forEach((row) => {
          const item = el("article", row === focus ? "selected" : "", null, list);
          const meta = el("div", "meta", null, item);
          decorate(meta, row);
          if (row.group_topic) el("span", "", topics.context(row), meta).title = row.topic;
          if (row.review_state !== "confirmed")
            el("span", "review", t(states[row.review_state], englishStates[row.review_state]), meta);
          el("h4", "", row.title, item);
          sourceButtons(row, item);
          if (row.fields?.outcome || row.excerpt) el("p", "", row.fields?.outcome || row.excerpt, item);
          const info = el("details", "", null, item);
          el(
            "summary",
            "",
            row.selection_reasons
              ? t("선정 이유와 근거", "Selection and sources")
              : t("근거 보기", "Sources"),
            info,
          );
          if (row.selection_reasons)
            el(
              "p",
              "why",
              row.selection_reasons.map((k) => t(reasons[k], englishReasons[k]) || k).join(" · "),
              info,
            );
          for (const [key, val] of Object.entries(row.fields || {})) {
            if (key === "outcome" || !val) continue;
            el("strong", "", t(fieldLabels[key] || key, key.replaceAll("_", " ")), info);
            el("p", "", val, info);
          }
          el(
            "code",
            "",
            t("원문 ID ", "Source ID ") +
              (row.sources || [row.source_id]).join(", ") +
              t(" · 버전 ", " · Revision ") +
              row.revision,
            info,
          );
          reviewGuide(row, item);
        });
        count += 20;
        moreBtn.hidden = count >= rows.length;
      };
      moreBtn.onclick();
      host.scrollTop = 0;
    }
    picks.onclick = () => show(false);
    all.onclick = () => show(true);
    show(showAll || !g.picks.length);
    dialog.showModal();
    const selected = box.querySelector(".selected");
    if (selected) selected.scrollIntoView({ block: "center" });
  }
  $("close").onclick = () => $("drawer").close();
  $("drawer").onclick = (e) => {
    if (e.clientX < $("drawer").getBoundingClientRect().left && e.target === $("drawer")) $("drawer").close();
  };
  function updateArrows() {
    const max = board.scrollWidth - board.clientWidth;
    $("arrows").hidden = mode !== "kanban" || max <= 1;
    $("back").disabled = board.scrollLeft <= 1;
    $("forward").disabled = board.scrollLeft >= max - 1;
  }
  function slide(dir) {
    const lane = board.querySelector(".lane");
    if (lane)
      board.scrollBy({
        left: dir * (lane.offsetWidth + 14),
        behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "instant" : "smooth",
      });
  }
  $("back").onclick = () => slide(-1);
  $("forward").onclick = () => slide(1);
  board.onscroll = updateArrows;
  window.addEventListener("resize", updateArrows);
  function hilite(g) {
    if (active) {
      active.tile?.classList.remove("lit");
      active.row?.classList.remove("lit");
    }
    active = g;
    if (g) {
      g.tile?.classList.add("lit");
      g.row.classList.add("lit");
    } else $("tip").hidden = true;
  }
  function wire(b, g) {
    tone(b, g);
    b.setAttribute("aria-label", g.description);
    if (!homeMode && g.group === undefined) b.setAttribute("aria-haspopup", "dialog");
    b.onpointerenter = () => hilite(g);
    b.onpointerleave = () => hilite(null);
    b.onfocus = () => hilite(g);
    b.onblur = () => hilite(null);
    b.onclick = () => {
      hilite(null);
      if (g.group !== undefined) grouping.enter(g.group);
      else if (homeMode) drill(g.path, grouping.byTopic() || g.path.length === trail.length);
      else details(g);
    };
    if (g.tile === b)
      b.onpointermove = (e) => {
        if (e.pointerType !== "mouse") return;
        const tip = $("tip");
        tip.textContent = g.description;
        tip.hidden = false;
        tip.style.left = Math.max(6, Math.min(innerWidth - tip.offsetWidth - 8, e.clientX + 15)) + "px";
        tip.style.top = Math.max(6, Math.min(innerHeight - tip.offsetHeight - 8, e.clientY + 17)) + "px";
      };
  }
  function symbolTile(b, g) {
    b.className = "tile symbol";
    b.replaceChildren();
    mark(b, g);
  }
  function fillTile(g, x, y, w, h) {
    const b = el("button", "tile", null, $("map"));
    Object.assign(b.style, { left: x + "px", top: y + "px", width: w + "px", height: h + "px" });
    g.tile = b;
    wire(b, g);
    const short = g.name;
    if (w < 86 || h < 46) {
      symbolTile(b, g);
      return;
    }
    if (w < 174 || h < 113) {
      b.classList.add("mini");
      mark(b, g);
      const font = Math.min(
        16,
        (w - 15) / Array.from(short).reduce((n, s) => n + (s.charCodeAt(0) > 255 ? 1 : 0.6), 0),
      );
      if (font >= 10.5) el("strong", "short", short, b).style.fontSize = font + "px";
      else return symbolTile(b, g);
      if (h >= 76) el("span", "", pct(g.share), b);
      if (h >= 105 && w > 100) el("small", "", quantity(g.count), b);
      return;
    }
    const wide = w >= 247 && h >= 202;
    b.classList.add(wide ? "wide" : "mid");
    const head = el("div", "map-head", null, b);
    const title = el("h3", "", short.replaceAll("/", "/\u200b"), head);
    const font = Math.min(wide ? 25 : 18, Math.max(15, (w - (wide ? 92 : 24)) / (short.length * 0.57)));
    title.style.fontSize = font + "px";
    mark(head, g);
    const info = el("div", "map-info", null, b);
    el("strong", "", pct(g.share), info);
    el("span", "", quantity(g.count), info);
    if (wide && h >= 300 && g.picks.length) {
      const pick = el("div", "featured", null, b);
      const row = g.picks[0];
      const tag = el("span", "", null, pick);
      icon(tag, "mark");
      el("span", "", (row.date ? date(row.date) : "") + (homeMode ? t(" · 최근 기록", " · Latest") : t(" · 대표 후보", " · Highlight")), tag);
      el("div", "", headline(row, g), pick);
    }
    if (wide && h >= 210) monthBars(g, b);
    if (!wide && h > 184 && w >= 190) monthBars(g, b);
    if (wide && h >= 406) {
      const foot = el("div", "tile-link", null, b);
      el("span", "", cta(g), foot);
      icon(foot, "arrow");
    }
  }
  function drawMap() {
    if (page.hidden || $("panorama").hidden || !data) return;
    hilite(null);
    const map = $("map");
    map.replaceChildren();
    const { width, height } = map.getBoundingClientRect();
    if (width && height) layoutTopicMap(plots, 0, 0, width, height, fillTile);
    // Keep the full name accessible through the project list when the tile is too small.
    for (const g of plots) {
      const b = g.tile;
      if (!b) continue;
      if (b.scrollHeight > b.clientHeight + 2 || b.scrollWidth > b.clientWidth + 2) {
        symbolTile(b, g);
      }
    }
  }
  function distribution() {
    plots = compute();
    $("map").replaceChildren();
    $("list").replaceChildren();
    for (const g of plots) {
      const b = el("button", "project-item", null, $("list"));
      g.row = b;
      wire(b, g);
      el("span", "idx", String(g.rank).padStart(2, "0"), b);
      const badge = el("span", "badge", null, b);
      mark(badge, g);
      el("span", "p-name", g.name, b).title = g.name;
      el("strong", "", pct(g.share), b);
    }
    drawMap();
  }
  function render() {
    if (!data || page.hidden) return;
    grouping.controls(false);
    const isMap = mode === "map";
    hilite(null);
    board.replaceChildren();
    board.hidden = isMap;
    $("panorama").hidden = !isMap || !groups.length;
    $("filter-choice").hidden = isMap;
    $("area-choice").hidden = !isMap;
    board.className = mode;
    const visible = groups.filter((g) => isMap || !$("project").value || $("project").value === g.topic);
    board.classList.toggle("single", visible.length === 1);
    $("count").textContent = visible.length;
    $("grid").setAttribute("aria-pressed", String(mode === "grid"));
    $("kanban").setAttribute("aria-pressed", String(mode === "kanban"));
    $("map-mode").setAttribute("aria-pressed", String(isMap));
    if (isMap) distribution();
    else visible.forEach((g) => (mode === "grid" ? compact : lane)(g, board));
    $("no-entries").hidden = visible.length > 0;
    $("no-entries").textContent = t(
      "결산 대상인 후보가 없습니다. 기간과 결산 포함 설정을 확인하세요.",
      "No candidates. Check the selected period and recap permissions.",
    );
    if (setup.summary(current, data)) $("no-entries").hidden = true;
    $("caption").textContent = isMap
      ? (dayMode()
          ? t(
              "면적은 프로젝트별 기록일 비중입니다. 같은 날 여러 프로젝트에 기록할 수 있습니다.",
              "Area counts each active day once per project. Projects may share days.",
            )
          : t(
              "면적은 전체 후보 중 각 프로젝트의 비중입니다.",
              "Area shows each project’s share of candidates.",
            )) +
        t(
          " 프로젝트를 선택하면 월별 비중과 대표 후보를 볼 수 있습니다.",
          " Select a project to see monthly shares and highlights.",
        )
      : (overview(current)
          ? t("월별 대표 후보를 모았습니다.", "Highlights are collected from each month.")
          : t("프로젝트당 최대 3건을 선별합니다.", "Up to three highlights per project.")) +
        t(" 직접 검토한 사례만 확정으로 표시합니다.", " Only cases you confirm count as confirmed.");
    if (data.grouped || !grouping.byProject()) {
      const total = groups.reduce((n, g) => n + g.rows.length, 0);
      const selection = data.grouped
        ? t("그룹별로 매월 최대 3건을 대표 후보로 선별합니다.", "Up to three highlights per group each month.")
        : t("프로젝트별로 매월 최대 3건을 대표 후보로 선별합니다.", "Up to three highlights per project each month.");
      $("caption").textContent = t("후보 " + number(total) + "건 · ", number(total) + " candidates · ") +
        selection + (isMap && dayMode() ? t(" 각 항목에서 같은 날은 한 번만 셉니다.", " Days count once within each item.") : "");
    }
    board.scrollLeft = 0;
    $("caption").hidden = !groups.length;
    updateArrows();
    updateUrl();
  }
  function updateUrl() {
    const params = new URLSearchParams({ period: current });
    if (mode !== viewFor(current)) params.set("view", mode);
    if (mode === "map" && dayMode()) params.set("area", "days");
    window.history.replaceState(null, "", localizedPath("/recap?" + params));
  }
  const wrapped = createWrapped({
    $,
    el,
    t,
    icon,
    mark,
    tone,
    topics,
    number,
    label,
    fullLabel,
    report: () => data,
    groups: () => data.grouped ? recapBuckets(true) : groups,
    check: host.check,
    change: async (period) => {
      await load(period);
      return data?.period === period;
    },
  });
  let sourceRequest = 0;
  const reader = $("source-reader");
  function closeSource() {
    sourceRequest++;
    if (reader.open) reader.close();
    $("source-body").replaceChildren();
    $("source-label").textContent = "";
  }
  $("source-close").onclick = closeSource;
  reader.onclose = () => { if (!reader.open) closeSource(); };
  reader.onclick = (event) => { if (event.target === reader) closeSource(); };
  async function readSource(sid, label) {
    const id = ++sourceRequest;
    const body = $("source-body");
    $("source-label").textContent = label;
    $("source-close").setAttribute("aria-label", t("닫기", "Close"));
    body.textContent = t("불러오는 중…", "Loading…");
    if (!reader.open) reader.showModal();
    body.scrollTop = 0;
    try {
      const res = await fetch("/api/source?id=" + encodeURIComponent(sid), { cache: "no-store" });
      if (!res.ok) throw Error();
      const source = await res.json();
      if (id !== sourceRequest || !reader.open || !host.check(source)) return;
      body.innerHTML = host.markdown(source.content, source.path);
    } catch {
      if (id === sourceRequest) body.textContent = t(
        "원문이 변경되었거나 열 수 없습니다. 색인을 갱신해 주세요.",
        "This record changed or is unavailable. Refresh the index.",
      );
    }
  }
  function sourceButtons(row, parent) {
    const ids = row.sources || [row.source_id];
    ids.forEach((sid, i) => {
      if (!sid) return;
      const label = t("원문 보기", "Read source") + (ids.length > 1 ? " " + (i + 1) : "");
      el("button", "read-source", label, parent).onclick = () => readSource(sid, row.title);
    });
  }

  let homeMode = false;
  // Search terms stay in memory. Only calendar periods belong in URLs.
  let homeFilter = null;
  let trail = [];
  function setHome(on) {
    homeMode = on;
    page.classList.toggle("home", on);
    page.classList.remove("leaf");
    $("explore").hidden = $("feed").hidden = !on;
    $("modes").hidden = $("prev").hidden = $("next").hidden = on;
    if (on) {
      page.classList.remove("yearly");
      $("year-flow").hidden = $("portfolio").hidden = $("notice").hidden = true;
      $("arrows").hidden = $("filter-choice").hidden = board.hidden = true;
    }
  }
  function home(lang) {
    clear();
    language = lang;
    setHome(true);
    direct = false;
    trail = [];
    current = localMonth();
    mode = "map";
    $("documents-page").hidden = true;
    page.hidden = $("screen").hidden = false;
    $("waiting").hidden = true;
    $("area").value = "count";
    const periods = new Set();
    for (const { date: d } of host.rows()) {
      if (!valid(d.slice(0, 7))) continue;
      const y = d.slice(0, 4);
      periods.add(y);
      periods.add(y + "-Q" + Math.ceil(Number(d.slice(5, 7)) / 3));
      periods.add(d.slice(0, 7));
    }
    el("option", "", "", $("period")).value = "";
    for (const p of [...periods].sort().reverse()) el("option", "", fullLabel(p), $("period")).value = p;
    const fromUrl = new URLSearchParams(window.location.search).get("period");
    const previous = homeFilter?.period ?? (window.location.pathname === "/" && valid(fromUrl) ? fromUrl : "");
    if (previous && !periods.has(previous)) el("option", "", fullLabel(previous), $("period")).value = previous;
    $("period").value = previous;
    $("find-record").value = homeFilter?.query || "";
    renderHome();
    page.scrollTop = 0;
  }
  let direct = false;
  function drill(path, onlyDirect = false) {
    direct = onlyDirect;
    trail = path;
    renderHome();
    $("explore").scrollIntoView({ block: "start" });
    $("crumbs").children[0].focus({ preventScroll: true });
  }
  function matchesPeriod(d, p) {
    if (!quarter(p)) return d.startsWith(p);
    return d.startsWith(p.slice(0, 4)) && Math.ceil(Number(d.slice(5, 7)) / 3) === Number(p.at(-1));
  }
  function renderHome() {
    grouping.sync();
    translate();
    document.title = "Agent2Topic · " + t("대시보드", "Dashboard");
    $("period-label").textContent = t("기록 탐색", "Explore");
    $("period").setAttribute("aria-label", t("기록 기간", "Record period"));
    $("period").title = $("period").getAttribute("aria-label");
    for (const opt of $("period").children) opt.textContent = opt.value ? fullLabel(opt.value) : t("전체 기간", "All time");
    $("area").options[0].textContent = t("기록 수 기준", "By records");
    const input = $("find-record");
    input.placeholder = t("제목, 주제, 날짜 검색", "Search titles, topics, dates");
    input.setAttribute("aria-label", input.placeholder);
    const terms = input.value.trim().toLowerCase().split(/\s+/);
    const period = $("period").value;
    const changedPeriod = homeFilter?.period !== period;
    homeFilter = {period, query: input.value};
    if (changedPeriod || window.location.pathname !== "/")
      window.history.replaceState(null, "", localizedPath(period ? "/?period=" + period : "/"));
    if (setup.start(true)) return;
    $("caption").hidden = false;
    setup.summary(period, null);
    const recent = Array.from($("period").children).find(o=>o.value?.length===7 && !o.value.includes("-Q"))?.value;
    dashboard.controls(period,true,recent);
    const rows = host.rows().filter((r) =>
      matchesPeriod(r.date, period) && grouping.inside(r.category) && trail.every((part, i) => r.category[i] === part) &&
      (!direct || r.category.length === trail.length) &&
      (!terms[0] || terms.every((term) => [r.title, r.date, ...r.category, ...grouping.terms(r.category)]
        .join(" ").toLowerCase().includes(term)))
    ).sort((a, b) => b.date.localeCompare(a.date));
    const crumbs = $("crumbs");
    crumbs.replaceChildren();
    grouping.crumbs(crumbs, () => drill([]));
    for (let i = trail.length === 1 ? 1 : 2; i <= trail.length; i++) {
      el("span", "", "›", crumbs);
      const label = i === 2 ? grouping.projectName(trail) : trail[i - 1];
      el("button", "", label, crumbs).onclick = () => drill(trail.slice(0, i), false);
    }
    $("home-heading").textContent = trail.length ? (trail.length === 2 ? grouping.projectName(trail) : trail.at(-1))
      : grouping.context() || grouping.rootTitle();
    if (direct) el("span", "", t("직접 기록", "Direct records"), crumbs);
    const dates = [...new Set(rows.map((r) => r.date).filter(Boolean))];
    $("home-stats").textContent = quantity(rows.length, false) +
      (dates.length ? "   ·   " + quantity(dates.length, true) + "   ·   " + dates.at(-1) + " – " + dates[0] : "");
    const buckets = new Map();
    const depth = trail.length ? trail.length + 1 : 2;
    const hasChildren = !direct && (!trail.length || rows.some((r) => r.category.length > trail.length));
    if (hasChildren) for (const row of rows) {
      const path = row.category.slice(0, depth);
      const topic = path.join("/");
      const item = !trail.length ? grouping.root(row.category) :
        { path, name: path.length === trail.length ? t("이 주제에 직접 기록", "Direct records") : path.at(-1),
          topic, ...identity(topic) };
      if (!buckets.has(item.topic)) buckets.set(item.topic, { ...item, rows: [], picks: [row] });
      buckets.get(item.topic).rows.push(row);
    }
    groups = [...buckets.values()];
    dashboard.summary(rows, grouping.atGroups() ? groups.length : undefined);
    grouping.separate(groups);
    const months = [...new Set(dates.map((d) => d.slice(0, 7)))].slice(0, 12).reverse();
    data = { entries: rows, annual: true, month_counts: Object.fromEntries(months.map((m) => [m, 0])) };
    grouping.controls(true, !!trail.length);
    $("count").textContent = groups.length;
    $("panorama").hidden = $("area-choice").hidden = !groups.length;
    page.classList.toggle("leaf", !groups.length);
    $("no-entries").hidden = !!rows.length;
    $("no-entries").textContent = t("이 조건에 맞는 기록이 없습니다.", "No matching records.");
    distribution();
    renderFeed(rows);
    $("caption").textContent = t("열람 가능한 기록 전체를 표시합니다. 결산에는 포함 설정이 적용됩니다.",
      "Shows all visible records. Recaps follow your inclusion settings.");
  }
  function renderFeed(rows) {
    const feed = $("feed");
    feed.replaceChildren();
    if (!rows.length) return;
    el("h2", "", t("최근 기록", "Recent records"), feed);
    const list = el("div", "records", null, feed);
    const more = el("button", "load", t("더 보기", "Show more"), feed);
    let cursor = 0;
    more.onclick = () => {
      for (const row of rows.slice(cursor, cursor + 18)) {
        const b = el("button", "record", null, list);
        const topic = row.category.slice(0, 2).join("/");
        const badge = el("span", "badge", null, b);
        const g = identity(topic);
        tone(b, g);
        mark(badge, g);
        const info = el("span", "", null, b);
        el("small", "", [grouping.projectName(row.category), ...row.category.slice(2)].join(" / "), info);
        el("strong", "", row.title || row.date, info);
        el("time", "", row.date, b);
        b.onclick = () => readSource(row.source_id, row.title);
      }
      cursor += 18;
      more.hidden = cursor >= rows.length;
    };
    more.onclick();
  }
  $("find-record").oninput = renderHome;
  function selectPeriod(p) {
    if (!homeMode) return load(p);
    if (p && !Array.from($("period").children).some(opt => opt.value === p))
      el("option", "", fullLabel(p), $("period")).value = p;
    $("period").value = p;
    renderHome();
  }
  const dashboard = createDashboard({$, t, el, icon, number, label, fullLabel, quantity, localMonth, shift,
    open: y => load(y, "map", "", true), select: selectPeriod});
  $("nav-home").onclick = () => home(language);
  $("switch-section").onclick = () => {
    if (homeMode) return open(language, $("period").value ? "?period=" + $("period").value : "");
  };
  function clearResults() {
    setup.reset();
    dashboard.reset();
    grouping.reset();
    if ($("group-editor").open) $("group-editor").close();
    closeSource();
    for (const id of ["crumbs", "feed", "home-heading", "home-stats"]) $(id).replaceChildren();
    $("find-record").value = "";
    wrapped.clear();
    if ($("drawer").open) $("drawer").close();
    hilite(null);
    data = null;
    plots = [];
    groups = [];
    for (const id of [
      "entries",
      "year-flow",
      "portfolio",
      "board",
      "map",
      "list",
      "project",
      "drawer-label",
      "drawer-title",
      "tip",
      "notice",
      "metrics",
      "activity",
      "time",
      "caption",
    ])
      $(id).replaceChildren();
    $("screen").hidden = true;
  }
  function clear() {
    request++;
    clearResults();
    $("period").replaceChildren();
    page.hidden = true;
  }
  async function load(period, view = viewFor(period), project = "", introduce = false) {
    const id = ++request;
    setHome(false);
    clearResults();
    current = period;
    mode = view;
    translate();
    updateUrl();
    page.scrollTop = 0;
    if (setup.start(false)) return;
    $("waiting").hidden = false;
    $("waiting").textContent = t("결산 기록을 확인하고 있습니다.", "Loading recap…");
    try {
      const response = await fetch("/api/recap?period=" + encodeURIComponent(period), { cache: "no-store" });
      if (!response.ok) throw Error();
      const report = await response.json();
      if (id !== request || page.hidden || !host.check(report)) return;
      if (report.period !== period || report.entries.length !== report.candidate_count) throw Error();
      data = report;
      organize();
      fillPeriodOptions();
      fillProjects(project);
      summary();
      $("waiting").hidden = true;
      $("screen").hidden = false;
      render();
      if (introduce && report.edition?.status === "opened" && report.rewind_counts?.active_days) wrapped.introduce();
    } catch {
      if (id !== request || page.hidden) return;
      clearResults();
      $("waiting").hidden = false;
      $("waiting").textContent = t(
        "결산을 열지 못했습니다. 기간과 색인을 확인하세요.",
        "Unable to load the recap. Check the period and index.",
      );
      el("button", "load", t("다시 시도", "Retry"), $("waiting")).onclick = () => load(period, view, project, introduce);
    }
  }
  function open(lang, search = "") {
    language = lang;
    const query = new URLSearchParams(search);
    const period = valid(query.get("period")) ? query.get("period") : localMonth();
    const requested = query.get("view");
    $("area").value = query.get("area") === "days" ? "days" : "count";
    $("documents-page").hidden = true;
    page.hidden = false;
    return load(period, ["grid", "kanban", "map"].includes(requested) ? requested : viewFor(period),
      "");
  }
  $("documents").onclick = () => {
    clear();
    return host.documents();
  };
  $("recap-lang").onclick = () => {
    language = host.language();
    dashboard.reset();
    if (homeMode) return renderHome();
    translate();
    if (!data) return load(current, mode);
    organize();
    fillProjects($("project").value);
    summary();
    render();
  };
  $("recap-refresh").onclick = () => homeMode || !$("welcome").hidden ? host.refresh() : load(current, mode, $("project").value, false);
  $("prev").onclick = () => selectPeriod(shift(homeMode ? $("period").value : current, -1));
  $("next").onclick = () => selectPeriod(shift(homeMode ? $("period").value : current, 1));
  $("period").onchange = () => homeMode ? renderHome() : load($("period").value);
  $("project").onchange = render;
  $("area").onchange = () => homeMode ? renderHome() : render();
  for (const [id, value] of [
    ["grid", "grid"],
    ["kanban", "kanban"],
    ["map-mode", "map"],
  ]) {
    $(id).onclick = () => {
      mode = value;
      render();
    };
  }
  if (typeof ResizeObserver !== "undefined") new ResizeObserver(drawMap).observe($("map"));
  else window.addEventListener("resize", drawMap);
  return { open, home, clear };
}
