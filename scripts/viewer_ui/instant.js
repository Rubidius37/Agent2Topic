"use strict";

(() => {
  const $ = (q) => document.querySelector(q);
  const marks = createProjectMarks();
  const chosen = new Set();
  const dialog = $("#player"), download = $("#download");
  const dashboard = location.pathname === "/agent-rewind";
  const watch = new EventSource(dashboard ? "/api/session/watch?session_id=agent_" + Date.now() : "/watch");
  const sourceNames = {codex: "Codex", claude: "Claude Code", gemini: "Gemini CLI"};
  const sources = () => catalog?.sources || options.sources;
  const archived = () => options.archived && sources().includes("codex");
  // Only opaque per-server keys live in this tab. Never persist names, paths or prompts.
  const memory = new Map();
  let temporaryChoices = false;
  const selectionKey = () => ["a2t:projects", catalog.mode, catalog.year].join(":");
  function remember() {
    const key = selectionKey(), value = JSON.stringify([...chosen]);
    memory.set(key, value);
    try { sessionStorage.setItem(key, value); } catch {
      temporaryChoices = true;
      status(t("브라우저에서 저장을 막아 새로고침하면 선택이 초기화돼요.",
        "Browser storage is blocked. Reloading will reset your selection."));
    }
  }
  function restore() {
    const key = selectionKey();
    let saved = memory.get(key);
    try { saved ??= sessionStorage.getItem(key); } catch { /* No storage. */ }
    chosen.clear();
    let prior;
    if (saved != null) {
      try { prior = new Set(JSON.parse(saved)); } catch { prior = new Set(); }
    }
    for (const project of catalog.projects) {
      if (!prior || prior.has(project.key)) chosen.add(project.key);
    }
    return !!prior;
  }
  let options, catalog, language = browserLanguage(), movie, busy = false, editing = false;
  const t = (ko, en) => language === "ko" ? ko : en;
  const label = (project) => project.name || t("프로젝트 ", "Project ") +
    String(catalog.projects.indexOf(project) + 1).padStart(2, "0");
  const visible = () => catalog.projects.filter((p) => editing
    ? label(p).toLowerCase().includes($("#filter").value.trim().toLowerCase()) : chosen.has(p.key));

  function add(parent, tag, value = "") {
    const el = document.createElement(tag);
    el.textContent = value;
    parent.append(el);
    return el;
  }
  async function request(path, body) {
    const response = await fetch((dashboard ? "/agent-rewind" : "") + path, {
      method: "POST", headers: { "Content-Type": "application/json", "X-A2T-Rewind": "agent",
        "X-A2T-Dashboard": "onboarding" },
      body: JSON.stringify(body),
    });
    if (!response.ok) throw new Error(String(response.status));
    return response;
  }
  function status(message) {
    $("#status").hidden = !message;
    $("#status").textContent = message;
  }
  function receiptNotice() {
    return t("개봉 날짜를 저장할 수 없어 이번 실행에서만 개봉으로 표시돼요. 다시 보려면 재생 화면의 ↓ 버튼으로 HTML을 저장하세요.",
      "Could not save the opening date. This opening lasts only until you quit. Use ↓ in the player to save your HTML for replay.");
  }
  function render() {
    language = dashboardLanguage(options);
    document.documentElement.lang = language;
    const preview = t("세션 미리보기", "Session preview");
    document.title = $("#preview-title").textContent = "Agent Rewind · " + preview;
    $("#preview-kind").textContent = preview;
    $(".local").textContent = t("이 기기에서만", "Local only");
    $("#lang").textContent = t("English", "한국어");
    $("#question").textContent = t("어떤 기록을 담을까요?", "What should your Rewind include?");
    $("#dashboard-link").hidden = !dashboard;
    $("#dashboard-link").href = localizedPath("/");
    $("#dashboard-link").textContent = t("대시보드", "Dashboard");
    $("#intro").textContent = t("A2T는 여러 에이전트의 기록을 한곳에 모아요. 이 미리보기는 아래 로컬 기록의 세션 시작만 세며, 일지 건수에는 더하지 않아요.",
      "A2T brings your agents’ work together. This preview counts session starts from the local logs below, separately from journal entries.");
    const list = $("#sources");
    list.setAttribute("aria-label", t("확인할 로컬 기록", "Local logs to check"));
    list.replaceChildren();
    for (const id of sources()) add(list, "li", sourceNames[id]);
    for (const input of $("#setup").querySelectorAll("input[name=mode]")) {
      input.disabled = !!options.mode && options.mode !== input.value;
      if (options.mode) input.checked = input.value === options.mode;
    }
    $("#setup fieldset label:first-child span").textContent = t("구현, 검증, 문서 작성 등 업무 요청이 있는 세션을 담아요.",
      "Include sessions with work requests such as coding, testing and writing reports.");
    $("#setup fieldset label:last-child span").textContent = t("업무와 함께 취미, 일상, 사적인 질문이 있는 세션도 담아요.",
      "Include work as well as hobbies, everyday plans and private questions.");
    $("#notice").textContent = t("시작하면 세션 앞부분의 사용자 요청을 검사합니다. 비밀번호나 연락처가 감지된 요청은 제외하며, 대화 원문은 저장하지 않습니다.",
      "Starting checks user requests near the beginning of each session. Requests with detected credentials or contact details are skipped. No messages are saved.") +
      (options.mode ? t(" 실행 설정에 따라 범위가 고정돼요.", " Scope was fixed at launch.") : "") +
      (archived() ? t(" 보관된 Codex 세션 포함.", " Includes archived Codex sessions.") : "");
    $("#start").textContent = t("내 기록 확인하기", "Find my sessions");
    if (!catalog) return;
    $("#scope").textContent = (catalog.mode === "personal" ? "Personal" : "Work") + (options.mode ? "" : " ▾");
    $("#scope").disabled = !!options.mode;
    $("#scope").title = options.mode ? t("실행 시 지정한 범위", "Scope fixed at launch") : t("기록 범위 변경", "Change scope");
    $("#year").setAttribute("aria-label", t("연도", "Year"));
    $(".story h1 b").textContent = catalog.year;
    $(".picker h2").textContent = t("나의 프로젝트", "My projects");
    $("#filter").placeholder = t("프로젝트 검색", "Search projects");
    $("#filter").setAttribute("aria-label", $("#filter").placeholder);
    $("#privacy").textContent = t("에이전트가 달라도 같은 프로젝트로 모아요. 선택은 이 탭에서 범위와 연도별로 유지돼요. 영구 차단은 a2t privacy에서 설정하세요.",
      "Projects combine sessions across agents. Selections stay in this tab for each scope and year. Use a2t privacy for lasting blocks.");
    $("#about").textContent = t("개인용 HTML에는 프로젝트명과 활동 날짜가 포함돼요. 대화 원문은 저장하지 않아요.",
      "Private HTML includes project names and dates. No messages are saved.") +
      (archived() ? t(" 보관된 Codex 세션 포함.", " Includes archived Codex sessions.") : "");
    $(".totals h2").textContent = t("연간 세션 미리보기", "Annual session preview");
    $("#agent-counts").setAttribute("aria-label", t("에이전트별 세션 시작 수", "Session starts by agent"));
    $("#unit").textContent = t("선택한 프로젝트의 세션을 시작일에 한 번씩 세요. 일지 결산과 별도로 집계합니다.",
      "Each selected session counts once on its start date. These totals stay separate from your journal recap.");
    const { compressed = 0, invalid = 0, paused, no_projects } = catalog.counts;
    $("#warning").hidden = !(compressed || invalid || paused || no_projects);
    $("#warning span").textContent = [
      paused && t("수집이 중지되어 기록을 읽지 않았어요.", "Collection is paused. No sessions were read."),
      no_projects && t("허용된 프로젝트가 없어요. 작업공간에서 a2t policy allow를 먼저 실행하세요.",
        "No projects are allowed. Run a2t policy allow for this workspace first."),
      invalid && t("읽을 수 없는 파일 " + invalid + "개 제외.", "Skipped " + invalid + " unreadable files."),
      compressed && t("압축 파일 " + compressed + "개가 빠졌어요. 아래 패키지를 설치하고 다시 실행하세요.",
        "Skipped " + compressed + " compressed files. Install the extra and restart."),
    ].filter(Boolean).join(" ");
    $("#warning code").hidden = !compressed;
    renderList();
  }
  function renderList() {
    $("#filters").hidden = !editing;
    $("#edit").setAttribute("aria-pressed", String(editing));
    $("#edit").textContent = editing ? t("완료", "Done") : t("편집", "Edit");
    $("#edit").disabled = !catalog.projects.length;
    const list = $("#list"), matches = visible();
    list.replaceChildren();
    if (!matches.length) add(list, "p", catalog.projects.length ? (editing ? t("검색 결과가 없어요.", "No matches.")
      : t("편집에서 프로젝트를 추가하세요.", "Edit to include projects.")) :
      t("이 연도에 표시할 세션이 없어요. 연도와 기록 범위, 로컬 기록 폴더, 제외 설정을 확인하세요.",
        "No eligible sessions this year. Check the year, scope, local log folders and exclusions."));
    for (const project of matches) {
      const row = add(list, editing ? "label" : "div"), name = label(project);
      row.className = "project";
      if (editing) {
        const box = add(row, "input");
        box.type = "checkbox";
        box.checked = chosen.has(project.key);
        box.onchange = () => {
          if (box.checked) chosen.add(project.key);
          else chosen.delete(project.key);
          remember();
          totals();
        };
      }
      const icon = add(row, "i"), identity = marks.identity(name);
      marks.tone(icon, identity);
      marks.mark(icon, identity);
      add(row, "span", name).title = name;
      const count = project.dates.length;
      add(row, "em", count + t("개 세션", count === 1 ? " session" : " sessions"));
    }
    totals();
  }
  function totals() {
    const { edition, projects } = catalog;
    const matches = visible(), all = matches.every((p) => chosen.has(p.key));
    $("#all").disabled = !matches.length;
    $("#all").textContent = all && matches.length ? t("선택 해제", "Clear selection") :
      matches.length === projects.length ? t("전체 선택", "Select all") : t("검색 결과 선택", "Select matches");
    const selected = projects.filter((p) => chosen.has(p.key));
    const dates = selected.flatMap((p) => p.dates);
    const counts = $("#agent-counts");
    counts.replaceChildren();
    for (const id of sources()) {
      const n = selected.length === projects.length ? catalog.agent_counts[id] :
        selected.reduce((sum, p) => sum + (p.agent_counts[id] || 0), 0);
      const item = add(counts, "li", sourceNames[id] + " ");
      add(item, "b", n || 0);
    }
    const eligible = dates.filter((date) => date <= edition.through).length;
    const locked = edition.status === "locked";
    $(".letter").hidden = !eligible;
    $("#badge").textContent = !eligible ? t("연간 통계", "YEAR IN REVIEW") : locked ? t("개봉 예정", "SEALED") :
      edition.status === "opened" ? t("다시 보기", "REPLAY") : t("편지가 도착했어요", "SPECIAL DELIVERY");
    $("#through").textContent = !projects.length ? t("선택한 범위에 기록이 없어요.", "No sessions in this selection.") :
      !chosen.size ? t("올해의 이야기에 담을 프로젝트를 골라 주세요.", "Pick the projects that tell your story.") :
      !eligible ? t("12월 20일까지 시작한 세션이 있어야 열 수 있어요.", "Select a session started by Dec 20.") :
      locked ? edition.available_on + t("부터 연말까지 개봉 가능", " · opens through Dec 31") :
      t("12월 20일까지 시작한 세션 " + eligible + "개로 구성돼요.",
        "Based on " + eligible + (eligible === 1 ? " session start" : " session starts") + " through Dec 20.");
    $("#open").disabled = busy || !eligible || locked;
    $("#open").hidden = !eligible;
    $("#open").textContent = busy ? t("준비 중…", "Preparing…") :
      locked ? t("아직 봉인된 편지", "Sealed") : t("이야기 열기", "Open Rewind");
    $("#numbers").replaceChildren();
    for (const [value, title] of [[chosen.size, t("프로젝트", "Projects")], [dates.length, t("세션 시작", "Session starts")],
      [new Set(dates).size, t("세션을 시작한 날", "Days with starts")]]) {
      const stat = add($("#numbers"), "div");
      add(stat, "b", value);
      stat.append(title);
    }
    const months = Array(12).fill(0);
    for (const date of dates) months[Number(date.slice(5, 7)) - 1]++;
    const max = Math.max(1, ...months);
    $("#months").replaceChildren();
    months.forEach((n, i) => {
      const column = add($("#months"), "div");
      if (n) add(column, "span", n);
      const bar = add(column, "i");
      if (n === max) bar.className = "peak";
      bar.style.height = (n / max * 52) + "px";
      column.append(t((i + 1) + "월", new Date(2000, i, 1).toLocaleString("en", { month: "short" })));
    });
  }
  function setup() {
    catalog = null;
    chosen.clear();
    $("#list").replaceChildren();
    $("#agent-counts").replaceChildren();
    $("#numbers").replaceChildren();
    $("#months").replaceChildren();
    $("#filter").value = "";
    $("#year").replaceChildren();
    $("main").hidden = $("#year").hidden = $("#scope").hidden = true;
    $("#setup").hidden = $("#lang").disabled = false;
    status("");
    render();
  }
  async function load(year, mode) {
    $("main").hidden = $("#setup").hidden = true;
    $("#year").disabled = $("#lang").disabled = $("#scope").disabled = true;
    try {
      if (!options) {
        options = await (await request("/options", {})).json();
        return setup();
      }
      status(t("로컬 에이전트 세션을 프로젝트별로 모으고 있어요…", "Combining local sessions by project…"));
      catalog = await (await request("/catalog", { year, mode })).json();
      editing = false;
      const restored = restore();
      $("#filter").value = "";
      $("#year").replaceChildren(...catalog.years.map((y) => new Option(y, y)));
      $("#year").value = catalog.year;
      render();
      status(temporaryChoices ? t("새로고침하면 선택이 초기화돼요.", "Reloading will reset your selection.") :
        catalog.temporary ? receiptNotice() : restored && chosen.size < catalog.projects.length ?
        t("이 탭에서 선택한 프로젝트만 담았습니다. 편집에서 다시 확인하세요.",
          "Only projects selected in this tab are included. Check your selection under Edit.") : "");
      $("main").hidden = $("#year").hidden = $("#scope").hidden = $("#year").disabled = $("#lang").disabled = false;
    } catch {
      if (options) setup();
      status(t("세션을 확인할 수 없어요. 설정을 확인하고 a2t rewind --sessions를 다시 실행해 주세요.",
        "Could not load sessions. Check your settings and run a2t rewind --sessions again."));
    }
  }
  $("#setup").onsubmit = (event) => {
    event.preventDefault();
    load(undefined, $("#setup input:checked").value);
  };
  $("#scope").onclick = setup;
  $("#edit").onclick = () => {
    editing = !editing;
    $("#filter").value = "";
    renderList();
  };
  $("#all").onclick = () => {
    const matches = visible(), clear = matches.every((p) => chosen.has(p.key));
    for (const p of matches) clear ? chosen.delete(p.key) : chosen.add(p.key);
    remember();
    renderList();
  };
  $("#filter").oninput = renderList;
  $("#year").onchange = () => load($("#year").value, catalog.mode);
  $("#lang").onclick = () => {
    history.replaceState(null, "", "?lang=" + t("en", "ko"));
    render();
    if (catalog?.temporary) status(receiptNotice());
  };
  $("#open").onclick = async () => {
    status("");
    busy = true;
    $("main").inert = $("header").inert = true;
    totals();
    try {
      const response = await request("/play", { year: catalog.year, projects: [...chosen], language,
        auto_language: languageAutomatic && !languageOverride(), mode: catalog.mode });
      catalog.temporary = response.headers.get("X-A2T-Rewind-Receipt") === "temporary";
      movie = URL.createObjectURL(await response.blob());
      const frame = document.createElement("iframe");
      frame.setAttribute("sandbox", "allow-scripts");
      frame.allow = "autoplay";
      frame.title = "Agent Rewind";
      frame.src = movie + "#intro";
      dialog.replaceChildren();
      if (catalog.temporary) {
        status(receiptNotice());
        const notice = add(dialog, "aside");
        notice.setAttribute("role", "status");
        add(notice, "span", receiptNotice());
        const dismiss = add(notice, "button", "×");
        dismiss.setAttribute("aria-label", t("안내 닫기", "Dismiss notice"));
        dismiss.onclick = () => notice.remove();
      }
      dialog.append(frame);
      dialog.showModal();
      frame.focus();
      catalog.edition.status = "opened";
    } catch {
      status(t("결산을 만들지 못했어요. 날짜와 제외 설정을 확인한 뒤 새로고침해 주세요.",
        "Unable to open. Check the date and exclusions, then refresh."));
    } finally {
      busy = false;
      $("main").inert = $("header").inert = false;
      totals();
    }
  };
  dialog.onclose = () => {
    if (download.open) download.close();
    dialog.replaceChildren();
    URL.revokeObjectURL(movie);
    movie = null;
    $("#open").focus({ preventScroll: true });
    $(".totals").scrollIntoView({ block: "nearest" });
  };
  download.onclose = () => $("#download-projects").replaceChildren();
  window.addEventListener("message", (event) => {
    if (!dialog.open || event.source !== $("iframe")?.contentWindow) return;
    if (event.data === "a2t:wrapped-ended") dialog.close();
    if (event.data?.type === "rewind:save" && !download.open) {
      // The player knows the exact names in the assembled HTML, including any
      // fallback labels. The full-year selection can contain later projects.
      const names = event.data.projects;
      if (!Array.isArray(names) || !names.length || !names.every(name => typeof name === "string" && name)) return;
      $("#download-title").textContent = t("개인용 HTML 저장", "Save private HTML");
      $("#download-info").textContent = t("아래 프로젝트의 이름과 활동 날짜가 포함돼요. 저장한 파일에는 이후 변경 사항이 반영되지 않아요.",
        "This file includes the project names below and activity dates. Later changes will not affect this copy.");
      $("#download-projects").replaceChildren();
      for (const name of names) add($("#download-projects"), "li", name);
      $("#cancel-save").textContent = t("취소", "Cancel");
      $("#save-html").textContent = t("이대로 저장", "Save HTML");
      download.showModal();
    }
  });
  $("#cancel-save").onclick = () => download.close();
  $("#save-html").onclick = () => {
    if (!movie || !download.open) return;
    const link = document.createElement("a");
    link.href = movie;
    link.download = "Agent-Rewind-" + catalog.mode + "-" + catalog.year + ".html";
    link.click();
    download.close();
  };
  window.addEventListener("pagehide", () => watch.close());
  window.addEventListener("pageshow", (e) => { if (e.persisted) location.reload(); });
  load();
})();
