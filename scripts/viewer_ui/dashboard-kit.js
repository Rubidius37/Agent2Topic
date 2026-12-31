/* Shared by the viewer and the self-contained personal film. */
function createProjectMarks() {
  function svg(parent, name, attrs) {
    const n = document.createElementNS("http://www.w3.org/2000/svg", name);
    for (const [key, value] of Object.entries(attrs)) n.setAttribute(key, value);
    parent.append(n);
    return n;
  }
  const themes = [
    ["#e0ebff", "#2551db", "#739bff"],
    ["#d5f4ed", "#00695c", "#23b69c"],
    ["#ede6ff", "#6441c2", "#aa87ff"],
    ["#ffe9d5", "#ab4510", "#ff945b"],
    ["#ffe3ec", "#ad315c", "#fb739f"],
    ["#e5f2ce", "#436519", "#8abc32"],
    ["#fceccb", "#915810", "#f1b54b"],
    ["#def2fc", "#12638a", "#53b9dd"],
    ["#f5e6fb", "#8236a0", "#ce85ea"],
    ["#fce6e1", "#a74029", "#ef8a74"],
    ["#e6eaff", "#4746ad", "#8f90ed"],
    ["#dbf1e2", "#196744", "#55b985"],
  ];
  // Two independent dimensions keep projects recognizable without storing paths or names.
  function identity(topic) {
    let seed = 2166136261;
    for (const ch of topic.normalize("NFC")) seed = Math.imul(seed ^ ch.codePointAt(0), 16777619) >>> 0;
    return { color: (seed >>> 8) % themes.length, shape: seed % 12 };
  }
  function tone(node, g) {
    const [bg, ink, mid] = themes[g.color];
    node.style.setProperty("--paper", bg);
    node.style.setProperty("--ink", ink);
    node.style.setProperty("--mid", mid);
  }
  // Geometry is decorative. No inferred project types or performance scores.
  function mark(inside, g) {
    const art = svg(inside, "svg", { viewBox: "0 0 92 92", class: "mark", "aria-hidden": true });
    const [, ink, mid] = themes[g.color];
    const each = (n, fn) => {
      for (let i = 0; i < n; i++) fn(i);
    };
    switch (g.shape) {
      case 0:
        each(12, (i) =>
          svg(art, "ellipse", {
            cx: 46,
            cy: 46,
            rx: 40,
            ry: 14,
            fill: "none",
            stroke: i % 3 === 1 ? ink : mid,
            "stroke-width": 2.2,
            transform: "rotate(" + 15 * i + " 46 46)",
          }),
        );
        break;
      case 1:
        each(6, (i) =>
          svg(art, "path", {
            d: "M46 6 85 22 46 39 7 22Z",
            fill: i % 2 ? mid : ink,
            transform: "translate(0 " + (46 - i * 9) + ")",
          }),
        );
        break;
      case 2:
        each(18, (i) =>
          svg(art, "path", {
            d: "M42 5h8l-2 27h-4Z",
            fill: i % 2 ? mid : ink,
            transform: "rotate(" + 20 * i + " 46 46)",
          }),
        );
        break;
      case 3:
        each(6, (i) =>
          svg(art, "path", {
            d: "M8 44C20 18 30 19 47 31S73 43 85 17",
            transform: "translate(0 " + (i * 7 - 4) + ")",
            fill: "none",
            stroke: i % 2 ? mid : ink,
            "stroke-width": 4.2,
          }),
        );
        break;
      case 4:
        each(8, (i) =>
          svg(art, "path", {
            d: "M46 46C40 18 44-2 62 11Q76 25 46 46Z",
            fill: i % 2 ? mid : ink,
            transform: "rotate(" + i * 45 + " 46 46)",
          }),
        );
        break;
      case 5:
        each(16, (i) =>
          svg(art, "rect", {
            x: 7 + (i % 4) * 20,
            y: 7 + Math.floor(i / 4) * 20,
            width: 17,
            height: 17,
            rx: i % 3 ? 9 : 1,
            fill: (i + Math.floor(i / 4)) % 2 ? mid : ink,
          }),
        );
        break;
      case 6:
        each(5, (i) => svg(art, "circle", { cx: 46, cy: 46, r: 39 - i * 8, fill: i % 2 ? ink : mid }));
        break;
      case 7:
        each(4, (i) =>
          svg(art, "rect", {
            x: 9 + i * 18,
            y: 30 - i * 4,
            width: 14,
            height: 49,
            fill: i % 2 ? mid : ink,
            rx: 7,
            transform: "rotate(25 46 46)",
          }),
        );
        break;
      case 8:
        each(6, (i) =>
          svg(art, "path", {
            d: "M46 46 39 8 52 8 60 23Z",
            fill: i % 2 ? ink : mid,
            transform: "rotate(" + 60 * i + " 46 46)",
          }),
        );
        break;
      case 9:
        each(4, (i) =>
          svg(art, "path", {
            d: "M12 44 46 12V44Z",
            fill: i % 2 ? ink : mid,
            transform: "rotate(" + 90 * i + " 46 46)",
          }),
        );
        break;
      case 10:
        each(6, (i) =>
          svg(art, "circle", {
            cx: 46,
            cy: 22,
            r: 13,
            fill: i % 2 ? ink : mid,
            transform: "rotate(" + 60 * i + " 46 46)",
          }),
        );
        break;
      case 11:
        each(3, (i) =>
          svg(art, "rect", {
            x: 11 + i * 10,
            y: 11 + i * 10,
            width: 70 - i * 20,
            height: 70 - i * 20,
            rx: 17,
            fill: "none",
            stroke: i % 2 ? ink : mid,
            "stroke-width": 6,
          }),
        );
    }
  }
  return { svg, identity, tone, mark };
}

// Names and artwork travel with the report so the private player also works offline.
function createTopicLabels(report, t, identity, fallback = topic => topic.replace(/^Projects\//, "")) {
  const label = topic => report()?.topic_labels?.[topic];
  function name(topic) {
    if (report()?.grouped && topic === "group:") return t("미분류", "Ungrouped");
    return label(topic)?.name || fallback(topic);
  }
  function artwork(topic) {
    const value = label(topic);
    return value?.color != null ? {color: value.color, shape: value.shape} : identity(topic);
  }
  function context(item) {
    const project = name(item.topic);
    return item.group_topic ? name(item.group_topic) + " / " + project : project;
  }
  return { name, artwork, context };
}

function browserLanguage(fallback = "en") {
  const browser = window.navigator;
  const primary = browser?.languages?.[0] || browser?.language || fallback;
  return /^ko(?:[-_]|$)/i.test(primary) ? "ko" : "en";
}

function languageOverride() {
  const lang = new URLSearchParams(window.location.search).get("lang");
  return lang === "ko" || lang === "en" ? lang : null;
}

// End of shared project marks.

let languageAutomatic = true;

function dashboardLanguage(settings) {
  languageAutomatic = settings.language_auto !== false;
  return languageOverride() || (settings.language_auto === false
    ? settings.language : browserLanguage(settings.language));
}

function localizedPath(path) {
  const lang = languageOverride();
  return lang ? path + (path.includes("?") ? "&" : "?") + "lang=" + lang : path;
}

// Split along the longer edge near half the weight. No area floors or hidden buckets.
function layoutTopicMap(data, x, y, width, height, visit) {
  if (!data.length) return;
  if (data.length === 1) {
    visit(data[0], x, y, width, height);
    return;
  }
  const total = data.reduce((n, g) => n + g.count, 0);
  let index = 1,
    subtotal = data[0].count;
  while (
    index < data.length - 1 &&
    Math.abs(subtotal + data[index].count - total / 2) < Math.abs(subtotal - total / 2)
  ) {
    subtotal += data[index].count;
    index++;
  }
  const horizontal = width >= height;
  const cut = ((horizontal ? width : height) * subtotal) / total;
  layoutTopicMap(data.slice(0, index), x, y, horizontal ? cut : width, horizontal ? height : cut, visit);
  layoutTopicMap(
    data.slice(index),
    horizontal ? x + cut : x,
    horizontal ? y : y + cut,
    horizontal ? width - cut : width,
    horizontal ? height : height - cut,
    visit,
  );
}

// The server decides eligibility. Never infer permission from the client clock.
function presentEdition(edition, ko, open) {
  const el = id => document.getElementById(id);
  const t = (a, b) => ko ? a : b;
  const {status, year, days_left: left} = edition;
  const ready = status === "ready";
  const unavailable = status === "unavailable";
  const years = unavailable ? [] : edition.opened_years;
  const panel = el("edition");
  panel.hidden = false;
  panel.classList.toggle("mailbox", !ready);
  panel.classList.toggle("empty-box", !years.length);
  panel.classList.toggle("history-error", unavailable);
  const marker = el("editionYear");
  const soon = status === "locked" && left > 0 && left <= 19;
  marker.hidden = !ready && !soon;
  marker.textContent = ready ? year : !soon ? "" : left === 1
    ? t("내일 도착", "Tomorrow") : t("도착까지 " + left + "일", "In " + left + " days");
  marker.title = soon ? t("12월 20일부터 31일까지 개봉", "Open December 20–31") : "";

  const title = el("editionTitle"), note = el("editionNote");
  if (ready) {
    title.textContent = t("한 해의 이야기가 도착했어요", "Your year is ready");
    note.textContent = t("12월 20일까지의 기록을 담았어요. 31일까지 열면 언제든 다시 볼 수 있어요.",
      "Through Dec 20. Open by Dec 31 to replay anytime.");
  } else {
    title.textContent = t("연말 편지함", "Year-end letters");
    note.textContent = unavailable
      ? t("개봉 이력을 불러오지 못했어요. 저장된 개봉일을 확인해 주세요.", "Couldn’t load your letters. Check the saved opening dates.")
        : status === "empty" ? t(year + "년 12월 20일까지 결산에 포함된 기록이 없어요.",
          "No eligible records through Dec 20, " + year + ".")
        : years.length ? t("다시 펼쳐 볼 해를 선택하세요.", "Choose a year to read again.")
      : t("연말에 첫 편지를 열면 여기에 담겨요.", "Your first letter will appear here when you open it in December.");
  }
  const button = el("annual-open");
  button.hidden = !ready;
  button.textContent = t("연말 결산 열기", "Open Rewind");
  button.onclick = ready ? () => open(year) : null;
  const letter = panel.querySelector(".letter");
  if (letter) {
    letter.style.display = ready ? "" : "none";
    letter.style.cursor = ready ? "pointer" : "";
    letter.onclick = ready ? () => button.click() : null;
  }

  const archive = el("archive");
  archive.replaceChildren();
  archive.hidden = !years.length;
  archive.setAttribute("aria-label", t("개봉한 연말 결산", "Opened editions"));
  const fan = el("mail-fan");
  fan.replaceChildren();
  el("mail-drawer").hidden = ready;
  el("mail-count").textContent = unavailable ? "–" : t(years.length + "통",
    years.length + (years.length === 1 ? " letter" : " letters"));
  const visible = Math.min(5, years.length);
  for (const [i, y] of years.entries()) {
    const link = document.createElement("button");
    link.type = "button";
    link.textContent = y;
    link.setAttribute("aria-label", t(y + "년 결산 다시 보기", "Replay " + y));
    link.style.setProperty("--tone", String(Number(y) % 7 * 49));
    link.onclick = () => open(y);
    archive.append(link);
    if (ready || i >= visible) continue;

    // Fan out the latest letters. Every edition is also a keyboard-accessible year button.
    const offset = (i % 2 ? -1 : 1) * Math.ceil(i / 2) + (visible % 2 ? 0 : 0.5);
    const paper = document.createElement("button");
    paper.type = "button";
    paper.className = "keepsake";
    paper.tabIndex = -1;
    paper.title = link.getAttribute("aria-label");
    paper.setAttribute("aria-label", paper.title);
    paper.style.setProperty("--tone", String(Number(y) % 7 * 49));
    paper.style.setProperty("--x", (offset * (visible > 3 ? 26 : 41)) + "px");
    paper.style.setProperty("--tilt", (offset * (visible > 3 ? 10 : 16) - 3) + "deg");
    paper.style.setProperty("--drop", (Math.abs(offset) * 12) + "px");
    paper.textContent = y;
    paper.onclick = link.onclick;
    fan.prepend(paper);
  }
}
