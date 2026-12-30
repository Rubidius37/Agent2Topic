/* A private flipbook. Public previews and downloads come only from the server's allowlist. */
function createWrapped({
  $,
  el,
  t,
  icon,
  mark,
  tone,
  identity,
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
    page = 0,
    generation = 0,
    publicView = false,
    focusMonth;
  const duration = 6000;
  let playing = false,
    timer = null,
    started = 0,
    elapsed = 0,
    play,
    track;
  function pause() {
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
  $("wrapped-open").onclick = () => open();
  function open(anchor) {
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
    $("w-close").setAttribute("aria-label", t("회고 닫기", "Close Wrapped"));
    const cases =
      data.portfolio?.cases ||
      data.entries.map((r) => ({ ...r, case_id: r.source_id, sources: r.sources || [r.source_id] }));
    const shortlist = new Map(cases.map((c) => [c.case_id, c]));
    const picks = data.annual?.representative_ids || [];
    const chosen = new Set();
    pages = [overview];
    if (groups().length) pages.push(projects);
    function add(item) {
      if (!item || chosen.has(item.case_id) || pages.length >= 5 || item.review_state === "needs_review")
        return;
      chosen.add(item.case_id);
      pages.push((card) => story(card, item));
    }
    for (const id of picks) add(shortlist.get(id));
    for (const item of cases) if (item.review_state === "confirmed") add(item);
    for (const g of groups()) if (g.picks.length) add(shortlist.get(g.picks[0].source_id));
    page = 0;
    publicView = false;
    draw();
    dialog.showModal();
    $("w-close").focus();
    if (window.matchMedia && !window.matchMedia("(prefers-reduced-motion: reduce)").matches) start();
  }
  function eyebrow(card, text) {
    const tag = el("div", "w-tag", null, card);
    icon(tag, "lock");
    el("span", "", t("비공개", "Private") + "　/　" + fullLabel(report().period) + "　/　" + text, tag);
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
      [t("프로젝트", "Projects"), data.project_count],
      [t("대표 후보", "Highlights"), data.highlight_count],
    ]) {
      const cell = el("div", "", null, strip);
      el("b", "", number(val), cell);
      el("span", "", key, cell);
    }
  }
  function projects(card) {
    const g = groups()[0],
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
    for (const item of groups()) {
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
    const g = identity(item.topic);
    tone(card, g);
    card.classList.add("w-story");
    eyebrow(card, badge);
    const main = el("div", "w-main", null, card);
    const tag = el("div", "w-project-name", null, main);
    mark(tag, g);
    el("span", "", item.topic.replace(/^Projects\//, ""), tag);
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
    if (report().record_count) button(nav, "w-action w-movie", t("영상 보기", "Video"), activity);
    button(nav, "w-action", t("공개본 미리보기", "Public preview"), preview);
    body.scrollTop = 0;
  }
  function releaseVideo() {
    if (videoUrl) URL.revokeObjectURL(videoUrl);
    videoUrl = null;
  }
  async function activity() {
    pause();
    play = track = null;
    const id = ++generation;
    publicView = true;
    body.replaceChildren();
    nav.replaceChildren();
    const back = button(nav, "w-action", t("카드로 돌아가기", "Back to cards"), () => {
      draw();
      $("w-close").focus();
    });
    back.focus();
    const host = el("div", "w-film", null, body);
    const info = el(
      "p",
      "",
      t("집계 숫자만으로 비공개 영상을 만드는 중입니다.", "Rendering a private, counts-only video…"),
      host,
    );
    try {
      const data = report();
      const res = await fetch("/api/recap/activity", {
        method: "POST",
        cache: "no-store",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ period: data.period, visibility: data.visibility }),
      });
      if (!res.ok) throw Error();
      const blob = await res.blob();
      if (id !== generation) return;
      const video = el("video", "", null, host);
      videoUrl = URL.createObjectURL(blob);
      video.controls = true;
      video.playsInline = true;
      video.muted = true;
      video.src = videoUrl;
      info.textContent = t("비공개 · 프로젝트명과 원문 제외", "Private · Counts only");
      video.onerror = () => {
        info.textContent = t(
          "브라우저에서 이 영상을 재생할 수 없습니다.",
          "This browser cannot play the video.",
        );
      };
      if (!window.matchMedia("(prefers-reduced-motion: reduce)").matches) video.play().catch(() => {});
    } catch {
      if (id === generation)
        info.textContent = t(
          "기록을 새로고침하세요. 영상은 agent2topic[export], 한글 글꼴과 FFmpeg가 필요합니다.",
          "Refresh the recap. Video requires agent2topic[export], a Korean font and FFmpeg.",
        );
    }
  }
  dialog.onkeydown = (e) => {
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
    play = track = null;
    const id = ++generation;
    publicView = true;
    body.replaceChildren();
    nav.replaceChildren();
    button(nav, "w-action", t("회고로 돌아가기", "Back to Wrapped"), () => {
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
  return { clear };
}
