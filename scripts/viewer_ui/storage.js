/* Only the local dashboard offers storage actions. Keep the inventory separate from the journal. */
async function openStorage({panel, show, el, action, info, t, agentName}) {
  const title = t("저장공간 관리", "Manage storage");
  const bytes = n => {
    for (const [factor, label] of [[1e9, "GB"], [1e6, "MB"], [1e3, "kB"]]) {
      if (n >= factor) return (n / factor).toLocaleString(undefined, {
        maximumFractionDigits: n >= 10 * factor ? 1 : 2
      }) + " " + label;
    }
    return n + " B";
  };
  const labels = {
    daily: t("날짜별 일지", "Daily logs"), topics: t("주제별 문서", "Topic documents"),
    reviews: t("주제별 리뷰", "Topic reviews"), backups: t("일지 백업", "Journal backups"),
    index: t("검색 인덱스", "Search index"), attachments: t("첨부 파일", "Attachments"),
    other: t("설정 및 기타", "Settings and other files")
  };
  const current = body => panel.open && panel.contains(body);
  async function request(step, data = {}) {
    const res = await fetch("/api/storage/" + step, {
      method: "POST", headers: {"Content-Type": "application/json", "X-A2T-Dashboard": "onboarding"},
      body: JSON.stringify(data)
    });
    if (!res.ok) throw Error();
    const json = await res.json();
    if (json.status !== "ok") throw Error();
    return json;
  }
  function error(body) {
    if (!current(body)) return;
    body.replaceChildren();
    info(body, t("저장공간을 다시 확인해 주세요. 백업이나 설정이 변경됐거나 다른 작업이 진행 중일 수 있어요.",
      "Check storage again. Backups or settings may have changed, or another operation is in progress."));
    action(body, t("다시 확인", "Check again"), () => summary(), "soft");
  }
  function breakdown(body, data) {
    const box = el("div", "space-box", null, body);
    const head = el("div", "space-row", null, box);
    el("strong", "", "A2T", head);
    el("b", "", bytes(data.total_bytes), head).id = "storage-total";
    const items = Object.entries(data.categories).filter(([, c]) => c.files).sort((a,b) => b[1].bytes - a[1].bytes);
    const bar = el("div", "space-bar", null, box);
    bar.setAttribute("aria-hidden", "true");
    for (const [key, item] of items) {
      const fraction = item.bytes / (data.total_bytes || 1);
      const segment = el("i", "space-" + key, null, bar);
      segment.style.width = fraction * 100 + "%";
      const row = el("div", "space-row", null, box);
      el("i", "space-" + key, null, row);
      el("span", "", labels[key], row);
      el("small", "", fraction < 0.01 && item.bytes ? "<1%" : Math.round(fraction * 100) + "%", row);
      el("strong", "", bytes(item.bytes), row);
    }
    if (!items.length) info(box, t("이 작업공간에 저장된 기록이 없어요.", "No journal files in this workspace yet."));
    if (data.skipped_count) info(box, t("링크 또는 접근할 수 없는 항목이 제외됐어요.", "Some links or inaccessible files were skipped."));
    const sources = el("div", "space-sources", null, body);
    const inspect = action(sources, t("에이전트 원본 로그 용량 확인", "Check agent log sizes"), async () => {
      inspect.disabled = true;
      try {
        const data = await request("sources");
        sources.replaceChildren();
        const groups = Object.entries(data.sources).sort((a,b) => b[1].bytes - a[1].bytes);
        if (!groups.length) info(sources, t("지원하는 위치에서 로그를 찾지 못했어요.", "No logs found in known locations."));
        for (const [key, item] of groups) {
          const row = el("div", "space-row", null, sources);
          el("span", "", agentName(key), row);
          el("strong", "", bytes(item.bytes), row);
        }
        info(sources, t("22종의 기본 위치에서 확인한 추정치예요. 공유 데이터베이스 전체와 Codex 보관함이 포함돼요. 원본은 A2T 용량과 별개이며 정리 대상에서 제외돼요.",
          "Estimates from known locations for 22 agents, including whole shared databases and archived Codex sessions. These files are separate from A2T and stay untouched."));
      } catch {
        inspect.disabled = false;
        inspect.textContent = t("로그 용량 다시 확인", "Retry log size check");
      }
    }, "soft");
    inspect.id = "storage-sources";
  }
  function retention(body, policy) {
    const header = el("div", "space-row", null, body);
    el("h3", "", t("백업 보관 설정", "Backup retention"), header);
    if (policy.automatic) {
      const off = action(header, t("자동 정리 끄기", "Turn off automatic cleanup"), async () => {
        off.disabled = true;
        try {
          await request("disable");
          if (current(body)) summary(t("자동 정리를 껐어요. 저장된 백업은 그대로예요.", "Automatic cleanup is off. Backups are unchanged."));
        } catch { error(body); }
      }, "soft");
      off.id = "storage-disable";
    }
    const form = el("div", "space-settings", null, body);
    const label = el("label", "space-row", null, form);
    el("span", "", t("모든 사본을 남길 기간", "Keep every backup for"), label);
    const days = el("select", "", null, label);
    days.id = "storage-days";
    for (const n of [...new Set([7, 14, 30, 90, policy.days])].sort((a,b) => a-b)) {
      el("option", "", t(n+"일", n+" days"), days).value = n;
    }
    days.value = policy.days;
    info(form, t("그 이전엔 일지 파일별로 하루의 마지막 자동 백업만 남겨요. 용량이 줄어드는 사본은 gzip으로 압축해요.",
      "For older dates, keep the last automatic backup of each journal file per day. Compress it with gzip when smaller."));
    const autoLabel = el("label", "space-auto", null, form);
    const auto = el("input", "", null, autoLabel);
    auto.type = "checkbox";
    auto.id = "storage-auto";
    auto.checked = auto.disabled = policy.automatic;
    el("span", "", t("일지 갱신 시 하루 한 번 자동 정리", "Clean automatically on journal updates, once per day"), autoLabel);
    const next = action(body, t("정리 효과 미리보기", "Preview cleanup"), async () => {
      days.disabled = auto.disabled = next.disabled = true;
      next.textContent = t("정리할 사본을 확인하고 있어요…", "Checking backups…");
      try {
        const data = await request("preview", {days: Number(days.value), automatic: auto.checked});
        if (current(body)) review(data, policy);
      } catch { error(body); }
    });
    next.id = "storage-preview";
  }
  function review(plan, policy) {
    const body = show(t("백업 정리 미리보기", "Preview backup cleanup"));
    const saving = el("div", "space-box space-saving", null, body);
    el("span", "", t("예상 확보 용량", "Estimated savings"), saving);
    el("b", "", bytes(plan.reclaim_bytes), saving).id = "storage-saving";
    const totals = el("div", "space-row", null, saving);
    const removed = plan.remove_count.toLocaleString(), zipped = plan.compress_count.toLocaleString();
    el("strong", "", t("이전 사본 삭제 " + removed + "개", "Remove " + removed + " older copies"), totals);
    el("strong", "", t("압축 " + zipped + "개", "Compress " + zipped), totals);
    info(body, t("최근 " + plan.days + "일의 자동 백업은 전부 남겨요. 그 이전은 일지 파일별로 하루의 마지막 백업만 남겨요.",
      "Keep every automatic backup from the last " + plan.days + " days, then the last one per journal file per day."));
    if (plan.automatic) info(body, t("이 설정으로 일지 갱신 시 하루 한 번 정리합니다.", "These settings will also run once a day when the journal updates."));
    if (plan.skipped_count) info(body, t("규칙에 맞지 않는 항목은 그대로 둡니다.", "Unrecognized items will be left alone."));
    if (plan.remove_count) el("p", "space-caution", t("삭제된 사본은 되돌릴 수 없어요. 원본 일지와 에이전트 로그는 유지돼요.",
      "Removed backups cannot be recovered. Your journal and agent logs stay intact."), body);
    const buttons = el("div", "space-buttons", null, body);
    const back = action(buttons, t("돌아가기", "Back"), () => summary(), "soft");
    back.id = "storage-back";
    const changed = plan.automatic && (!policy.automatic || policy.days !== plan.days);
    if (!(changed || plan.remove_count || plan.compress_count)) {
      info(body, t("지금 정리할 사본이 없어요.", "Nothing to clean up."));
      return;
    }
    const label = changed ? t("정리하고 설정 저장", "Clean and save settings") : t("백업 정리 실행", "Clean backups");
    const apply = action(buttons, label, async () => {
      panel.inert = back.disabled = apply.disabled = true;
      apply.textContent = t("적용 중…", "Applying…");
      try {
        const result = await request("apply", {token: plan.token});
        const size = bytes(result.reclaim_bytes);
        if (current(body)) summary(t("정리 완료 · " + size + " 확보", "Cleanup complete · " + size + " saved"));
      } catch { error(body); }
      finally { panel.inert = false; }
    });
    apply.id = "storage-apply";
  }
  async function summary(message) {
    const body = show(title);
    info(body, t("A2T 파일 용량을 계산하고 있어요…", "Measuring A2T files…")).setAttribute("role","status");
    try {
      const data = await request("show");
      if (!current(body)) return;
      body.replaceChildren();
      if (message) el("p", "space-done", message, body).setAttribute("role","status");
      breakdown(body, data);
      if (data.categories.backups.files || data.categories.daily.files || data.policy.automatic) retention(body, data.policy);
      else info(body, t("지금은 정리할 일지 백업이 없어요.", "No journal backups to clean up yet."));
    } catch { error(body); }
  }
  await summary();
}
