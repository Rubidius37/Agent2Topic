/* Onboarding uses the dashboard's visible index. Collection and publication stay separate. */
function createWelcome({ $, el, icon, t, host, matchesPeriod, fullLabel, selectPeriod }) {
  const welcome = $("welcome"), panel = $("setup-panel"), hint = $("inclusion");
  const config = () => host.onboarding?.();
  let savedPendingIndex = false;
  const action = (parent, text, onClick, cls = "primary") => {
    const button = el("button", cls, text, parent);
    button.type = "button";
    button.onclick = onClick;
    return button;
  };
  function command(parent, text) {
    const block = el("div", "start-command", null, parent);
    const code = el("code", "", text, block);
    const copy = action(block, t("복사", "Copy"), async () => {
      try {
        await navigator.clipboard.writeText(text);
        copy.textContent = t("복사됨", "Copied");
      } catch {
        const selection = window.getSelection();
        selection.selectAllChildren(code);
        copy.textContent = t("선택됨", "Selected");
      }
    }, "soft");
  }
  function show(title) {
    panel.replaceChildren();
    const top = el("header", "", null, panel);
    const h = el("h2", "", title, top);
    h.id = "setup-title";
    const close = action(top, "", () => panel.close(), "ic");
    icon(close, "close");
    close.setAttribute("aria-label", t("닫기", "Close"));
    const content = el("div", "start-content", null, panel);
    if (!panel.open) panel.showModal();
    else {
      h.tabIndex = -1;
      h.focus({preventScroll: true});
    }
    return content;
  }
  function info(parent, text) {
    return el("p", "start-info", text, parent);
  }
  function cli(parent, line) {
    if (!config().cli) info(parent, t("작업공간의 상위 폴더에서 실행하세요.", "Run from the project containing your workspace."));
    command(parent, (config().cli || "a2t") + " " + line);
  }
  function settings() {
    const body = show(t("기록과 개인정보", "Recording and privacy"));
    const active = config().protected;
    el("h3", "", active ? t("보호된 작업공간", "Protected workspace") : t("수동 일지", "Manual journal"), body);
    info(body, active ? t("현재 수집 정책과 허용 목록이 적용돼요. 자동 기록은 연결된 훅과 프로젝트 설정을 확인하세요.",
      "Your collection policy and allowlist apply. Check the hook and project setup for automatic recording.") :
      t("대시보드를 여는 것만으로 대화가 수집되지는 않아요. 수동 기록과 기존 기록은 결산에 직접 포함해야 해요.",
        "Opening the dashboard does not collect conversations. Manual and older records need your permission for recaps."));
    cli(body, "policy status");
    if (config().actions) action(body, t("저장공간 관리", "Manage storage"), () => $("open-storage").click(), "soft");
    el("h3", "", t("결산 포함 범위", "Recap selection"), body);
    info(body, t("결산에서 뺀 기록도 대시보드에서 읽을 수 있어요. 주제·세션 차단과 공개 승인은 별도 설정입니다.",
      "Records excluded from recaps stay readable on the dashboard. Blocking and publication approval are separate."));
    if (config().indexed && host.rows().length && config().actions)
      action(body, t("기록별로 선택", "Choose records"), () => scope(""));
    info(body, t("터미널에서 주제와 세션별 설정을 확인하세요.", "Inspect topic and session settings in your terminal."));
    cli(body, "privacy list");
    el("h3", "", t("다른 작업공간 열기", "Open another workspace"), body);
    openExisting(body);
  }
  function openExisting(body) {
    info(body, t("기존 Workspace가 있는 폴더에서 터미널을 열고 다음 명령을 실행하세요. 원본을 복사하거나 가져올 필요가 없어요.",
      "Open a terminal in the folder containing your existing Workspace and run this command. Your files stay in place."));
    command(body, 'a2t --vault-dir "./Workspace" dashboard');
  }
  function connectAgents() {
    const body = show(t("에이전트 연결하기", "Connect agents"));
    const opt = config();
    if (!opt.cli) {
      info(body, t("작업공간 경로가 포함된 연결 명령은 이 기기의 로컬 대시보드에서 확인하세요.",
        "Open the local dashboard on this device for commands that point to your workspace."));
      openExisting(body);
      return;
    }
    const terminal = opt.shell === "powershell" ? "PowerShell" : t("터미널", "a terminal");
    info(body, t("기록을 허용할 프로젝트 폴더에서 " + terminal + "을 여세요. 아래 명령은 모두 이 일지를 사용해요.",
      "Open " + terminal + " in the project folder you want to allow. All commands use this journal."));
    function step(number, label) {
      const item = el("details", "connect-step", null, body);
      item.open = number === 1;
      el("summary", "", number + ". " + label, item);
      return el("div", "", null, item);
    }
    const policy = step(1, opt.protected ? t("현재 수집 정책 확인", "Check your policy") : t("업무용 일지 설정", "Set up a work journal"));
    if (opt.protected) {
      info(policy, t("현재 모드를 유지합니다. allow는 허용한 범위의 수예요. 이미 허용한 프로젝트와 주제는 다시 등록할 필요가 없어요.",
        "Keep your current mode. The allow count shows how many permissions are set. Skip permissions you already granted."));
      cli(policy, "policy status");
    } else {
      info(policy, t("Work 모드로 시작해요. 개인 기록은 별도의 빈 작업공간에서 Personal 모드로 시작하세요.",
        "Start in Work mode. For Personal, use a separate empty workspace."));
      cli(policy, "init --mode work");
    }
    const project = step(2, t("주제와 프로젝트 허용", "Allow a topic and project"));
    info(project, t("기존 주제를 확인하세요. 아래 예시의 Sample Project를 실제 프로젝트명으로 바꾸고 새 주제만 등록하세요.",
      "Check existing topics. Replace Sample Project with your project name below. Add only new topics."));
    cli(project, "rules");
    cli(project, 'rule-add --path "Projects/Sample Project/Testing/Verification"');
    info(project, t("현재 폴더에서 기록할 수 있는 주제 범위를 지정하세요.", "Allow this folder to record under your chosen topic."));
    cli(project, 'policy allow --project . --path "Projects/Sample Project"');
    const agents = step(3, t("로컬 기록 동기화와 실시간 연결", "Sync history and connect live hooks"));
    info(agents, t("22종의 로컬 기록을 함께 확인해요. 첫 명령으로 미리 본 뒤 두 번째 명령을 실행하면 허용한 프로젝트와 주제에 새 활동만 바로 저장해요.",
      "Check local history from 22 agents together. Use the first command to preview. The second saves new activities for allowed projects and topics immediately."));
    cli(agents, "import");
    cli(agents, "import --sync");
    info(agents, t("동기화는 실행할 때만 작동해요. 작업 직후 기록하려면 아래에서 훅을 연결하세요.",
      "Sync runs on demand. To record as you work, connect live hooks below."));
    info(agents, t("connect는 설정 예시만 출력해요. Codex, Claude Code, Gemini CLI 중 사용하는 제품의 예시를 기존 설정에 합치세요.",
      "connect prints examples without changing files. Merge the snippets you need into your Codex, Claude Code or Gemini CLI settings."));
    cli(agents, "connect");
    info(agents, t("다른 에이전트에서 실시간 이벤트를 전달하려면 a2t agent-hook --agent <id>의 <id>를 에이전트 이름으로 바꾸고 표준 입력으로 JSON 이벤트를 보내세요.",
      "Other hosts can send live JSON events on standard input to a2t agent-hook --agent <id>. Replace <id> with the agent name."));
    const check = step(4, t("첫 작업 후 기록 확인", "Check your first task"));
    info(check, t("연결한 에이전트로 작업을 마친 뒤 기록 수를 확인하세요.", "After a task with a connected agent, check the entry count."));
    cli(check, "status --compact");
    action(check, t("대시보드 새로고침", "Refresh dashboard"), () => window.location.reload(), "soft");
  }
  function goRewind() {
    if (config().actions) return window.location.assign(localizedPath("/agent-rewind"));
    const body = show(t("기존 로그로 세션 미리보기", "Preview past sessions"));
    info(body, t("로컬 로그에서 세션 시작 횟수를 확인해요. 일지 결산에는 합산되지 않아요.",
      "Preview session starts from local logs. They are counted separately from your journal recap."));
    cli(body, "rewind --sessions");
  }
  const agentNames = {
    codex: "Codex", claude: "Claude Code", gemini: "Gemini CLI", antigravity: "Antigravity",
    cursor: "Cursor", opencode: "OpenCode", cline: "Cline", "roo-code": "Roo Code",
    "kilo-code": "Kilo Code", "github-copilot": "GitHub Copilot", amp: "Amp",
    "factory-droid": "Factory Droid", aider: "Aider", pi: "Pi", crush: "Crush", goose: "Goose",
    "qwen-code": "Qwen Code", kimi: "Kimi CLI", windsurf: "Windsurf", zed: "Zed",
    "grok-build": "Grok Build", "kiro-cli": "Kiro CLI"
  };
  const agentName = id => Object.hasOwn(agentNames, id) ? agentNames[id] : id;
  let historyBusy = false;
  async function historyRequest(step, payload) {
    const res = await fetch("/api/history/" + step, {
      method: "POST", headers: {"Content-Type": "application/json", "X-A2T-Dashboard": "onboarding"},
      body: JSON.stringify(payload)
    });
    if (!res.ok) throw Error();
    const result = await res.json();
    if (result.status !== "ok" && !(step === "apply" && result.status === "saved")) throw Error();
    return result;
  }
  function historySetup(options = {}) {
    if (!config()?.actions) return;
    if (savedPendingIndex) return indexHelp(true);
    const body = show(t("기존 기록 가져오기", "Import agent history"));
    if (historyBusy) {
      info(body, t("이전 검색을 마치고 있어요. 잠시 후 다시 열어 주세요.", "A scan is finishing. Reopen this window in a moment."));
      return;
    }
    const sources = el("details", "history-sources", null, body);
    el("summary", "", t("이 기기에서 찾는 에이전트 22종", "22 agents we can check on this device"), sources);
    info(sources, Object.values(agentNames).join(" · "));
    info(body, t("미리보기를 누르면 로컬 로그를 읽고 날짜와 주제별로 정리해요. 가져오기를 확인하기 전에는 일지에 저장하지 않아요.",
      "Preview reads local history and groups activity by day and topic. Nothing is added to your journal until you confirm."));
    const fixed = config().import_mode;
    const choices = el("div", "history-choices", null, body);
    const selected = fixed || options.mode || "work";
    const modes = el("div", "history-modes", null, choices);
    for (const [id, title, hint] of [
      ["work", t("업무", "Work"), t("업무 요청만 선별", "Work requests only")],
      ["personal", t("개인 포함", "Personal"), t("일상 주제도 포함", "Include everyday topics")]
    ]) {
      const label = el("label", "", null, modes);
      const radio = el("input", "", null, label);
      radio.type = "radio";
      radio.id = "history-" + id;
      radio.name = "history-mode";
      radio.value = id;
      radio.disabled = !!fixed;
      radio.checked = id === selected;
      const copy = el("span", "", null, label);
      el("strong", "", title, copy);
      el("small", "", hint, copy);
    }
    info(choices, fixed
      ? t("현재 작업공간의 수집 범위와 차단 설정이 적용돼요.", "Your workspace sets the scope. Existing blocks still apply.")
      : t("첫 가져오기 후 이 일지의 범위가 고정돼요. ‘개인 포함’을 선택하면 개인용 수집 보호가 켜져요.",
        "Your first import sets the scope for this journal. Personal enables protected recording for personal use."));
    const filters = el("div", "history-filters", null, choices);
    const year = el("select", "", null, filters);
    year.id = "history-year";
    year.setAttribute("aria-label", t("연도", "Year"));
    el("option", "", t("모든 연도", "All years"), year).value = "";
    for (let y = new Date().getFullYear(); y >= 2000; --y) el("option", "", String(y), year).value = String(y);
    year.value = options.year || "";
    const label = el("label", "", null, filters);
    const archive = el("input", "", null, label);
    archive.id = "history-archived";
    archive.type = "checkbox";
    archive.checked = !!options.archived;
    el("span", "", t("Codex 보관 세션 포함", "Include archived Codex sessions"), label);
    const progress = el("p", "start-info", "", body);
    progress.id = "history-progress";
    progress.setAttribute("role", "status");
    const scan = action(body, t("가져올 기록 미리보기", "Preview records"), async () => {
      if (historyBusy || !config()?.actions) return;
      const settings = {mode: fixed || modes.querySelector(":checked").value,
        year: year.value ? Number(year.value) : null, archived: archive.checked};
      historyBusy = scan.disabled = choices.inert = true;
      scan.setAttribute("aria-busy", "true");
      progress.textContent = t("기록을 찾고 있어요. 몇 분 걸릴 수 있어요. 닫으면 저장하지 않아요.",
        "Scanning may take several minutes. Close this window to leave without saving.");
      try {
        const data = await historyRequest("preview", settings);
        if (panel.open && panel.contains(body)) historyPreview(data, settings);
      } catch {
        progress.textContent = t("기록을 읽지 못했어요. 작업공간과 수집 설정을 확인한 뒤 다시 시도하세요.",
          "Could not read history. Check the workspace and recording settings, then try again.");
      } finally {
        scan.setAttribute("aria-busy", "false");
        historyBusy = scan.disabled = choices.inert = false;
      }
    });
    scan.id = "history-preview";
    icon(scan, "search");
  }

  function historyPreview(data, settings) {
    const body = show(t("가져올 기록 확인", "Review your import"));
    body.id = "history-result";
    const n = value => value.toLocaleString();
    const agents = Object.entries(data.agents).filter(([, count]) => count > 0).sort((a,b) => b[1] - a[1]);
    const hasRecords = data.count > 0 && data.token;
    if (hasRecords) {
      const mode = settings.mode === "personal" ? t("개인 포함", "Personal") : t("업무", "Work");
      el("strong", "", mode + " · " + data.years.join(", "), body);
      const stats = el("div", "history-stats", null, body);
      for (const [value, title] of [[data.count, t("새 기록", "New records")],
          [data.days, t("기록일", "Days")], [agents.length, t("에이전트", "Agents")]]) {
        const stat = el("div", "", null, stats);
        el("strong", "", n(value), stat);
        el("small", "", title, stat);
      }
      info(body, agents.map(([id, count]) => agentName(id) + " " + n(count)).join(" · "));
      const topics = el("div", "history-topics", null, body);
      topics.id = "history-topics";
      topics.tabIndex = 0;
      topics.setAttribute("aria-label", t("분류할 주제", "Topics"));
      for (const entry of data.topics) {
        const row = el("div", "", null, topics);
        el("span", "", entry.path.split("/").join(" / "), row);
        el("strong", "", n(entry.count), row);
      }
      info(body, t("프로젝트명에는 작업 폴더 이름이 쓰일 수 있어요. 대화 원문은 옮기지 않아요. 에이전트·세션·날짜·주제별로 활동 요약을 한 건씩 저장하고 결산에 포함해요. 성과는 직접 확인해야 해요.",
        "Project names may use folder names. No transcripts are copied. Each agent, session, day and topic combination adds one activity summary to the journal and recaps. Achievements need your review."));
    } else {
      el("h3", "", t("새로 가져올 기록이 없어요", "No new records to import"), body);
      info(body, t("다른 연도를 확인하거나 이 기기에 에이전트 기록이 저장돼 있는지 살펴보세요.",
        "Try another year or check that this device contains local agent history."));
    }
    if (data.unchanged_files) info(body, t(
      "변경 없는 파일 " + n(data.unchanged_files) + "개는 본문을 다시 읽지 않았어요.",
      "Skipped the contents of " + n(data.unchanged_files) + " unchanged files."));
    const reasons = {
      policy: t("수집 정책에 따라 제외됨. 보호된 작업공간에서는 프로젝트와 주제 허용 범위를 확인하세요.",
        "Excluded by policy. In protected workspaces check project and topic permissions."),
      duplicate: t("이미 가져온 기록", "Already imported"),
      filtered: t("선택한 범위 또는 개인정보 필터로 제외됨", "Outside the selected scope or filtered for privacy"),
      compressed: t("압축 로그를 읽으려면 rewind 추가 패키지가 필요해요.", "Install the rewind extra to read compressed logs."),
      unreadable: t("읽을 수 없는 파일", "Unreadable files"),
      unsupported: t("지원하지 않는 형식", "Unsupported formats"),
      missing_date: t("날짜를 확인할 수 없음", "Missing dates")
    };
    const issues = [...Object.entries(data.skipped), ...Object.entries(data.warnings)].filter(([, count]) => count > 0);
    if (issues.length) {
      const details = el("details", "history-sources", null, body);
      details.open = !hasRecords;
      el("summary", "", t("건너뛴 항목과 주의사항", "Skipped items and warnings"), details);
      for (const [key, count] of issues)
        info(details, n(count) + " · " + (Object.hasOwn(reasons, key) ? reasons[key] : t("기타 제외 항목", "Other exclusions")));
    }
    const footer = el("div", "history-footer", null, panel);
    action(footer, t("범위 변경", "Change scope"), () => historySetup(settings), "soft").id = "history-change";
    action(footer, t("취소", "Cancel"), () => panel.close(), "soft").id = "history-cancel";
    if (hasRecords) {
      const apply = action(footer, t(n(data.count) + "건 가져오기", "Import " + n(data.count)), async () => {
        if (historyBusy || !config()?.actions) return;
        historyBusy = panel.inert = true;
        panel.oncancel = e => e.preventDefault();
        apply.setAttribute("aria-busy", "true");
        apply.textContent = t("저장 중…", "Saving…");
        try {
          const result = await historyRequest("apply", {token: data.token});
          if (!panel.open || !panel.contains(body)) return;
          if (result.status === "saved") {
            savedPendingIndex = true;
            return indexHelp(true);
          }
          const done = show(t("가져오기 완료", "Import complete"));
          info(done, t("일지에 활동 요약 " + n(result.count) + "건을 추가했어요.",
            result.count === 1 ? "Added one activity summary to your journal."
              : "Added " + n(result.count) + " activity summaries to your journal."));
          panel.addEventListener("close", () => {
            if (!panel.open && panel.contains(done)) window.location.reload();
          }, {once: true});
          const latest = Math.max(...result.years);
          if (Number.isInteger(latest)) {
            action(done, t(latest + "년 결산 보기", "View " + latest + " recap"),
              () => window.location.assign(localizedPath("/recap?period=" + latest))).id = "history-recap";
          }
          action(done, t("일지 보기", "View journal"),
            () => window.location.assign(localizedPath("/")), "soft").id = "history-journal";
        } catch {
          if (!panel.open || !panel.contains(body)) return;
          const retry = show(t("가져오기 확인 필요", "Check your import"));
          info(retry, t("기록이나 수집 정책이 바뀌었거나 미리보기가 만료됐을 수 있어요. 대시보드를 새로고침해 저장된 기록을 확인하고 다시 미리 보세요.",
            "The history or policy may have changed, or the preview expired. Refresh to check saved records before previewing again."));
          action(retry, t("새로고침", "Refresh"), () => window.location.reload());
        } finally {
          historyBusy = panel.inert = false;
          panel.oncancel = null;
          if (panel.open) $("setup-title").focus({preventScroll: true});
        }
      });
      apply.id = "history-apply";
    }
  }

  async function save(path, value, button, feedback) {
    if (button.disabled) return;
    let retry = false;
    const label = button.textContent;
    panel.inert = button.disabled = true;
    panel.oncancel = e => e.preventDefault();
    button.textContent = t("저장 중…", "Saving…");
    feedback.textContent = "";
    try {
      const res = await fetch(path, {method: "POST", headers: {
        "Content-Type": "application/json", "X-A2T-Dashboard": "onboarding"
      }, body: JSON.stringify({...value, visibility: host.revision()})});
      if (res.status === 400 && path === "/api/first-record") {
        retry = true;
        feedback.textContent = t("프로젝트명과 제목을 확인하고 개인정보, 링크, 코드 블록 없이 작업 내용을 적어 주세요.",
          "Check the project and title. Describe your work without personal details, links or code blocks.");
        return;
      }
      const result = await res.json();
      if (res.ok && path === "/api/first-record" && result.status === "saved") {
        savedPendingIndex = true;
        return indexHelp(true);
      }
      if (!res.ok || result.status !== "ok") throw Error();
      // Re-fetch the entire visible tree, including the new privacy revision.
      window.location.reload();
    } catch {
      feedback.textContent = path === "/api/first-record"
        ? t("저장 여부를 확인하지 못했어요. 입력값과 수집 정책을 확인하고 다시 작성하기 전에 대시보드를 새로고침하세요.",
          "Could not verify the save. Check your input and policy, then refresh before writing again.")
        : t("설정이나 원문이 변경됐을 수 있어요. 새로고침 후 다시 확인하세요.",
          "The source or settings may have changed. Refresh and check again.");
      if (path === "/api/first-record") {
        action(feedback.parentElement, t("대시보드 새로고침", "Refresh dashboard"), () => window.location.reload(), "soft");
      } else retry = true;
    } finally {
      button.textContent = label;
      button.disabled = !retry;
      panel.inert = false;
      panel.oncancel = null;
    }
  }
  function firstRecord() {
    if (savedPendingIndex) return indexHelp(true);
    const body = show(t("첫 기록 남기기", "Write your first entry"));
    if (config().protected) {
      info(body, t("보호된 작업공간에서는 허용된 프로젝트 폴더에서 등록한 주제로 작성하세요.",
        "In a protected workspace, use an allowed topic in an authorized project folder."));
      cli(body, "policy status");
      cli(body, "rules");
      cli(body, 'append --path "Projects/Sample Project/Planning/Requirements" --title "Plan" --content "Reviewed the requirements"');
      return;
    }
    if (!config().actions) {
      info(body, t("첫 기록은 로컬 대시보드에서 작성할 수 있어요.", "Write your first entry in the local dashboard."));
      cli(body, "dashboard");
      return;
    }
    info(body, t("오늘 일지에 저장하고 프로젝트별로 정리합니다. 비밀번호와 연락처는 입력하지 마세요.",
      "Save a note in today’s journal and organize it by project. Leave out passwords and contact details."));
    const form = el("form", "start-form", null, body);
    form.autocomplete = "off";
    const field = (name, title, placeholder, max) => {
      const label = el("label", "", title, form);
      const input = el(name === "content" ? "textarea" : "input", "", null, label);
      input.name = name;
      input.placeholder = placeholder;
      input.maxLength = max;
      input.required = true;
      return input;
    };
    const project = field("project", t("프로젝트", "Project"), t("예시 · 웹사이트", "e.g. Website"), 60);
    project.pattern = String.raw`[\p{L}\p{N} ._+&\(\)#\-]+`;
    project.title = t("글자, 숫자, 공백, . _ + & ( ) # - 사용 가능", "Letters, numbers, spaces and . _ + & ( ) # -");
    const title = field("title", t("제목", "Title"), t("예시 · 검색 속도 개선", "e.g. Faster search"), 120);
    const content = field("content", t("어떤 작업을 했나요?", "What did you do?"),
      t("작업 내용과 확인한 결과를 기록하세요.", "Describe your work and what you verified."), 4096);
    info(form, t("이 기록은 비공개로 시작합니다. 저장 후 결산에 포함할지 선택할 수 있어요.",
      "This entry starts private. After saving, choose whether to include it in recaps."));
    const feedback = el("p", "start-error", "", form);
    feedback.setAttribute("role", "alert");
    const submit = el("button", "primary", t("일지에 저장", "Save entry"), form);
    submit.id = "first-save";
    form.onsubmit = event => {
      event.preventDefault();
      for (const input of [project, title, content]) {
        if (!input.value.trim()) {
          feedback.textContent = t("빈 항목을 채워 주세요.", "Fill in the empty field.");
          return input.focus();
        }
      }
      save("/api/first-record", {project: project.value.trim(), title: title.value.trim(),
        content: content.value.trim()}, submit, feedback);
    };
    project.focus();
  }
  function scope(period) {
    if (!config().actions) return settings();
    const body = show(t("결산에 담을 기록", "Choose records for recaps"));
    const records = host.rows().filter(r => matchesPeriod(r.date, period)).sort((a,b) => b.date.localeCompare(a.date));
    info(body, (period ? fullLabel(period) : t("전체 기간", "All time")) + " · " +
      t("월간·분기·연간 결산과 Agent Rewind에 반영돼요. 원본 일지는 유지됩니다. 범위를 변경하면 공개 승인이 다시 필요해요.",
        "Your selection applies to monthly, quarterly and annual recaps and Agent Rewind. Journal entries are unchanged. Publishing requires a new approval after changing the scope."));
    const search = el("input", "scope-search", null, body);
    search.type = "search";
    search.autocomplete = "off";
    search.placeholder = t("프로젝트, 제목, 날짜 검색", "Find a project, title or date");
    search.setAttribute("aria-label", search.placeholder);
    const choices = new Map(), selected = row => choices.get(row.source_id) ?? row.eligible;
    const actions = el("div", "scope-actions", null, body);
    const count = el("span", "", null, actions);
    const toggle = action(actions, "", toggleMatches, "soft");
    const list = el("div", "scope-list", null, body);
    const footer = el("div", "scope-footer", null, panel);
    info(footer, t("상위 주제·세션에서 제외했거나 결산할 수 없는 기록은 잠겨 있어요. 저장 시 자동 생성된 결산 초안과 캐시가 초기화됩니다.",
      "Parent exclusions and ineligible records are locked. Saving clears generated recap drafts and caches."));
    const feedback = el("p", "start-error", "", footer);
    feedback.setAttribute("role", "alert");
    const apply = action(footer, "", () => {
      const changes = [...choices].map(([source_id, include]) => ({source_id, include}));
      save("/api/recap/scope", {choices: changes, scope_revision: config().scope_revision}, apply, feedback);
    });
    apply.id = "apply-scope";
    let matches = [], editable = [], limit = 60;
    function change(row, include) {
      if (row.eligible === include) choices.delete(row.source_id);
      else choices.set(row.source_id, include);
    }
    function state() {
      const all = editable.length && editable.every(selected);
      toggle.disabled = !editable.length || editable.length > 1000;
      toggle.textContent = all ? t("결과 선택 해제", "Deselect matches") : t("결과 모두 선택", "Select matches");
      count.textContent = t("검색 결과 " + matches.length + "건", matches.length + (matches.length === 1 ? " match" : " matches")) +
        " · " + t("전체 선택 " + records.filter(selected).length + "건", records.filter(selected).length + " selected");
      apply.textContent = t("변경 " + choices.size + "건 저장", "Save changes (" + choices.size + ")");
      apply.disabled = !choices.size || choices.size > 1000;
      feedback.textContent = choices.size > 1000 || editable.length > 1000
        ? t("한 번에 1,000건까지 변경할 수 있어요. 검색으로 범위를 좁히세요.", "Limit of 1,000 edits at once. Narrow the search.") : "";
    }
    function toggleMatches() {
      const include = !editable.every(selected);
      editable.forEach(row => change(row, include));
      draw();
    }
    function draw() {
      list.replaceChildren();
      for (const row of matches.slice(0, limit)) {
        const label = el("label", "", null, list);
        const box = el("input", "", null, label);
        box.type = "checkbox";
        box.disabled = !row.can_include;
        box.checked = selected(row);
        box.onchange = () => {change(row, box.checked);state();};
        const text = el("span", "", null, label);
        el("small", "", row.date + " · " + row.category.join(" / "), text);
        el("strong", "", row.title || row.date, text);
        if (!row.can_include) icon(label, "lock");
      }
      if (limit < matches.length) action(list, t("더 보기", "Show more"), () => {limit += 60;draw();}, "soft");
      if (!matches.length) info(list, t("일치하는 기록이 없어요.", "No matching records."));
      state();
    }
    search.oninput = () => {
      const terms = search.value.trim().toLowerCase().split(/\s+/);
      matches = records.filter(row => terms.every(term => [row.date,row.title,...row.category].join(" ").toLowerCase().includes(term)));
      editable = matches.filter(row => row.can_include);
      limit = 60;
      draw();
    };
    search.oninput();
    search.focus();
  }
  function startActions(parent, missing) {
    const actions = el("div", "start-actions", null, parent);
    const go = missing ? action(actions, t("색인 갱신 안내", "Refresh instructions"), () => indexHelp()) :
      action(actions, t("에이전트 연결하기", "Connect agents"), connectAgents);
    go.id = missing ? "index-help" : "connect-agents";
    icon(go, "arrow");
    if (config().actions) {
      const button = action(actions, t("기존 기록 가져오기", "Import agent history"), () => historySetup(), "import-button");
      button.id = "import-history";
      icon(button, "library");
    }
    const preview = action(actions, t("기존 로그로 세션 미리보기", "Preview past sessions"), goRewind, "session-preview");
    preview.id = "start-rewind";
    icon(preview, "play");
  }
  function shortcuts(parent, index) {
    const deck = el("div", "start-deck", null, parent);
    function card(key, title, help, fn) {
      const button = action(deck, "", fn, "start-card");
      const art = el("i", "", null, button);
      icon(art, key);
      const copy = el("span", "", null, button);
      el("strong", "", title, copy);
      el("small", "", help, copy);
      icon(button, "right");
      return button;
    }
    if (index) card("code", t("에이전트 연결하기", "Connect agents"),
      t("같은 일지에 여러 에이전트 연결", "Connect agents to one journal"), connectAgents).id = "connect-agents";
    else if (!host.rows().length) card("book", t("첫 기록 남기기", "Write your first entry"),
      t("프로젝트와 오늘 한 일 기록하기", "Start with a project and a note"), firstRecord).id = "first-record";
    else card("sparkles", t("결산에 담을 기록", "Choose records for recaps"),
      t("기록별로 포함 범위 설정하기", "Review which records are included"), () => scope(""));
    card("folder", t("기존 작업공간 열기", "Open a workspace"), t("저장된 A2T 일지 연결 방법", "Connect an existing A2T journal"),
      () => openExisting(show(t("기존 작업공간 열기", "Open a workspace"))));
    card("lock", t("기록과 개인정보", "Recording and privacy"), t("수집 정책과 결산 범위 확인하기", "Check policy and recap scope"), settings);
  }
  function indexHelp(saved = false) {
    const body = show(saved ? t("일지에 저장했어요", "Entry saved") : t("일지 색인 갱신", "Refresh the journal index"));
    info(body, saved ? t("색인만 갱신하지 못했어요. 다시 작성하지 말고 터미널에서 다음 명령을 실행한 뒤 대시보드를 새로고침하세요.",
      "Only the index update failed. Do not submit the entry again. Run this command in your terminal, then refresh the dashboard.") :
      t("기존 일지를 찾았어요. 터미널에서 다음 명령을 실행한 뒤 대시보드를 새로고침하세요.",
        "We found a journal. Run this command in your terminal, then refresh the dashboard."));
    cli(body, "update");
    action(body, t("다시 확인", "Check again"), () => window.location.reload());
  }
  function start(home) {
    const opt = config();
    if (!opt) return false;
    const missing = !opt.indexed && (opt.has_logs || host.rows().length > 0);
    const empty = !host.rows().length && !opt.has_logs;
    const landing = empty || missing;
    const storage = $("open-storage");
    storage.hidden = !opt.actions;
    storage.title = t("저장공간 관리", "Manage storage");
    storage.setAttribute("aria-label", storage.title);
    storage.onclick = () => openStorage({panel, show, el, action, info, t, agentName});
    const launch = $("get-started");
    launch.hidden = landing;
    launch.title = t("시작하기 및 Agent Rewind", "Get started and Agent Rewind");
    launch.setAttribute("aria-label", launch.title);
    launch.onclick = () => {
      const body = show(t("시작하기", "Get started"));
      startActions(body, missing);
      shortcuts(body, missing);
    };
    welcome.hidden = !landing;
    $("recap").classList.toggle("starting", landing);
    welcome.replaceChildren();
    if (!landing) return false;
    $("nav-home").textContent = t("대시보드", "Dashboard");
    $("nav-home").setAttribute("aria-current", home ? "page" : "false");
    $("switch-section").setAttribute("aria-current", home ? "false" : "page");
    $("screen").hidden = $("waiting").hidden = true;
    document.title = t("시작하기", "Get started") + " · Agent2Topic";
    const hero = el("div", "start-hero", null, welcome);
    const copy = el("div", "", null, hero);
    el("small", "", "AGENT2TOPIC  /  " + t("시작하기", "GET STARTED"), copy);
    el("h1", "", missing ? t("일지를 대시보드에 연결하세요", "Connect your journal") :
      t("여러 에이전트, 하나의 일지", "One journal for every agent"), copy);
    info(copy, missing ? t("일지를 찾았어요. 색인을 갱신하면 대시보드와 결산에서 볼 수 있어요.",
      "Journal files found. Refresh the index to see your records and recaps.") :
      t("어떤 에이전트로 작업해도 A2T가 기록을 날짜와 주제별로 정리해요. 연말엔 하나의 Agent Rewind로 돌아보세요.",
        "A2T organizes work from any connected agent by date and topic. Look back on the whole year in one Agent Rewind."));
    startActions(copy, missing);
    // Reuse the same local envelope and project marks as the rest of the dashboard.
    const art = el("div", "start-art", null, hero);
    art.setAttribute("aria-hidden", "true");
    const letter = $("edition").querySelector(".letter").cloneNode(true);
    letter.removeAttribute("style");
    letter.querySelector("#openMark")?.remove();
    art.append(letter);
    for (const [index, key] of ["code", "sparkles", "book"].entries()) {
      const tile = el("i", "tile-" + index, null, art);
      icon(tile, key);
    }
    shortcuts(welcome, missing);
    const privacy = el("div", "start-local", t("모든 기록은 이 기기에서 처리해요. 세션 미리보기는 일지 결산에 합산되지 않아요.",
      "Processed locally. Session previews are counted separately from your journal recap."), welcome);
    icon(privacy, "lock");
    return true;
  }
  function summary(period, report) {
    const opt = config();
    if (!opt) return false;
    hint.replaceChildren();
    const missing = !opt.indexed;
    const empty = report && !report.record_count;
    hint.hidden = !missing && !empty && (!report && opt.in_scope);
    if (hint.hidden) return false;
    const rows = host.rows().filter(r => matchesPeriod(r.date, period));
    const latest = !rows.length && host.rows().map(r => r.date.slice(0, 7)).sort().at(-1);
    let text, label, fn;
    if (missing) {
      text = t("일지의 색인을 갱신해야 결산에 반영돼요.", "Refresh the index to include existing entries in recaps.");
      label = t("색인 갱신 안내", "Refresh instructions");
      fn = () => indexHelp();
    } else if (!rows.length && latest && /^\d{4}-(0[1-9]|1[0-2])$/.test(latest)) {
      text = t("이 기간에 읽을 수 있는 기록이 없어요.", "No visible records in this period.");
      label = t(fullLabel(latest) + " 보기", "View " + fullLabel(latest));
      fn = () => selectPeriod(latest);
    } else {
      const eligible = rows.filter(r => r.eligible).length;
      text = !eligible ? t("결산에 포함된 기록이 없어요. 수동 기록과 기존 기록은 직접 선택해 주세요.",
        "No eligible records. Choose which manual and older records to include.")
        : t("이 기간의 기록 " + rows.length + "건 중 " + eligible + "건을 결산에 허용했어요.",
          rows.length === 1 ? "1 record is eligible for this period." :
            eligible + " of " + rows.length + " records are eligible for this period.");
      label = t("결산 포함 설정", "Recap settings");
      fn = () => scope(period);
    }
    if (report?.record_count && report.agent_counts) {
      const counts = Object.entries(report.agent_counts).sort((a,b) => b[1] - a[1] || a[0].localeCompare(b[0]));
      if (counts.length > 4)
        text += t("  ·  에이전트 " + counts.length + "개", "  ·  " + counts.length + " agents");
      else if (counts.length)
        text += "  ·  " + counts.map(([id, n]) => agentName(id) + " " + n).join("  ·  ");
    }
    info(hint, text);
    action(hint, label, fn, "soft").id = "manage-scope";
    hint.classList.toggle("compact", !!report && !empty);
    return !!empty;
  }
  function reset() {
    if (panel.open) panel.close();
    panel.replaceChildren();
    $("recap").classList.remove("starting");
    hint.hidden = welcome.hidden = true;
    welcome.replaceChildren();
    hint.replaceChildren();
  }
  return { start, summary, reset };
}
