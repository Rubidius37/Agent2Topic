/* A private flipbook. Public previews and downloads come only from the server's allowlist. */
function createWrapped({
  $,
  el,
  t,
  icon,
  mark,
  tone,
  topics: labels,
  number,
  label,
  fullLabel,
  report,
  groups,
  check,
  change,
}) {
  const dialog = $("wrapped"),
    body = $("w-body"),
    nav = $("w-nav"),
    range = $("w-range");
  let pages = [],
    videoUrl,
    introFrame,
    rendering,
    page = 0,
    generation = 0,
    publicView = false,
    focusMonth;
  const duration = 6000;
  let playing = false,
    timer = null,
    revealTimer = null,
    showAnswer = null,
    started = 0,
    elapsed = 0,
    play,
    track;
  function pause() {
    if (revealTimer !== null) clearTimeout(revealTimer);
    revealTimer = null;
    if (timer !== null) clearTimeout(timer);
    timer = null;
    if (playing) elapsed += Date.now() - started;
    playing = false;
    if (play) sync();
  }
  function sync() {
    if (!play) return;
    const action = playing ? t("일시정지", "Pause") : t("재생", "Play");
    play.title = action;
    play.setAttribute("aria-label", action);
    play.replaceChildren();
    icon(play, playing ? "pause" : "play");
    body.classList.toggle("playing", playing);
    if (track) {
      track.style.transition = "none";
      track.style.width = (100 * (page + Math.min(1, elapsed / duration))) / pages.length + "%";
      if (playing) {
        track.getBoundingClientRect();
        track.style.transition = "width " + Math.max(0, duration - elapsed) + "ms linear";
        track.style.width = (100 * (page + 1)) / pages.length + "%";
      }
    }
  }
  function start() {
    if (playing || pages.length < 2 || publicView) return;
    if (elapsed >= duration && page === pages.length - 1) {
      page = 0;
      draw();
    }
    playing = true;
    started = Date.now();
    sync();
    if (showAnswer) revealTimer = setTimeout(showAnswer, Math.max(0, 1900 - elapsed));
    timer = setTimeout(() => {
      timer = null;
      playing = false;
      if (page === pages.length - 1) {
        elapsed = duration;
        sync();
        return;
      }
      page++;
      draw();
      start();
      if (dialog.open && !document.activeElement?.closest?.("#w-range, #w-close")) play.focus();
    }, duration - elapsed);
  }
  function toggle() {
    if (playing) pause();
    else start();
  }
  document.addEventListener?.("visibilitychange", () => {
    if (document.hidden) pause();
  });
  function button(parent, cls, name, action) {
    const b = el("button", cls, name, parent);
    b.onclick = action;
    return b;
  }
  function clear() {
    pause();
    showAnswer = null;
    releaseVideo();
    play = track = null;
    generation++;
    pages = [];
    publicView = false;
    if (dialog.open) dialog.close();
    for (const n of [body, nav, range]) n.replaceChildren();
  }
  $("w-close").onclick = clear;
  dialog.oncancel = clear;
  $("wrapped-open").onclick = () => {
    const data = report();
    open(null, !!(data?.annual && data.edition?.status === "opened" && data.rewind_counts?.active_days));
  };
  function open(anchor, filmFirst = false) {
    const data = report();
    if (!data) return;
    focusMonth =
      anchor ||
      Object.keys(data.month_counts)
        .filter((m) => data.month_counts[m])
        .at(-1) ||
      Object.keys(data.month_counts)[0];
    const q = focusMonth.slice(0, 4) + "-Q" + Math.ceil(Number(focusMonth.slice(-2)) / 3);
    range.replaceChildren();
    for (const [p, name] of [
      [focusMonth, t("월간", "Month")],
      [q, t("분기", "Quarter")],
      [focusMonth.slice(0, 4), t("연간", "Year")],
    ]) {
      const tab = button(range, "", name, async () => {
        if (p === data.period) return;
        const active = focusMonth;
        if (await change(p)) open(active);
      });
      tab.title = fullLabel(p);
      tab.setAttribute("aria-pressed", String(p === data.period));
    }
    const title = filmFirst || data.wrapped_stories?.length ? "Agent Rewind" : t("회고 카드", "Recap cards");
    $("card-title").textContent = title;
    dialog.setAttribute("aria-label", title);
    $("w-close").setAttribute("aria-label", t("회고 닫기", "Close recap"));
    if (data.wrapped_stories?.length) {
      pages = [intro, ...data.wrapped_stories.map((fact) => (card) => discoveries(card, fact))];
    } else {
      highlights(data);
    }
    page = 0;
    publicView = false;
    if (filmFirst) activity(true);
    else draw();
    dialog.showModal();
    if (filmFirst) dialog.focus();
    else $("w-close").focus();
    if (!data.annual && window.matchMedia && !window.matchMedia("(prefers-reduced-motion: reduce)").matches) start();
  }
  function highlights(data) {
    const cases =
      data.portfolio?.cases ||
      data.entries.map((r) => ({ ...r, case_id: r.source_id, sources: r.sources || [r.source_id] }));
    const shortlist = new Map(cases.map((c) => [c.case_id, c]));
    const picks = data.annual?.representative_ids || [];
    const chosen = new Set();
    pages = [overview];
    const ranked = groups();
    if (ranked.length) pages.push(card => projects(card, ranked));
    function add(item) {
      if (!item || chosen.has(item.case_id) || pages.length >= 5 || item.review_state === "needs_review")
        return;
      chosen.add(item.case_id);
      pages.push((card) => story(card, item));
    }
    for (const id of picks) add(shortlist.get(id));
    if (data.grouped) {
      // Respect the server's monthly shortlist. Give each group a card before repeating one.
      const eligible = data.portfolio ? cases : cases.filter(c => c.selection_reasons?.length);
      const featured = new Set([...chosen].map(id => shortlist.get(id).group_topic));
      const ordered = [
        ...eligible.filter(c => c.review_state === "confirmed"),
        ...ranked.flatMap(g => g.picks.map(row => shortlist.get(row.source_id))),
      ];
      for (const item of ordered) {
        if (!item || item.review_state === "needs_review" || featured.has(item.group_topic)) continue;
        add(item);
        featured.add(item.group_topic);
      }
      for (const item of ordered) add(item);
      return;
    }
    for (const item of cases) if (item.review_state === "confirmed") add(item);
    for (const g of ranked) if (g.picks.length) add(shortlist.get(g.picks[0].source_id));
  }
  function eyebrow(card, text) {
    const tag = el("div", "w-tag", null, card);
    icon(tag, "lock");
    el("span", "", t("비공개", "Private") + "　/　" + fullLabel(report().period) + "　/　" + text, tag);
  }
  function intro(card) {
    card.classList.add("w-cover");
    eyebrow(card, t("올해의 이야기", "Your year in stories"));
    const art = el("div", "w-art", null, card);
    for (let i = 0; i < 10; i++) el("i", "", null, art).style.setProperty("--i", i);
    const main = el("div", "w-main", null, card);
    const count = report().wrapped_stories.length;
    el("h2", "", t("내 기록에 숨어 있던", "Hidden in your journal"), main);
    el("strong", "w-value", t(count + "개의 이야기", count === 1 ? "1 story" : count + " stories"), main);
    el("p", "", t("기록이 이어지고, 겹치고, 다시 시작된 순간들.", "Patterns in the days you came back."), main);
    button(card, "w-action w-begin", t("첫 번째 이야기", "First story"), () => move(1));
  }
  function discoveries(card, fact) {
    const { kind, topics, dates } = fact;
    const names = topics.map(labels.name);
    const grouped = report().grouped;
    const unit = grouped ? t("그룹", "group") : t("프로젝트", "project");
    const which = grouped ? "그룹은?" : "프로젝트는?";
    const date = (iso) => t(Number(iso.slice(5, 7)) + "월 " + Number(iso.slice(8)) + "일", iso);
    const days = (n) => number(n) + t("일", " days");
    const activityNames = {
      experiment: t("실험", "Experiment"), measurement: t("측정", "Measurement"),
      feature: t("기능 추가", "Feature"), bugfix: t("버그 수정", "Bug fix"),
      decision: t("의사 결정", "Decision"), release: t("배포", "Release"), review: t("검토", "Review"),
    };
    const themes = {
      streak: [0, t("올해의 집념", "On a roll"), t("하루도 빠짐없이 기록한 " + which, "Which " + unit + " had the longest streak?")],
      overtake: [3, t("순위 역전", "A new leader"), t("월간 1위가 바뀐 순간은?", "When did the monthly lead change?")],
      duet: [2, t("올해의 단짝", "In tandem"), t("가장 자주 같은 날 등장한 두 " + which, "Which " + unit + "s shared the most days?")],
      signature: [1, t("기록 습관", "Your signature"), t("어떤 활동이 가장 자주 등장했을까요?", "Which activity appeared on the most days?")],
      crossroads: [9, t("교차점", "Crossroads"), t("하루에 몇 개의 " + unit + "까지 기록했을까요?", "How many " + unit + "s fit in a single day?")],
      return: [5, t("다시 만난 " + unit, "The comeback"), t("가장 긴 공백 뒤에 돌아온 " + which, "What came back after the longest break?")],
      debut: [0, t("새로 등장한 이름", "A late arrival"), t("올해 기록에 뒤늦게 합류한 " + which, "Which " + unit + " made a late entrance this year?")],
    };
    const [color, name, question] = themes[kind];
    card.classList.add("w-discovery");
    tone(card, { color });
    eyebrow(card, name);
    const main = el("div", "w-main", null, card);
    el("h2", "", question, main);
    const reveal = button(main, "w-action w-reveal", t("답 열어보기", "Reveal"), () => {
      pause();
      showAnswer?.();
    });
    icon(reveal, "arrow");
    const answer = el("div", "w-answer", null, main);
    const value = (v) => el("strong", "w-value", v, answer);
    const note = (v) => el("p", "", v, answer);
    function project(i, parent = answer) {
      const line = el("div", "w-name", null, parent);
      mark(line, labels.artwork(topics[i]));
      el("b", "", names[i], line);
      return line;
    }
    function dots(n, total) {
      const strip = el("div", "w-days", null, answer);
      strip.setAttribute("aria-hidden", "true");
      strip.style.setProperty("--columns", Math.min(24, Math.ceil(total / Math.ceil(total / 24))));
      for (let i = 0; i < total; i++) el("i", i < n ? "filled" : "", null, strip);
    }
    if (kind === "streak") {
      project(0);
      value(days(fact.days) + t(" 연속", " straight"));
      dots(fact.days, fact.days);
      note(date(dates[0]) + " – " + date(dates[1]));
    } else if (kind === "overtake") {
      const m = (n) => label(report().period + "-" + String(n).padStart(2, "0"));
      value(m(fact.month));
      const grid = el("div", "w-race", null, answer);
      for (const text of [t("후보 수", "Candidates"), m(fact.month - 1), m(fact.month)])
        el("span", "", text, grid);
      for (const i of [0, 1]) {
        project(i, grid);
        for (const counts of [fact.before, fact.after])
          el("b", counts[i] > counts[1-i] ? "won" : "", number(counts[i]), grid);
      }
      note(t("두 " + unit + " 모두 등장한 연속 두 달의 단독 1위를 비교했어요.",
             "The lead changed between adjacent months with both " + unit + "s present."));
    } else if (kind === "duet") {
      project(0);
      project(1);
      value(t(days(fact.days) + " 중 " + days(fact.shared), fact.shared + " of " + days(fact.days)));
      dots(fact.shared, fact.days);
      note(t("첫 " + unit + "의 기록일 중 두 " + unit + " 모두 등장한 날이에요.",
             "Days with both " + unit + "s out of all days with the first."));
    } else if (kind === "signature") {
      el("div", "w-name", activityNames[fact.activity], answer);
      value(t(days(fact.total) + " 중 " + days(fact.days), fact.days + " of " + days(fact.total)));
      dots(fact.days, fact.total);
      note(t("활동 유형 7개를 비교했어요. 같은 유형은 하루에 한 번만 셌어요.",
             "Seven activity types, each counted once per day."));
    } else if (kind === "crossroads") {
      value(number(fact.count) + t("개", " " + unit + "s"));
      note(date(dates[0]) + (fact.occurrences > 1
        ? t(" 외 " + days(fact.occurrences - 1) + "도 같은 기록이에요.", " · " + days(fact.occurrences) + " tied.")
        : ""));
      const list = el("div", "w-samples", null, answer);
      topics.forEach((_, i) => project(i, list));
      if (fact.count > topics.length) el("b", "", "+" + (fact.count - topics.length), list);
    } else if (kind === "return") {
      project(0);
      value(days(fact.gap) + t(" 공백", " away"));
      note(date(dates[0]) + " → " + date(dates[1]));
      note(t("두 날짜 사이에 이 " + unit + "의 기록이 없었어요.",
             "No records for this " + unit + " between those dates."));
    } else {
      project(0);
      value(date(dates[0]));
      note(t("올해 기록에 처음 등장한 날이에요. 기록일은 " + days(fact.days) + ", 남긴 기록은 " + number(fact.count) + "건이에요.",
             "First seen in this year’s records. " + number(fact.count) + " entries across " + days(fact.days) + "."));
    }
    const evidence = el("details", "w-evidence", null, card);
    el("summary", "", t("기록 예시 보기", "View sample records"), evidence);
    for (const id of fact.examples) {
      const r = report().entries.find((row) => row.source_id === id);
      if (r) el("code", "", [r.date, labels.context(r), r.title, id].join(" · "), evidence);
    }
    el("p", "", t("결산에 포함된 후보 기준입니다. 날짜는 기록을 남긴 날을 뜻합니다.",
                  "Based on eligible candidates. Dates reflect journal entries."), evidence);
    evidence.ontoggle = () => {
      if (evidence.open) {
        pause();
        evidence.scrollIntoView({ block: "nearest" });
      }
    };
    evidence.hidden = answer.hidden = true;
    showAnswer = () => {
      const focused = document.activeElement === reveal;
      reveal.hidden = true;
      answer.hidden = evidence.hidden = false;
      if (focused) evidence.children[0].focus();
      showAnswer = null;
    };
  }
  function overview(card) {
    card.classList.add("w-cover");
    const data = report(),
      series = Object.entries(data.month_counts);
    const active = series.filter(([, v]) => v > 0);
    const first = active[0],
      last = active.at(-1);
    eyebrow(card, t("나의 기록", "My activity"));
    const art = el("div", "w-art", null, card);
    for (let i = 0; i < 10; i++) el("i", "", null, art).style.setProperty("--i", i);
    const main = el("div", "w-main", null, card);
    if (!active.length) {
      el("h2", "", t("이 기간은 아직 빈 페이지예요.", "An open page for now."), main);
      el(
        "p",
        "",
        t(
          "확인할 수 있는 기록이 없습니다. 다른 기간을 선택해 보세요.",
          "No records in scope. Try another period.",
        ),
        main,
      );
      return;
    }
    const compare = active.length >= 2;
    el(
      "h2",
      "",
      compare ? t("월별 기록의 변화", "From first to latest") : t("기록을 남긴 날", "Days in the journal"),
      main,
    );
    const hero = el("div", "w-value", null, main);
    if (compare) {
      el("span", "", number(first[1]), hero);
      icon(hero, "arrow");
      el("strong", "", number(last[1]), hero);
      el(
        "p",
        "",
        t(
          label(first[0]) + "과 " + label(last[0]) + "의 기록 수",
          "Monthly records · " + label(first[0]) + " and " + label(last[0]),
        ),
        main,
      );
    } else {
      el("strong", "", number(data.active_days), hero);
      el("small", "", t("일", "days"), hero);
      el("p", "", fullLabel(first[0]) + t("에 남긴 기록을 모았습니다.", " · Days with records."), main);
    }
    const strip = el("div", "w-stats", null, card);
    for (const [key, val] of [
      [t("전체 기록", "Records"), data.record_count],
      [data.grouped ? t("그룹", "Groups") : t("프로젝트", "Projects"), data.project_count],
      [t("대표 후보", "Highlights"), data.highlight_count],
    ]) {
      const cell = el("div", "", null, strip);
      el("b", "", number(val), cell);
      el("span", "", key, cell);
    }
  }
  function projects(card, ranked) {
    const g = ranked[0],
      total = report().candidate_count;
    tone(card, g);
    card.classList.add("w-project");
    eyebrow(card, t("가장 많은 후보", "Most candidates"));
    const main = el("div", "w-main", null, card);
    const emblem = el("div", "w-emblem", null, main);
    mark(emblem, g);
    el("h2", "", g.name, main);
    el("strong", "w-value", ((100 * g.rows.length) / total).toFixed(1) + "%", main);
    el(
      "p",
      "",
      t(
        "후보 " + number(total) + "건 중 " + number(g.rows.length) + "건",
        "Of " + number(total) + " candidates, " + number(g.rows.length) + " were here.",
      ),
      main,
    );
    const bars = el("div", "w-strip", null, card);
    for (const item of ranked) {
      const part = el("span", "", null, bars);
      part.style.flex = String(item.rows.length);
      tone(part, item);
      part.title = item.name + " · " + number(item.rows.length);
    }
  }
  function story(card, item) {
    const f = item.fields || {},
      confirmed = item.review_state === "confirmed";
    const data = report();
    const earned = confirmed && (item.credited_here || (!data.portfolio && f.credit_period === data.period));
    const badge = earned
      ? t("확정 실적", "Credited")
      : confirmed
        ? t("검토한 사례", "Reviewed case")
        : t("대표 후보", "Candidate");
    const g = labels.artwork(item.group_topic || item.topic);
    tone(card, g);
    card.classList.add("w-story");
    eyebrow(card, badge);
    const main = el("div", "w-main", null, card);
    const tag = el("div", "w-project-name", null, main);
    mark(tag, g);
    el("span", "", labels.context(item), tag).title = item.topic;
    if (confirmed && f.metric && f.before && f.after && f.unit && f.baseline && f.conditions) {
      el("h2", "", f.metric, main);
      const value = el("strong", "w-value", f.before + " → " + f.after + " " + f.unit, main);
      if (value.textContent.length > 16) value.classList.add("w-long");
      el(
        "p",
        "",
        t("기준 · ", "Baseline · ") + f.baseline + "　" + t("조건 · ", "Conditions · ") + f.conditions,
        main,
      );
    } else {
      el("h2", "", confirmed ? f.turning_point || f.decision || f.action || item.title : item.title, main);
    }
    const text = confirmed ? f.career_statement || f.outcome : item.excerpt;
    if (text) el("p", "", text, main);
    const evidence = el("details", "w-evidence", null, card);
    el("summary", "", t("근거 보기", "Evidence") + " · " + item.sources.length, evidence);
    if (confirmed && f.my_role) el("p", "", t("내 역할 · ", "Role · ") + f.my_role, evidence);
    if (confirmed && f.evidence) el("p", "", f.evidence, evidence);
    if (confirmed && f.limitations) el("p", "", t("한계 · ", "Limitations · ") + f.limitations, evidence);
    for (const id of item.sources) {
      const row = data.entries.find((r) => r.source_id === id);
      el(
        "code",
        "",
        [item.source_dates?.[id] || row?.date, row?.title, id].filter(Boolean).join(" · "),
        evidence,
      );
    }
    evidence.ontoggle = () => {
      if (evidence.open) {
        pause();
        evidence.scrollIntoView({ block: "nearest" });
      }
    };
  }
  function move(next) {
    if (next < 0 || next >= pages.length || next === page) return;
    page = next;
    draw();
    $(page === pages.length - 1 ? "w-back" : "w-next")?.focus();
  }
  function draw() {
    pause();
    showAnswer = null;
    releaseVideo();
    elapsed = 0;
    generation++;
    publicView = false;
    body.replaceChildren();
    nav.replaceChildren();
    const card = el("section", "w-card", null, body);
    pages[page](card);
    const footer = el("div", "w-progress", null, nav);
    play = button(footer, "ic w-play", null, toggle);
    play.disabled = pages.length < 2;
    const back = button(footer, "ic", null, () => move(page - 1));
    back.id = "w-back";
    back.setAttribute("aria-label", t("이전 카드", "Previous card"));
    icon(back, "left");
    back.disabled = !page;
    el("b", "", String(page + 1).padStart(2, "0") + " / " + String(pages.length).padStart(2, "0"), footer);
    const next = button(footer, "ic", null, () => move(page + 1));
    next.id = "w-next";
    next.setAttribute("aria-label", t("다음 카드", "Next card"));
    icon(next, "right");
    next.disabled = page === pages.length - 1;
    const progress = el("div", "w-track", null, nav);
    track = el("span", "", null, progress);
    sync();
    if (report().annual ? report().rewind_counts?.active_days : report().record_count) button(nav, "w-action w-movie", t("영상 보기", "Video"), () => activity());
    button(nav, "w-action", t("공개본 미리보기", "Public preview"), preview);
    body.scrollTop = 0;
  }
  function releaseVideo() {
    introFrame = null;
    rendering?.abort();
    rendering = null;
    dialog.classList.remove("cinema");
    dialog.classList.remove("studio");
    range.hidden = false;
    if (videoUrl) URL.revokeObjectURL(videoUrl);
    videoUrl = null;
  }
  function finish() {
    clear();
    $("recap").scrollTop = 0;
    $("wrapped-open").focus({preventScroll:true});
  }
  window.addEventListener("message", (event) => {
    if (!dialog.open || !introFrame?.contentWindow || event.source !== introFrame.contentWindow) return;
    if (event.data === "a2t:wrapped-ended") finish();
    if (event.data === "rewind:cards") draw();
    if (event.data === "rewind:save" && check(report())) nav.querySelector("a[download]")?.click();
  });
  async function activity(filmFirst = false) {
    pause();
    releaseVideo();
    showAnswer = play = track = null;
    const id = ++generation;
    publicView = true;
    body.replaceChildren();
    nav.replaceChildren();
    const data = report();
    const annual = !!data.annual;
    const layout = window.innerWidth < window.innerHeight ? "portrait" : "wide";
    dialog.classList.toggle("cinema", annual);
    range.hidden = filmFirst;
    const back = filmFirst ? button(nav, "w-action w-skip", t("결산 바로 보기", "Skip to recap"), finish)
      : button(nav, "w-action", t("카드로 돌아가기", "Back to cards"), () => {
      draw();
      $("w-close").focus();
    });
    back.focus();
    const host = el("div", "w-film", null, body);
    if (annual) {
      const cover = el("div", "w-render", null, host);
      el("strong", "", "Agent Rewind " + data.period, cover);
      el("span", "", t("한 해의 이야기를 준비하고 있어요", "Preparing your year in stories"), cover);
    }
    const info = el(
      "p",
      "",
      t("개인용 영상을 만드는 중입니다.", "Rendering your private movie…"),
      host,
    );
    try {
      rendering = new AbortController();
      const res = await fetch("/api/recap/activity", {
        signal: rendering.signal,
        method: "POST",
        cache: "no-store",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ period: data.period, visibility: data.visibility, interactive: true,
          language: t("ko","en"), personal: annual, music: annual, layout,
          auto_language: languageAutomatic && !languageOverride(),
          presentation: annual ? "rewind" : undefined }),
      });
      if (!res.ok) throw Error();
      const blob = await res.blob();
      if (id !== generation || !check(data)) return;
      host.replaceChildren(info);
      const frame = el("iframe", "", null, host);
      if (annual) introFrame = frame;
      if (annual) frame.onload = () => {
        if (introFrame !== frame) return;
        dialog.classList.add("studio");
        frame.focus();
      };
      frame.setAttribute("allow", "autoplay");
      frame.setAttribute("sandbox", "allow-scripts");
      frame.title = t("개인용 Rewind 영상", "Private Rewind movie");
      videoUrl = URL.createObjectURL(blob);
      frame.src = videoUrl + (annual ? "#intro" : "");
      info.textContent = (annual
        ? data.grouped ? t("개인용 HTML · 그룹명과 프로젝트명 포함", "Private HTML · Includes group and project names")
          : t("개인용 HTML · 프로젝트명 포함", "Private HTML · Includes project names")
        : t("개인용 HTML · 집계만 포함", "Private HTML · Counts only")) +
        (res.headers?.get("X-Wrapped-Music") === "1" ? t(" · 음원 포함", " · Includes music") : "");
      const save = el("a", "w-action", t("개인용 HTML 저장", "Save private HTML"), nav);
      save.href = videoUrl;
      save.download = "rewind-private-" + data.period + ".html";
    } catch {
      if (id === generation) {
        host.replaceChildren(info);
        info.textContent = annual ? t("결산을 다시 열어 주세요.", "Please reopen the recap.") : t(
          "기록을 새로고침하세요. 영상은 agent2topic[export], 한글 글꼴과 FFmpeg가 필요합니다.",
          "Refresh the recap. Video requires agent2topic[export], a Korean font and FFmpeg.",
        );
        if (filmFirst && data.wrapped_stories?.length) {
          // Revalidate access before falling back to cards when video support is missing.
          let fresh = false;
          try {
            const res = await fetch("/api/visibility", {cache:"no-store"});
            fresh = res.ok && (await res.json()).visibility === data.visibility;
          } catch {}
          if (id !== generation) return;
          if (fresh && check(data)) draw();
          else clear();
        } else if (filmFirst) {
          clear();
          $("notice").hidden = false;
          el("span", "", t("영상을 준비할 수 없어 결산을 바로 열었습니다.", "Movie unavailable. Showing the recap."), $("notice"));
        }
      }
    }
  }
  dialog.onkeydown = (e) => {
    if (introFrame && e.key === " " && !e.target?.closest?.("button,a,input") && !e.repeat) {
      e.preventDefault();
      introFrame.contentWindow?.postMessage("a2t:toggle", "*");
      return;
    }
    if (publicView || e.altKey || e.ctrlKey || e.metaKey) return;
    if (e.key === " " && !e.target?.closest?.("button,summary")) {
      e.preventDefault();
      toggle();
      return;
    }
    const pos = { ArrowRight: page + 1, ArrowLeft: page - 1, Home: 0, End: pages.length - 1 }[e.key];
    if (Number.isInteger(pos)) {
      e.preventDefault();
      move(pos);
    }
  };
  async function request(format, confirm, index) {
    const res = await fetch("/api/recap/export", {
      method: "POST",
      cache: "no-store",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ period: report().period, format, confirm, index }),
    });
    if (!res.ok) throw Error();
    return format === "preview" ? res.json() : res.blob();
  }
  async function preview() {
    pause();
    showAnswer = play = track = null;
    const id = ++generation;
    publicView = true;
    body.replaceChildren();
    nav.replaceChildren();
    button(nav, "w-action", t("회고로 돌아가기", "Back to recap"), () => {
      draw();
      $("w-close").focus();
    });
    const host = el("div", "w-public", null, body);
    el("h2", "", t("공개본 미리보기", "Public preview"), host);
    const info = el("p", "", t("승인한 버전을 확인하는 중입니다.", "Checking approvals…"), host);
    const error = t(
      "승인과 원문을 확인하세요. PDF·PNG는 agent2topic[export]와 지원 글꼴, 영상은 FFmpeg도 필요합니다.",
      "Check approvals and evidence. PDF and PNG require agent2topic[export] and a supported font. Video also requires FFmpeg.",
    );
    try {
      const view = await request("preview");
      if (id !== generation || !check(view)) return;
      if (!view.cases.length) {
        info.textContent = t(
          "이 기간에 공개 승인된 최신 사례가 없습니다. 사례를 확정하고 귀속 월을 지정한 뒤 공개 문장을 승인하세요. 파일은 생성되지 않습니다.",
          "No current approvals. Confirm a case, assign its credit month and approve its public text. No files were created.",
        );
        el("code", "", "a2t recap approve --period " + report().period + " --id ID --revision N", host);
        return;
      }
      info.textContent = t(
        "다운로드 전에 이름, 사내 식별자와 수치를 확인하세요. 파일은 이 기기에만 저장됩니다.",
        "Check names, internal identifiers and values before downloading. Files stay on this device.",
      );
      const download = (target, fmt, i) =>
        button(
          target,
          "w-action",
          fmt === "movie" ? t("영상 HTML", "Video HTML") : fmt.toUpperCase(),
          async (event) => {
            const control = event.currentTarget;
            control.disabled = true;
            const name = control.textContent;
            control.textContent = t("생성 중…", "Rendering…");
            try {
              const blob = await request(fmt, view.confirm, i);
              if (id !== generation) return;
              const a = el("a");
              a.href = URL.createObjectURL(blob);
              a.download =
                fmt === "png"
                  ? "wrapped-" + String(i + 1).padStart(2, "0") + ".png"
                  : fmt === "movie"
                    ? "wrapped.html"
                    : fmt === "mp4"
                      ? "wrapped.mp4"
                      : "portfolio." + fmt;
              a.click();
              setTimeout(() => URL.revokeObjectURL(a.href), 10000);
            } catch {
              if (id === generation) {
                info.textContent = error;
                body.scrollTop = 0;
              }
            } finally {
              control.disabled = false;
              control.textContent = name;
            }
          },
        );
      view.cases.forEach((row, i) => {
        const article = el("article", "", null, host);
        el("h3", "", row.title, article);
        for (const [name, value] of [
          [t("내 역할", "Role"), row.role],
          [t("결과", "Outcome"), row.result],
          [t("검증 근거", "Evidence"), row.evidence],
        ])
          el("p", "", name + " · " + value, article);
        const m = row.comparison;
        if (m) {
          el("strong", "", m.metric + " · " + m.before + " → " + m.after + " " + m.unit, article);
          el(
            "p",
            "",
            [m.baseline, m.conditions, m.sample_size, m.exclusions].filter(Boolean).join(" · "),
            article,
          );
        }
        download(article, "png", i);
      });
      download(nav, "html");
      download(nav, "pdf");
      download(nav, "movie");
      download(nav, "mp4");
    } catch {
      if (id === generation) info.textContent = error;
    }
  }
  return { clear, introduce: () => open(null, true) };
}
