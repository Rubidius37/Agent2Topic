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
// End of shared project marks.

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
  const ready = edition.status === "ready", replay = edition.status === "opened";
  const unavailable = edition.status === "unavailable";
  const locked = !ready && !replay;
  const year = edition.year;
  el("edition").hidden = false;
  el("editionYear").textContent = year;
  el("editionTitle").textContent = unavailable ? t("개봉 이력 확인 필요", "History unavailable") :
    replay ? t("개봉한 연말 결산", "Already opened") :
    ready ? t("한 해의 이야기가 도착했어요", "Your year is ready") :
    edition.days_left === 1 ? t("내일 개봉해요", "Opens tomorrow") :
    t("개봉까지 " + edition.days_left + "일", "Opens in " + edition.days_left + " days");
  el("editionNote").textContent = unavailable ? t("저장된 개봉일을 확인해 주세요.", "Check saved opening dates.") :
    locked ? t(edition.available_on.slice(0, 4) + "년 12월 20일부터 31일까지 열 수 있어요.",
      "Open December 20–31, " + edition.available_on.slice(0, 4) + ".") :
    replay ? t("12월 20일까지의 기록을 현재 허용 범위로 다시 보여 드려요.",
      "Through Dec 20, with your current permissions.") :
    t("12월 20일까지의 기록을 담았어요. 31일까지 열면 언제든 다시 볼 수 있어요.",
      "Through Dec 20. Open by Dec 31 to replay anytime.");
  el("lockMark").style.display = locked ? "" : "none";
  el("openMark").style.display = locked ? "none" : "";
  const button = el("annual-open");
  button.hidden = locked;
  button.textContent = replay ? t("다시 보기","Replay") : t("연말 결산 열기","Open Rewind");
  button.onclick = locked ? null : () => open(year);
  // The illustration shares the button's eligibility and in-flight guard.
  const letter = el("edition").querySelector(".letter");
  if (letter) {
    letter.style.cursor = locked ? "" : "pointer";
    letter.onclick = locked ? null : () => button.click();
  }
  const archive = el("archive");
  const years = edition.opened_years.filter(y => y !== year);
  archive.replaceChildren();
  archive.hidden = !years.length;
  if (years.length) {
    const label = document.createElement("span");
    label.textContent = t("개봉한 결산", "Opened editions");
    archive.append(label);
    for (const y of years) {
      const link = document.createElement("button");
      link.textContent = y;
      link.onclick = () => open(y);
      archive.append(link);
    }
  }
}
