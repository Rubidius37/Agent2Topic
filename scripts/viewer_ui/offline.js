"use strict";

// Standalone player. All personal strings go through textContent, never HTML.
function playRewind(data) {
  const embedded = window.parent !== window && location.hash === "#intro";
  if (!embedded) {
    const html = document.documentElement;
    html.lang = languageOverride() || (data.auto_language ? browserLanguage(html.lang) : html.lang);
  }
  const $ = (q) => document.querySelector(q),
    all = (q) => [...document.querySelectorAll(q)];
  const root = $("#root"),
    g = createProjectMarks(),
    audio = $("audio");
  const a = data.product === "Agent2Topic",
    ko = document.documentElement.lang === "ko";
  const t = (kr, en) => (ko ? kr : en);
  const number = (n) => n.toLocaleString(ko ? "ko" : "en");
  const days = (n) => number(n) + t("일", n === 1 ? " day" : " days");
  const sessions = !!data.sessions;
  const records = (n) => number(n) + (sessions
    ? t("개 세션", n === 1 ? " session" : " sessions")
    : t("건", n === 1 ? " record" : " records"));
  const month = (n) => (ko ? n + "월" : new Date(2000, n - 1, 1).toLocaleString("en", { month: "short" }));
  const short = (d) => d.slice(5).replace("-", ".");
  const dayAt = (date, i) => new Date(Date.parse(date) + i * 86400000).toISOString().slice(0, 10);
  const pad = (n) => String(n).padStart(2, "0");
  const range = (n, fn) => Array.from({ length: n }, (_, i) => fn(i)).join("");
  const product = a ? "a2t" : "l2t";
  const {name: fullName, artwork} = createTopicLabels(() => data, t, g.identity, path => path);
  const kindName = data.grouped ? t("그룹", "Groups") : a ? t("프로젝트", "Projects") : t("주제", "Topics");
  const marks = new Map();
  for (const path of [...data.stories.flatMap((s) => s.topics), ...(data.leaders || []).map((x) => x.topic)]) {
    const leaf = path.split("/").pop();
    if (!marks.has(leaf)) marks.set(leaf, new Set());
    marks.get(leaf).add(path);
  }
  function name(path) {
    if (data.topic_labels?.[path]) return fullName(path);
    const leaf = path.split("/").pop();
    return marks.get(leaf)?.size > 1 ? path : leaf;
  }
  function add(parent, tag, cls, text) {
    const n = document.createElement(tag);
    n.className = cls;
    if (text != null) n.textContent = text;
    parent.append(n);
    return n;
  }
  function label(el, text) {
    el.title = text;
    el.setAttribute("aria-label", text);
  }
  function icon(host, topic) {
    if (topic) g.mark(host, artwork(topic));
    else {
      const svg = $("header svg").cloneNode(true);
      svg.removeAttribute("id");
      svg.querySelector("path").removeAttribute("id");
      svg.setAttribute("class", "mark");
      host.append(svg);
    }
  }
  root.dataset.product = product;
  $("header b").textContent = a ? "Agent Rewind" : "Rewind";
  $("#app").textContent = sessions ? t("세션 미리보기", "Session preview") : data.product;
  $("header sup").textContent = data.period.slice(-2);
  $("#logo").setAttribute(
    "d",
    a
      ? "M7 24L17 7h5L12 24Zm9 0 7-12 6 12h-5l-1.5-3.3L21 24Z"
      : "M6 26 17 7h5L11 26Zm8 0 6-10h5l-3.5 6H30l-2.4 4Z",
  );
  $("#logo").setAttribute("fill", a ? "#315cf4" : "#00786b");
  $("#date").textContent = data.period + t(" · 12월 20일까지", " · Through Dec 20");
  const topicCount = number(data.topic_count) + (data.grouped
    ? t("개 그룹", data.topic_count === 1 ? " group" : " groups")
    : a
    ? t("개 프로젝트", data.topic_count === 1 ? " project" : " projects")
    : t("개 주제", data.topic_count === 1 ? " topic" : " topics"));
  const pages = [];
  function register(page, title, help, action, auto = action, reset = null) {
    page.setAttribute("aria-label", title);
    pages.push({ page, title, help, action, auto, reset, done: false });
  }
  const first = Date.parse(data.period + "-01-01");
  const length = 1 + (Date.parse(data.period + "-12-20") - first) / 86400000;
  const filled = new Set((data.calendar_days || []).map((d) => (Date.parse(d) - first) / 86400000));
  const yearPrompt = sessions ? t("에이전트와 대화를 시작한 날", "Days you started an agent session")
    : t("올해, 기록을 남긴 날", "Days you left a mark");
  const showMonths = t("숫자를 눌러 월별로 보기", "Tap the number for months");
  $(".hit strong").textContent = yearPrompt;
  $(".hit .sub").textContent = topicCount + " · " + records(data.record_count);
  $(".hit text").textContent = t("일", "days");
  if (!ko) $(".hit text").setAttribute("font-size", 34);
  // Center short numbers and keep the day unit next to the last digit.
  if (data.active_days < 100) {
    const shift = data.active_days < 10 ? 136 : 68;
    $("#digits").setAttribute("transform", "translate(" + shift + " 0)");
    $(".hit svg > g:last-child").setAttribute("transform", "translate(" + (586 - shift) + " 198) rotate(14)");
  }
  $(".calendar b").textContent = sessions ? t("세션을 시작한 날이 가장 많은 달은?", "Most days with new sessions?")
    : t("기록이 가장 잦았던 달은?", "Your busiest month");
  label($(".hit"), days(data.active_days) + " · " + showMonths);
  label($(".calendar"), sessions ? t("월별 세션을 시작한 날", "Days with session starts by month")
    : t("월별 기록일 수", "Active days by month"));
  const showCalendar = () => {
    $("#year").classList.add("show");
    $(".calendar").inert = false;
    $(".hit").inert = true;
  };
  $(".calendar").inert = true;
  $(".hit").onclick = showCalendar;
  register(
    $("#year"),
    yearPrompt,
    showMonths,
    showCalendar,
    showCalendar,
    () => {
      $("#year").classList.remove("show");
      $(".calendar").inert = true;
      $(".hit").inert = false;
    },
  );
  const counts = Array(12).fill(0);
  $(".rays").innerHTML = range(
    60,
    (i) =>
      '<path transform="rotate(' +
      i * 6 +
      ')" d="M0 0L-38 -1080H38Z" fill="' +
      (i % 2 ? "#04917065" : "#00ae782b") +
      '"/>',
  );
  $("#ticks").innerHTML = range(length, (i) => {
    const day = new Date(first + i * 86400000),
      m = day.getUTCMonth(),
      on = filled.has(i);
    if (on) counts[m]++;
    if (day.getUTCDate() === 1)
      $("#letters").innerHTML +=
        '<text class="month" text-anchor="middle" y="-445" font-size="21" fill="#feffeb" transform="rotate(' +
        ((i + 12) * 360) / length +
        ") rotate(" +
        (i + 12 > 88 && i + 12 < 266 ? 180 : 0) +
        ' 0 -452)">' +
        String(m + 1).padStart(2, "0") +
        "</text>";
    return (
      '<g transform="rotate(' +
      (i * 360) / length +
      ')"><path stroke="' +
      (on ? ["#e3fd52", "#ffc44c", "#ff927d", "#a6f1ba"][Math.floor(m / 3)] : "#81b2a2") +
      '" stroke-width="' +
      (on ? 4.55 : 2.9) +
      '" d="M0 -389V-' +
      (on ? 431 : 400) +
      '" /></g>'
    );
  });
  $("#digits").innerHTML = range(
    24,
    (i) =>
      '<text x="' +
      (222 + (23 - i) * 0.64) +
      '" y="' +
      (210 + (23 - i) * 0.8) +
      '" fill="' +
      (i === 23 ? "#edff58" : i < 3 ? "#022f2b" : i < 14 ? "#ff562f" : "#fff5d7") +
      '" stroke="' +
      (i === 23 ? "#edff58" : "#092d28") +
      '" stroke-width="' +
      (i === 23 ? 4 : 1) +
      '" font-family="Arial Black,Arial" font-size="278" letter-spacing="-16" text-anchor="middle" transform="translate(46 7) scale(1 1.2)" font-weight="1000">' +
      Number(data.active_days) +
      "</text>",
  );
  const peak = Math.max(1, ...counts),
    scale = 190 / peak;
  $(".calendar svg").innerHTML = range(
    12,
    (i) =>
      '<g transform="translate(' +
      (i * 41 + 20) +
      ' 0)" style="--arrive:' + (300 + 46 * i) + 'ms"><rect fill="' +
      (counts[i] === peak ? "#ff8a63" : "#dcff60") +
      '" width="31" height="' +
      counts[i] * scale +
      '" x="-15" y="' +
      (226 - counts[i] * scale) +
      '" rx="4"/><text text-anchor="middle" y="254" font-size="21" fill="#d3ffc4">' +
      (i + 1) +
      '</text><text text-anchor="middle" y="' +
      (214 - counts[i] * scale) +
      '" font-size="22" fill="#fff">' +
      counts[i] +
      "</text></g>",
  );
  const peaks = counts.flatMap((n, i) => (n === peak ? [month(i + 1)] : []));
  $(".calendar span").textContent =
    peaks.slice(0, 3).join(" · ") + (peaks.length > 3 ? " …" : "") + "  /  " + days(peak);
  add($(".calendar"), "small", "year-sum", days(data.active_days) + "  ·  " + records(data.record_count));
  const flare = '<path d="M0 -98C7 -20 15 -12 93 0C15 9 10 16 0 98C-9 16 -14 11 -92 0C-13 -9 -7 -16 0 -98Z"/>';
  all(".star").forEach(
    (s) =>
      (s.innerHTML =
        '<g transform="translate(4 8)" fill="#003328">' +
        flare +
        '</g><g fill="#fff7cb">' +
        flare +
        '</g><g transform="scale(.55)" fill="#fcaf41">' +
        flare +
        "</g>"),
  );
  $("#ropes").innerHTML = range(
    13,
    (i) =>
      '<path stroke="' +
      (i % 3 === 0 ? "#fbdefd" : "#ad8cf3") +
      '" d="M-40 ' +
      (209 + i * 13) +
      "C220 " +
      (687 + i * 17) +
      " 90 " +
      (810 + i * 30) +
      " 674 " +
      (778 + i * 17) +
      "S1126 " +
      (-158 + i * 9) +
      " 1460 " +
      (106 + i * 18) +
      '"/>',
  );
  $("#sun").setAttribute(
    "d",
    "M" +
      range(56, (i) => {
        let r = i % 2 ? 88 : 97,
          a = (i * Math.PI) / 28;
        return (100 + Math.cos(a) * r).toFixed(2) + " " + (100 + Math.sin(a) * r).toFixed(2) + " ";
      }) +
      "Z",
  );

  $("#bands").innerHTML =
    '<use href="#wire" fill="none" stroke="#070561" stroke-width="70" y="12"/><use href="#wire" stroke-width="70" stroke="url(#silver)" fill="none"/>' +
    range(
      8,
      (i) =>
        '<use href="#wire" fill="none" stroke="' +
        (i < 3 ? "#ffffff6e" : "#07034a23") +
        '" y="' +
        (-16 + i * 4) +
        '" stroke-width="1.6"/>',
    );
  $("#bands").insertAdjacentHTML("beforeend",
    '<use href="#wire" class="trail" stroke="#fff" stroke-width="5" stroke-linecap="round" fill="none"/>');
  $("#shine").innerHTML = [
    [170, 405, 0.48],
    [1250, 295, 0.92],
    [994, 60, 0.31],
    [415, 750, 0.5],
    [1168, 737, 0.28],
  ]
    .map(
      ([x, y, k]) =>
        '<g fill="#fff" transform="translate(' + x + " " + y + ") scale(" + k + ')">' + flare + "</g>",
    )
    .join("");

  // Top four by distinct active dates. Keep the original paths for the dashboard marks.
  function shelf() {
    const books = data.leaders || [];
    if (!books.length) return;
    const title = data.grouped ? t("가장 자주 찾은 그룹", "Your most visited groups") : a
      ? t("가장 자주 찾은 프로젝트", "Your most visited projects")
      : t("자꾸만 펼쳐 본 주제들", "Topics you kept opening");
    const colors = [
      ["#fa5024", "#fff6d5", 5, 0, 85, 30],
      ["#e5ff50", "#35205d", 1, 29, 92, 24],
      ["#4720b0", "#ffebfa", 10, 52, 80, 24],
      ["#f9a8e3", "#29144a", 0, 75, 95, 25],
    ];
    $(".eyebrow").textContent = "VOL. " + data.period.slice(-2) + "   ✳   TOP " + books.length;
    $(".library h2").textContent = title;
    $(".seal textPath").textContent = ("REWIND ✶ " + data.period + " ✶ ").repeat(2);
    $(".stack").style.setProperty("--size", books.length);
    $("#caption").textContent = name(books[0].topic) + " · " + days(books[0].active_days);
    let picked = -1, resizePages;
    books.forEach(({ topic, active_days }, i) => {
      const [cloth, text, x, y, w, h] = colors[i];
      const el = add($(".stack"), "button", "spine");
      el.style.cssText =
        "--cloth:" +
        cloth +
        ";--x:" +
        x +
        "%;--y:" +
        (y + 12 * (4 - books.length)) +
        "%;--w:" +
        w +
        "%;--h:" +
        h +
        "%;--d:" +
        (books.length - i - 1) * 0.1 +
        "s;z-index:" +
        (4 - i) +
        ";color:" +
        text;
      add(el, "span", "binding");
      add(el, "span", "pages");
      if (!i) add(el, "span", "lid");
      if (i === books.length - 1) add(el, "span", "bookmark");
      add(el, "span", "serial", pad(i + 1));
      icon(add(el, "span", "stamp"), topic);
      const b = add(el, "b", "", name(topic));
      const width = [...b.textContent].reduce((n, c) => n + (c.charCodeAt(0) > 255 ? 1 : 0.59), 0);
      b.style.fontSize = Math.min(i ? 5.55 : 6.4, 35 / width) + "cqw";
      if (width > 11) b.style.fontSize = "3.6cqw";
      add(el, "em", "", active_days);
      add(el, "small", "", t("일", active_days === 1 ? "day" : "days"));
      el.style.setProperty("--label", "#fffdf2");
    });
    const shelf = $("#shelf");
    const book = add(shelf, "article", "book");
    const spread = add(book, "div", "spread");
    const front = add(spread, "div", "front-board");
    const liner = add(spread, "div", "endpaper");
    const right = add(spread, "div", "chapter");
    const controls = add(book, "div", "volumes");
    const volumes = books.map((entry, index) => {
      const button = add(controls, "button", "reading-control volume");
      button.style.setProperty("--binding", colors[index][0]);
      icon(button, entry.topic);
      add(button, "span", "", pad(index + 1));
      label(button, name(entry.topic));
      button.onclick = () => read(index);
      return button;
    });
    const back = add(controls, "button", "reading-control stack-link", t("책장으로", "Bookshelf"));
    back.onclick = () => {
      reset();
      phase("playing");
      afterMotion(pages[position], () => phase("ready"));
    };
    function read(index) {
      if (index === picked) return;
      const item = books[index];
      resizePages?.disconnect();
      const parts = data.book_pages?.[item.topic] || [];
      const spine = all(".spine")[index];
      const bounds = spine.getBoundingClientRect();
      const change = picked >= 0;
      picked = index;
      book.hidden = false;
      shelf.classList.add("reading");
      $(".library").inert = true;
      const [cloth, ink] = colors[index];
      book.style.setProperty("--binding", cloth);
      book.style.setProperty("--type", ink);
      const rect = spread.getBoundingClientRect();
      book.style.setProperty("--from", (bounds.top + bounds.height / 2 - rect.top - rect.height / 2) + "px");
      all(".spine").forEach((v, i) => {
        v.classList.toggle("open", index === i);
        v.setAttribute("aria-pressed", index === i);
        volumes[i].setAttribute("aria-pressed", index === i);
      });
      const path = data.topic_labels?.[item.topic] ? [fullName(item.topic)] : item.topic.split("/");
      const heading = name(item.topic);
      const series = "VOL. " + pad(index + 1) + "   /   " + data.period;
      front.replaceChildren();
      add(front, "small", "", series);
      icon(front, item.topic);
      add(front, "b", "", heading);
      liner.replaceChildren();
      add(liner, "small", "", series);
      icon(liner, item.topic);
      add(liner, "h3", "", path.at(-1));
      add(liner, "p", "", path.slice(0, -1).join(" / "));
      add(liner, "strong", "", days(item.active_days));
      add(liner, "span", "", records(item.record_count));
      right.replaceChildren();
      const head = add(right, "div", "chapter-title");
      add(head, "b", "", sessions ? t("월별 세션", "Monthly sessions")
        : a ? t("세부 기록", "Chapters") : t("기록한 날", "Journal dates"));
      add(head, "small", "", data.period + "  ✳  " + pad(index + 1));
      const list = add(right, "ol", "lines");
      list.tabIndex = 0;
      list.setAttribute("aria-label", fullName(item.topic));
      for (const [j, part] of parts.entries()) {
        const row = add(list, "li", "");
        row.style.setProperty("--order", Math.min(j, 4));
        const dates = short(part.start) + (part.end && part.start !== part.end ? " – " + short(part.end) : "");
        if (a) {
          const path = part.branch.split(" / ");
          const leaf = path.pop();
          add(row, "b", "", sessions ? month(Number(leaf.slice(-2))) : leaf || t("프로젝트 공통", "General"));
          add(row, "small", "", [...path, dates + "  ·  " + days(part.days)].join("  /  "));
        } else {
          add(row, "b", "", dates + "   " + weekdays[new Date(part.start).getUTCDay()]);
          const others = part.alongside.map(name);
          if (others.length) add(row, "small", "", t("같은 날  ", "Also that day  ") + others.join(" · "));
        }
        add(row, "strong", "", records(part.records));
      }
      if (!parts.length) add(list, "li", "", fullName(item.topic) + " · " + records(item.record_count));
      const foot = add(right, "div", "chapter-foot");
      add(foot, "span", "", a && !sessions ? t("기록 수 순", "By record count") : t("날짜순", "By date"));
      const pagination = add(foot, "div", "pagination");
      const earlier = add(pagination, "button", "reading-control", "‹");
      const counter = add(pagination, "span", "");
      const later = add(pagination, "button", "reading-control", "›");
      label(earlier, t("앞쪽 읽기", "Previous page"));
      label(later, t("뒷쪽 읽기", "Next page"));
      counter.setAttribute("aria-live", "polite");
      const rows = [...list.children];
      let starts, current;
      function display(n) {
        current = n;
        const until = starts[n + 1] ?? rows.length;
        rows.forEach((row, j) => {
          row.hidden = j < starts[n] || j >= until;
          row.style.setProperty("--order", Math.min(j - starts[n], 4));
        });
        list.scrollTop = 0;
        counter.textContent = (n + 1) + " / " + starts.length;
        earlier.hidden = n === 0;
        later.hidden = n === starts.length - 1;
      }
      function turn(n) {
        if (n < 0 || n >= starts.length) return;
        book.classList.remove("browse", "unfold");
        void book.offsetWidth;
        book.classList.add("browse");
        display(n);
        phase("playing");
        afterMotion(pages[position], () => phase("ready"));
      }
      earlier.onclick = () => turn(current - 1);
      later.onclick = () => turn(current + 1);
      // Measure in layout space, independent of perspective and the cover rotation.
      let lastSize;
      const paginate = () => {
        const size = [list.clientWidth, list.clientHeight].join("/");
        if (size === lastSize || !list.clientHeight) return;
        lastSize = size;
        const first = starts?.[current] || 0;
        rows.forEach(row => row.hidden = false);
        starts = [0];
        let height = 0;
        rows.forEach((row, j) => {
          if (height && height + row.offsetHeight > list.clientHeight - 2) {
            starts.push(j);
            height = 0;
          }
          height += row.offsetHeight;
        });
        display(starts.filter(i => i <= first).length - 1);
      };
      book.classList.remove("browse", "unfold");
      void book.offsetWidth;
      book.classList.add(change ? "browse" : "unfold");
      paginate();
      resizePages = new ResizeObserver(paginate);
      resizePages.observe(list);
      if (change || pages[position].done) {
        phase("playing");
        afterMotion(pages[position], () => phase("ready"));
      }
    }
    const weekdays = ko ? [..."일월화수목금토"].map(d => d + "요일") :
      ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];
    const reset = () => {
      resizePages?.disconnect();
      book.hidden = true;
      shelf.classList.remove("reading");
      $(".library").inert = false;
      picked = -1;
      all(".spine").forEach(v => {
        v.classList.remove("open");
        v.setAttribute("aria-pressed", false);
      });
    };
    book.hidden = true;
    books.forEach((item, i) => {
      const button = all(".spine")[i];
      button.onclick = () => read(i);
      label(button, fullName(item.topic) + " · " + days(item.active_days));
    });
    const pull = () => read(0);
    register(shelf, title, t("한 권 골라 펼치기", "Choose a book"), pull, pull, reset);
  }

  function pass(story) {
    const e = story.evidence,
      path = story.topics[0],
      b = $(".pass");
    const title = data.grouped ? t("한 그룹의 최장 기록", "Longest group streak")
      : sessions ? t("한 프로젝트의 연속 세션 시작일", "Longest run of new sessions") : a
      ? t("한 프로젝트의 최장 기록", "Longest project streak")
      : t("가장 길게 이어진 기록", "Your longest streak");
    const flip = t("패스 뒤집기", "Flip the pass");
    label(b, title + " · " + days(e.days) + " · " + flip);
    $(".front .content b").textContent = title;
    $(".huge em").textContent = e.days;
    $(".huge em").style.fontSize = (e.days > 99 ? 16 : e.days > 9 ? 23 : 35) + "cqw";
    $(".huge strong").innerHTML = t("일<br>연속", "days<br>in a row");
    $(".front .serial").textContent = short(e.start) + " → " + short(e.end);
    $(".foil small").textContent = a ? "PROJECT PASS" : "JOURNAL PASS";
    const tag = path ? name(path) : data.product;
    $(".foil strong").textContent = tag;
    $(".back b").textContent = tag + " · " + days(e.days);
    icon($(".foil"), path);
    icon($(".back b"), path);
    $(".back b").prepend($(".back .mark"));
    const grid = $(".stamps");
    const columns = e.days <= 30 ? Math.min(e.days, 10) : e.days <= 60 ? 12 : 28;
    grid.style.setProperty("--n", columns);
    grid.style.setProperty("--rows", Math.ceil(e.days / columns));
    grid.classList.toggle("dense", e.days > 10);
    if (e.days > 60) grid.classList.add("dots");
    if (e.days > 30) grid.classList.add("compact");
    for (let i = 0; i < e.days; i++) {
      const day = dayAt(e.start, i);
      const stamp = add(grid, "span", "", e.days <= 60 ? day.slice(-2) : "");
      if (i === 0 || day.endsWith("-01")) stamp.classList.add("new-month");
      stamp.title = day;
      stamp.style.setProperty("--arrive", 490 + Math.round(810 * i / e.days) + "ms");
      stamp.style.rotate = [2, -6, 3, -1, 6, -4, 0, -6, 4][i % 9] + "deg";
    }
    $(".back .serial").textContent = path
      ? days(e.active_days) + " · " + records(e.record_count)
      : e.start + " → " + e.end;
    $(".tagline").textContent = (path ? fullName(path) + " · " : "") + e.start + " → " + e.end;
    b.onclick = () => b.setAttribute("aria-pressed", true);
    const turn = () => b.click();
    register($("#run"), title, flip, turn, turn, () => b.setAttribute("aria-pressed", false));
  }

  // Editorial scenes built from the same approved facts as the calendars and passes.
  function drawStory({ kind, topics, evidence: e }) {
    const page = add(root, "section", "poster");
    page.dataset.kind = kind;
    const art = add(page, "div", "composition");
    const kicker = add(art, "small", "kicker");
    const heading = add(art, "h2", "");
    const object = add(art, "div", "object");
    const detail = add(art, "p", "detail");
    detail.setAttribute("aria-live", "polite");
    const subject = topics[0],
      subjectName = subject ? name(subject) : "";
    add(page, "div", "grain");
    let reset;
    function finish(skin, title, hint, action, auto = action) {
      page.classList.add(skin);
      heading.textContent = title;
      kicker.textContent = data.period + "   /   " + skin.toUpperCase();
      register(page, title, hint, action, auto, reset);
    }
    function tile(path, index) {
      const button = add(object, "button", "tile");
      button.style.setProperty("--index", index);
      label(button, fullName(path));
      icon(add(button, "span", "symbol"), path);
      add(button, "b", "", name(path));
      return button;
    }
    function flip(b, delay, update) {
      reset = () => {
        b.setAttribute("aria-pressed", false);
        page.classList.remove("turned");
        update(false);
      };
      b.onclick = () => {
        b.setAttribute("aria-pressed", true);
        page.classList.add("turned");
        revealAt(page, delay, () => update(true));
      };
      reset();
      return () => b.click();
    }
    // A guess and a neutral reveal have distinct endings. The score is the
    // actual measure behind the answer; the celebration never alters it.
    function verdict(choice, winner, answer, fact, ratio) {
      const state = choice == null ? "answer" : choice === winner ? "correct" : "missed";
      page.dataset.verdict = state;
      const ticket = add(art, "div", "verdict");
      ticket.setAttribute("role", "status");
      const badge = add(ticket, "div", "prize");
      const ribbon = state === "correct" ? t("정답!", "YES!") : state === "missed"
        ? t("아깝다!", "OOPS!") : t("정답은", "REVEAL");
      add(badge, "b", "", ribbon);
      const copy = add(ticket, "div", "evidence");
      add(copy, "b", "", answer);
      add(copy, "span", "", fact);
      if (ratio != null) {
        const meter = add(copy, "div", "measure");
        add(meter, "i", "").style.width = 100 * ratio + "%";
      }
      const foam = add(page, "div", "streamers");
      foam.setAttribute("aria-hidden", "true");
      const amount = state === "correct" ? 38 : 14;
      for (let i = 0; i < amount; i++) {
        const flake = add(foam, "i", "");
        const theta = i * 2 * Math.PI / amount;
        flake.style.setProperty("--dx", Math.cos(theta) * (39 + i % 7 * 4) + "vw");
        flake.style.setProperty("--dy", Math.sin(theta) * (30 + i % 5 * 7) + "vh");
        flake.style.setProperty("--lag", (i % 5) * 42 + "ms");
      }
      if (choice != null) tap();
    }
    function clearVerdict() {
      delete page.dataset.verdict;
      page.querySelector(".verdict")?.remove();
      page.querySelector(".streamers")?.remove();
    }
    if (kind === "first_page" || kind === "discovery" || kind === "debut") {
      const opening = kind === "first_page",
        when = e.day || e.first_day || e.start;
      const b = tile(subject, 0);
      const scene = add(b, "span", "print");
      icon(scene, subject);
      const date = add(scene, "strong", "", short(when));
      add(b, "span", "tape");
      const imprint = add(b, "span", "photo-stamp");
      add(imprint, "small", "", opening ? "NO. 01" : "DEBUT");
      add(imprint, "strong", "", short(when));
      const hint = sessions ? t("사진을 눌러 프로젝트 보기", "Tap to reveal the project")
        : t("사진을 눌러 기록 보기", "Tap the print to reveal");
      label(b, hint);
      const action = flip(b, 540, (on) => {
        date.textContent = on && !opening ? days(e.active_days || e.days) : short(when);
        b.querySelector("b").textContent = on ? subjectName : when;
        detail.textContent = on
          ? opening
            ? t("첫날 기록한 대표 주제 " + e.primary_topics + "개 중 하나", "One of " + e.primary_topics + " primary topics on day one")
            : t(short(when) + " 첫 등장", "First seen " + short(when)) + (e.count ? " · " + records(e.count) : "")
          : sessions ? t("이날 처음 등장한 프로젝트는?", "Which project first appeared that day?")
          : t("이 날짜에 어떤 기록이 있었을까요?", "What did you record that day?");
      });
      finish(
        "polaroid",
        opening
          ? t("올해의 첫 페이지", "The first page")
          : data.grouped ? t("올해 뒤늦게 등장한 그룹", "A late arrival") : a
            ? t("올해 뒤늦게 등장한 프로젝트", "A late arrival")
            : t("새롭게 만난 주제", "A new discovery"),
        hint,
        action,
      );
    } else if (kind === "interest" || kind === "topic_map") {
      const interest = kind === "interest";
      const title = interest
        ? t("올해의 관심사", "A recurring interest")
        : t("나의 기록 지도", "Your topic map");
      const hint = t("레코드를 눌러 펼치기", "Spin the record");
      const sound = add(object, "div", "soundwave");
      sound.setAttribute("aria-hidden", "true");
      for (let i = 0; i < 43; i++) {
        const bar = add(sound, "i", "");
        bar.style.setProperty("--h", 7 + ((i + 3) * 17 % 31) + "vmin");
        bar.style.setProperty("--beat", i % 7 * -97 + "ms");
        bar.style.setProperty("--sweep", Math.abs(i - 21) * 28 + "ms");
      }
      const disc = add(object, "button", "vinyl");
      label(disc, hint);
      const sleeve = add(disc, "span", "sleeve");
      for (const item of interest ? [{ topic: subject }] : data.leaders || []) icon(sleeve, item.topic);
      const stat = add(disc, "strong", "");
      const track = add(disc, "span", "single");
      add(track, "b", "", interest ? Math.round(100 * e.active_days / e.total_days) + "%" : number(e.topic_count));
      add(track, "small", "", interest ? t("전체 기록일 중", "of active days") : t("전체 주제", "total topics"));
      const action = flip(disc, 460, (on) => {
        stat.textContent = interest
          ? on
            ? days(e.active_days)
            : "?"
          : on
            ? number(e.root_count)
            : number(e.topic_count);
        detail.textContent = interest
          ? (on ? days(e.active_days) + " / " + days(e.total_days) + " · " : "") + fullName(subject)
          : on
            ? t(
                "상위 분류 " + e.root_count + "개 · 여러 주제를 기록한 날 " + days(e.shared_days),
                e.root_count + (e.root_count === 1 ? " category · " : " categories · ") + days(e.shared_days) + " with multiple topics",
              )
            : topicCount;
      });
      finish("record", title, hint, action);
    } else if (kind === "companions" || kind === "duet") {
      const shared = e.shared_days ?? e.shared;
      const join = t("두 아이콘을 눌러 연결하기", "Tap both to connect");
      const buttons = topics.map((path, i) => {
        const b = tile(path, i);
        b.setAttribute("aria-pressed", false);
        b.onclick = () => {
          if (b.getAttribute("aria-pressed") === "true") return;
          b.setAttribute("aria-pressed", true);
          detail.textContent = fullName(path) + (e.active_days ? " · " + days(e.active_days[i]) : "");
          if (buttons.every((x) => x.getAttribute("aria-pressed") === "true")) {
            page.classList.add("joined");
            revealAt(page, 550, () => {
              total.textContent = days(shared);
              const base = e.days ?? Math.min(...e.active_days || [0]);
              detail.textContent = sessions ? t("두 프로젝트에서 모두 세션을 시작한 날", "Days with starts in both projects")
                : base
                ? t("더 적게 기록한 쪽의 " + days(base) + " 중 " + days(shared) + "을 함께했어요.",
                    days(shared) + " together out of " + days(base) + " for the less frequent topic.")
                : t("함께 기록한 날", "Days recorded together") + " · " + days(shared);
            });
          }
        };
        return b;
      });
      const total = add(object, "strong", "joint", "+");
      const pair = add(object, "div", "pairing");
      pair.setAttribute("aria-hidden", "true");
      for (const angle of [-24, 24]) {
        add(pair, "i", "").style.rotate = angle + "deg";
      }
      detail.textContent = join;
      reset = () => {
        page.classList.remove("joined");
        buttons.forEach((x) => x.setAttribute("aria-pressed", false));
        detail.textContent = join;
        total.textContent = "+";
      };
      const connect = () => buttons.filter(b => b.getAttribute("aria-pressed") !== "true").forEach(b => b.click());
      finish("duet", t("올해의 단짝", "Better together"),
        sessions ? t("두 프로젝트 연결하기", "Connect both projects") : t("두 기록 연결하기", "Connect the pair"), connect);
    } else if (kind === "overtake" || kind === "reversal") {
      const to = e.month || Number(e.end.slice(-2));
      const racers = topics.map((path, i) => {
        const b = tile(path, i);
        add(b, "strong", "");
        return b;
      });
      const unit = a ? records : days;
      const winner = e.after[1] > e.after[0] ? 1 : 0;
      let after = false;
      function turn(choice) {
        pending?.();
        after = true;
        update(choice, true);
      }
      function update(choice, moving = false) {
        const counts = after ? e.after : e.before;
        racers.forEach((b, i) => {
          b.onclick = () => turn(i);
          b.style.setProperty("--progress", (100 * counts[i]) / Math.max(...counts) + "%");
          b.setAttribute("aria-pressed", after && choice === i);
        });
        page.classList.toggle("turned", after);
        const showResult = () => {
          racers.forEach((b, i) => {
            b.classList.toggle("winner", counts[i] === Math.max(...counts));
            b.querySelector("strong").textContent = a ? records(counts[i]) : days(counts[i]);
          });
          heading.textContent = month(after ? to : to - 1) + t("의 선두", " in the lead");
          if (after) {
            const count = e.after[winner], margin = count - e.after[1 - winner];
            const comparison = unit(e.before[winner]) + " → " + unit(count);
            verdict(choice, winner, name(topics[winner]), comparison + "   ·   " +
              t(unit(margin) + " 차이로 1위", "Won by " + unit(margin)), null);
          } else {
            detail.textContent = t(month(to) + "에는 어느 쪽이 1위일까요?", "Who leads in " + month(to) + "?");
          }
        };
        if (moving) revealAt(page, 770, showResult);
        else showResult();
      }
      reset = () => {
        clearVerdict();
        after = false;
        update();
      };
      finish(
        "race",
        t("순위가 바뀐 순간", "A change in the lead"),
        t("정답 보기", "Reveal answer"),
        () => turn(),
        () => {
          if (!after) turn();
        },
      );
      update();
    } else if (kind === "return" || kind === "memory") {
      const gap = e.blank_days ?? e.gap ?? e.elapsed_days;
      const memory = kind === "memory";
      const b = add(object, "button", "filmstrip");
      const left = add(b, "span", "frame", short(e.start));
      const middle = add(b, "b", "", days(gap));
      const right = add(b, "span", "frame");
      icon(left, subject);
      add(right, "em", "", short(e.end));
      icon(right, subject);
      const timecode = add(object, "div", "timecode");
      timecode.setAttribute("aria-hidden", "true");
      add(timecode, "span", "", short(e.start));
      const line = add(timecode, "i", "");
      line.setAttribute("aria-hidden", "true");
      add(timecode, "span", "", short(e.end));
      const hint = t("필름을 눌러 날짜 보기", "Develop the film");
      label(b, hint);
      const action = flip(b, 750, (on) => {
        detail.textContent = !on ? fullName(subject) : fullName(subject) + " · " + (memory
          ? t("첫 기록부터 마지막까지 " + days(gap), days(gap) + " from first to last")
          : sessions ? t(days(gap) + " 동안 새 세션이 없었어요", days(gap) + " without a new session")
          : t(days(gap) + " 동안 기록이 없다가 다시 등장했어요", days(gap) + " without a note"));
        middle.textContent = on ? days(gap) : "?";
      });
      finish(
        "film",
        memory
          ? t("두 기록 사이의 시간", "Two notes, months apart")
          : t("한동안 뜸했던 날들", "A pause, then a return"),
        hint,
        action,
      );
    } else if (kind === "signature" || kind === "season") {
      const signature = kind === "signature";
      const options = signature
        ? ["experiment", "measurement", "feature", "bugfix", "decision", "release", "review"]
        : Array.from({ length: 12 }, (_, i) => i + 1);
      const answer = signature ? e.activity : Number(e.month.slice(-2));
      const labels = ko
        ? ["실험", "측정", "기능 추가", "버그 수정", "의사 결정", "배포", "검토"]
        : ["Experiment", "Measurement", "Feature", "Bug fix", "Decision", "Release", "Review"];
      const buttons = [];
      function reveal(choice) {
        pending?.();
        buttons.forEach((button, i) => {
          button.classList.remove("match", "miss");
          button.classList.toggle("picked", i === choice);
          button.style.setProperty("--arrive", ((i - (choice ?? 0) + options.length) % options.length) * 55 + "ms");
        });
        page.classList.remove("scanning");
        void object.offsetWidth;
        page.classList.add("scanning");
        revealAt(page, 260 + options.length * 55, () => {
          page.classList.remove("scanning");
          answerKey(choice);
        });
      }
      function answerKey(choice) {
        buttons.forEach((b, i) => {
          b.classList.toggle("match", options[i] === answer);
          b.classList.toggle("miss", choice === i && options[i] !== answer);
        });
        const count = signature ? e.days : e.month_days;
        const total = signature ? e.total : e.active_days;
        const score = count / total;
        const index = options.indexOf(answer);
        const result = buttons[index].textContent;
        const fact = t("기록한 " + days(total) + " 중 " + days(count),
          count + " of " + total + " active days") + "   ·   " + Math.round(score * 100) + "%";
        verdict(choice, index, signature ? result : result + "  ·  " + subjectName, fact, score);
      }
      options.forEach((value, i) => {
        const b = add(object, "button", "key", signature ? labels[i] : month(value));
        b.onclick = () => reveal(i);
        buttons.push(b);
      });
      detail.textContent = signature
        ? t("기록한 날이 가장 많은 활동", "Most days with this activity")
        : fullName(subject);
      const question = detail.textContent;
      reset = () => {
        clearVerdict();
        buttons.forEach((button) => button.classList.remove("match", "miss", "picked"));
        detail.textContent = question;
      };
      finish(
        "keys",
        signature
          ? t("가장 자주 기록한 활동은?", "Your signature move?")
          : t("어느 달에 몰입했을까요?", "Your peak month?"),
        t("정답 보기", "Show answer"),
        () => reveal(),
      );
    } else {
      const agenda = kind === "crossroads" || kind === "busiest_day";
      const amount = e.count ?? e.topic_count ?? e.repeated_children;
      const title = agenda
        ? t("가장 분주했던 하루", "The busiest day")
        : t("깊이 파고든 주제", "A deeper dive");
      const b = add(object, "button", "rosette");
      const front = add(b, "span", "rosette-mark");
      icon(front, subject);
      const total = add(b, "strong", "");
      const note = agenda ? short(e.day || e.start) : t("하위 주제", "Subtopics");
      const samples = agenda ? topics : (e.children || []).map(child => subject + "/" + child);
      for (const [i, path] of samples.entries()) {
        const tag = add(object, "div", "pennant");
        tag.style.setProperty("--side", i % 2 ? 1 : -1);
        tag.style.setProperty("--row", (i < 2 && samples.length > 2) ? -1 : i >= 2 ? 1 : 0);
        tag.style.setProperty("--lag", 550 + i * 160 + "ms");
        icon(tag, path);
        add(tag, "b", "", name(path));
        tag.title = fullName(path);
      }
      const result = agenda
        ? note + " · " + kindName +
          (amount > samples.length ? t(" " + amount + "개 중 " + samples.length + "개", " · " + samples.length + " of " + amount) : "")
        : subjectName + " · " + t("각각 이틀 이상 기록한 하위 주제", "Subtopics on two or more days");
      const hint = t("배지를 눌러 펼치기", "Open the badge");
      label(b, hint);
      const action = flip(b, 530, (on) => {
        total.textContent = on ? number(amount) + t("개", "") : note;
        detail.textContent = on
          ? result
          : agenda
            ? sessions ? t("이날 세션을 시작한 프로젝트 수", "Projects with new sessions that day")
              : t("이날 기록한 " + kindName + " 수", "How many on this day?")
            : fullName(subject);
      });
      finish("badge", title, hint, action);
    }
    return page;
  }
  shelf();
  for (const story of data.stories) {
    if (story.kind === "streak") pass(story);
    else drawStory(story);
  }
  const end = add(root, "section", "poster finale");
  const paper = add(end, "div", "confetti");
  paper.setAttribute("aria-hidden", "true");
  for (let i = 0; i < 30; i++) {
    const fleck = add(paper, "i", "");
    fleck.style.left = ((i * 37) % 100) + "%";
    fleck.style.setProperty("--fall", 3.8 + (i % 9) * .45 + "s");
    fleck.style.setProperty("--drift", (i % 2 ? -1 : 1) * (3 + i % 7) + "vw");
    fleck.style.setProperty("--wait", .83 + (i % 13) * .19 + "s");
  }
  const receipt = add(end, "div", "receipt");
  add(receipt, "small", "", data.product + "    /    " + data.period);
  add(receipt, "h2", "", sessions ? t("에이전트와 보낸 한 해", "Your year with AI agents") : t("기록으로 남은 한 해", "A year on the record"));
  add(receipt, "b", "total", records(data.record_count));
  add(receipt, "p", "", days(data.active_days) + " · " + topicCount);
  const logos = add(receipt, "div", "logos");
  for (const [i, item] of (data.leaders || []).entries()) {
    const row = add(logos, "div", "line-item");
    row.style.setProperty("--lag", 1.19 + .15 * i + "s");
    icon(row, item.topic);
    add(row, "b", "", name(item.topic)).title = fullName(item.topic);
    add(row, "span", "", days(item.active_days));
  }
  add(receipt, "small", "until", $("#date").textContent);
  add(end, "div", "grain");
  register(
    end,
    t("올해의 결산", "Your year"),
    embedded ? t("연간 통계 보기", "Yearly stats") : t("처음부터 다시 보기", "Replay"),
    () => finish(),
    null,
  );

  let position = -1,
    timer,
    automatic = false,
    muted = false,
    fx = true,
    ctx,
    started = false;
  const reduced = matchMedia("(prefers-reduced-motion: reduce)");
  // A reveal belongs to its scene. Settle the previous one on navigation or
  // another choice so the card is always consistent when revisited.
  let pending;
  function revealAt(page, delay, paint) {
    pending?.();
    if (reduced.matches || !page.classList.contains("active")) return paint();
    const line = page.querySelector(".detail, #caption");
    const exit = line.animate(
      [{ opacity: 1 }, { opacity: 0, transform: "translateY(12px)" }],
      { duration: 180, delay: delay - 180, fill: "forwards" },
    );
    const settle = () => {
      if (pending !== settle) return;
      pending = null;
      exit.cancel();
      paint();
    };
    pending = settle;
    exit.finished.then(() => {
      if (pending !== settle) return;
      settle();
      line.animate([{ opacity: 0, transform: "translateY(16px)" }, { opacity: 1, transform: "none" }],
        { duration: 380, easing: "ease-out" });
      tap();
    }, settle);
  }
  const parentMessage = (msg) => {
    if (embedded) parent.postMessage(msg, "*");
  };
  const close = () => parentMessage(product + ":wrapped-ended");
  function soundState() {
    const button = $("#sound");
    button.setAttribute("aria-pressed", !muted);
    label(button, (muted ? t("소리 켜기", "Unmute") : t("소리 끄기", "Mute")) + " · " + data.track);
  }
  function resume() {
    if (!started || document.hidden) return;
    if (fx && !muted && window.AudioContext) {
      try {
        ctx ??= new AudioContext();
        if (ctx.state === "suspended") ctx.resume().catch(() => {});
      } catch {}
    }
    if (!audio || muted) return;
    audio.volume = 0.36;
    audio.play().catch((err) => {
      if (err.name === "AbortError" || document.hidden) return;
      muted = true;
      soundState();
    });
  }
  // A very short filtered paper rustle. The independent local theme keeps looping while held.
  function tap() {
    if (!fx || muted || document.hidden || ctx?.state !== "running") return;
    const n = ctx.createBufferSource(),
      gain = ctx.createGain(),
      filter = ctx.createBiquadFilter();
    const buffer = ctx.createBuffer(1, Math.round(ctx.sampleRate * 0.17), ctx.sampleRate);
    const samples = buffer.getChannelData(0);
    for (let i = 0; i < samples.length; i++) samples[i] = Math.random() * 2 - 1;
    n.buffer = buffer;
    const now = ctx.currentTime;
    filter.type = "bandpass";
    filter.frequency.setValueAtTime(1300, now);
    filter.frequency.exponentialRampToValueAtTime(270, now + 0.16);
    gain.gain.setValueAtTime(0.18, now);
    gain.gain.exponentialRampToValueAtTime(0.001, now + 0.16);
    n.connect(filter).connect(gain).connect(ctx.destination);
    n.start();
  }
  $("#sound").hidden = !audio;
  soundState();
  $("#sound").onclick = () => {
    muted = !muted;
    soundState();
    if (muted) audio?.pause();
    else resume();
  };
  $("#fx").hidden = false;
  label($("#fx"), t("효과음", "Effects"));
  $("#fx").setAttribute("aria-pressed", true);
  $("#fx").onclick = () => {
    fx = !fx;
    $("#fx").setAttribute("aria-pressed", fx);
    if (fx) resume();
  };
  $("#save").hidden = $("#close").hidden = !embedded;
  $("#cards").hidden = !(embedded && a && !sessions);
  label($("#cards"), t("근거 카드와 공개본 보기", "Evidence and public preview"));
  $("#cards").onclick = () => parentMessage("rewind:cards");
  label($("#save"), t("개인용 HTML 저장 · 이름 포함", "Save private HTML with names"));
  $("#save").onclick = () => {
    if (automatic) setAuto(false);
    const names = new Set([...data.leaders.map(row => row.topic), ...data.stories.flatMap(row => row.topics)]);
    if (sessions) return parentMessage({type: "rewind:save", projects: [...names]});
    const details = $("#save-details");
    const items = $("#included-names");
    items.replaceChildren();
    for (const path of names) {
      const title = name(path);
      const label = path.startsWith("Projects/") && path.slice(9) === title ? title :
        (title === path ? path : title + " (" + path + ")");
      const li = add(items, "li", "", label);
      const branches = (data.book_pages?.[path] || []).map(row => row.branch).filter(Boolean);
      if (branches.length) add(li, "small", "", branches.join(" · "));
    }
    $("#save-heading").textContent = t("개인용 HTML 저장", "Save private HTML");
    $("#save-note").textContent = t("활동 날짜와 아래 이름이 포함돼요. 이후의 제외 설정은 저장한 파일에 반영되지 않아요.",
      "This file contains activity dates and the names below. Later exclusions won't change it.");
    $("#save-cancel").textContent = t("취소", "Cancel");
    $("#save-cancel").onclick = () => details.close();
    $("#save-confirm").textContent = t("이대로 저장", "Save HTML");
    $("#save-confirm").onclick = () => {
      details.close();
      parentMessage("rewind:save");
    };
    details.showModal();
  };
  label($("#close"), t("연간 통계로 이동", "Exit to yearly stats"));
  $("#close").onclick = close;

  // Only finite motion gates progress. Ambient loops never keep a scene open.
  let transition = 0;
  function afterMotion(scene, step) {
    const ticket = ++transition;
    const finish = () => {
      if (ticket === transition && scene === pages[position]) step();
    };
    if (reduced.matches) return finish();
    const inspect = () => {
      if (ticket !== transition) return;
      // A result may create a second round of animations (text, award, page rows).
      const animations = scene.page.getAnimations({subtree: true}).filter(motion =>
        motion.playState === "running" && Number.isFinite(motion.effect?.getComputedTiming().endTime));
      if (!animations.length) return finish();
      Promise.allSettled(animations.map(motion => motion.finished)).then(inspect);
    };
    inspect();
  }
  function schedule() {
    clearTimeout(timer);
    if (!automatic || document.hidden || opening || position < 0 || position === pages.length - 1) return;
    const scene = pages[position];
    if (root.dataset.phase === "ready") {
      timer = setTimeout(() => render(position + 1), 5500);
    } else if (root.dataset.phase === "choose" && scene.auto) {
      timer = setTimeout(() => {
        scene.auto();
        interact();
      }, 2100);
    }
  }
  function setAuto(on) {
    automatic = on;
    $("#auto").textContent = on ? "Ⅱ" : "▷";
    label($("#auto"), on ? t("자동 재생 멈춤", "Pause auto play") : t("자동 재생", "Auto play"));
    $("#auto").setAttribute("aria-pressed", automatic);
    schedule();
  }
  $("#auto").onclick = () => setAuto(!automatic);
  function phase(value) {
    const scene = pages[position], page = scene.page;
    const done = value === "ready", choose = value === "choose";
    const last = position === pages.length - 1;
    const next = $("#next"), help = $("#help");
    root.dataset.phase = value;
    next.disabled = next.hidden = !done;
    help.hidden = !choose;
    if (choose) {
      $("#help span").textContent = page.matches(".duet") && page.querySelector("[aria-pressed=true]")
        ? t("남은 아이콘 연결하기", "Connect the other one") : scene.help;
      $("#live").textContent = scene.title + " · " + $("#help span").textContent;
    }
    if (done) {
      scene.done = true;
      next.querySelector("span").textContent = last ? scene.help : t("다음 이야기", "Next");
      $("#live").textContent = scene.title + " · " + next.querySelector("span").textContent;
    }
    // Display the answer in place. Only optional reading controls remain interactive.
    for (const button of page.querySelectorAll("button:not(.reading-control)")) {
      const browse = done && page.id === "shelf" && !page.classList.contains("reading");
      button.disabled = !(choose || browse) || (page.matches(".duet") && button.getAttribute("aria-pressed") === "true");
    }
    for (const button of page.querySelectorAll(".reading-control")) {
      button.disabled = !done;
    }
    schedule();
  }
  function interact() {
    if (root.dataset.phase !== "choose") return;
    const scene = pages[position];
    if (scene.page.matches(".duet:not(.joined)")) return phase("choose");
    phase("playing");
    afterMotion(scene, () => phase("ready"));
  }
  function render(i) {
    if (i < 0 || i >= pages.length || i === position) return;
    pending?.();
    clearTimeout(timer);
    if (root.dataset.phase === "playing") pages[position].done = true;
    const prev = pages[position]?.page;
    const scene = pages[i];
    const { page, title } = scene;
    root.dataset.direction = i > position ? "next" : "back";
    position = i;
    const last = i === pages.length - 1;
    root.dataset.i = page.id === "shelf" ? 1 : page.id === "run" ? 2 : 0;
    // Scene styles must stay local while the previous poster is still leaving.
    root.dataset.skin = page.classList.contains("poster") ? page.classList[1] : "";
    $("#pos").textContent = pad(i + 1) + " / " + pad(pages.length);
    $("#live").textContent = title;
    $("#prev").disabled = !i;
    $("#auto").hidden = last;
    label($("#prev"), t("이전 이야기", "Previous"));
    label(
      $("#next"),
      last ? (embedded ? t("연간 통계", "Yearly stats") : t("다시 보기", "Replay")) : t("다음 이야기", "Next"),
    );
    $("#next svg path").setAttribute(
      "d",
      last && !embedded ? "M4 10a8 8 0 1 1 2 8M4 4v6h6" : "M4 12H20l-7-7m7 7-7 7",
    );
    for (const section of all("section")) {
      section.inert = section !== page;
      section.style.zIndex = section === page ? 3 : section === prev ? 2 : 1;
      if (section !== prev) section.classList.toggle("active", section === page);
      section.classList.remove("arriving", "departing");
    }
    if (prev && !opening && !reduced.matches) {
      void page.offsetWidth;
      page.classList.add("arriving");
      prev.classList.add("departing");
    } else prev?.classList.remove("active");
    if (last) setAuto(false);
    phase("entering");
    afterMotion(scene, () => {
      prev?.classList.remove("active", "departing");
      phase(scene.done || last ? "ready" : "choose");
    });
    tap();
  }
  function finish() {
    if (embedded) return close();
    for (const scene of pages) {
      scene.done = false;
      scene.reset?.();
    }
    controls.forEach((node) => (node.inert = true));
    cover.hidden = false;
    begin();
  }
  $("#help").onclick = () => {
    if (position < 0 || root.dataset.phase !== "choose") return;
    pages[position].action();
    interact();
  };
  $("#next").onclick = () => {
    if (opening) return land();
    if (position === pages.length - 1) finish();
    else render(position + 1);
  };
  $("#prev").onclick = () => render(position - 1);
  document.addEventListener("click", (event) => {
    if (!opening && position >= 0 && event.target.closest("section.active:not([inert]) button,#help")) {
      tap();
      if (event.target.closest(".reading-control")) schedule();
      else interact();
    }
  });
  const cover = $("#cover"), launch = $("#launch"), skip = $("#skip");
  const controls = all("header, footer");
  let opening = false;
  let openingId = 0;
  function land() {
    if (!opening) return;
    ++openingId;
    opening = false;
    cover.hidden = true;
    cover.classList.remove("opening");
    controls.forEach((node) => (node.inert = false));
    render(0);
    $("#year").inert = false;
    schedule();
  }
  function begin() {
    if (opening) return;
    const ticket = ++openingId;
    opening = true;
    started = true;
    resume();
    if (reduced.matches) return land();
    tap();
    cover.classList.add("opening");
    launch.inert = true;
    // The host focuses embedded players. A sandboxed frame cannot focus a
    // control on load before it has received user input.
    if (!embedded) skip.focus({ preventScroll: true });
    // CSS is the clock, including when animations are disabled mid-flight.
    const iris = cover.getAnimations?.().find((animation) => animation.animationName === "iris");
    if (!iris) return land();
    const done = () => { if (ticket === openingId) land(); };
    iris.finished.then(done, done);
  }
  cover.addEventListener("animationstart", (event) => {
    if (opening && event.animationName === "iris") {
      render(0);
      $("#year").inert = true;
    }
  });
  reduced.addEventListener("change", () => {
    if (!reduced.matches) return;
    pending?.();
    land();
  });
  const advance = () => $(root.dataset.phase === "choose" ? "#help" : "#next").click();
  document.addEventListener("keydown", (e) => {
    if ($("#save-details").open) return;
    if (e.altKey || e.ctrlKey || e.metaKey || e.repeat) return;
    if (e.key === "Escape" && embedded) close();
    if (!started) return;
    if (opening && (e.key === "ArrowRight" || e.key === " ")) {
      e.preventDefault();
      return land();
    }
    if (opening) return;
    if (e.key === " " && !e.target.closest?.("button")) {
      e.preventDefault();
      advance();
    }
    if (e.key === "ArrowLeft") $("#prev").click();
    if (e.key === "ArrowRight") advance();
  });
  window.addEventListener("message", (e) => {
    if (embedded && e.source === parent && e.data === "a2t:toggle" && started && !opening) advance();
  });
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) audio?.pause();
    else resume();
    schedule();
  });
  window.addEventListener("pagehide", () => {
    clearTimeout(timer);
    audio?.pause();
    ctx?.close().catch(() => {});
    ctx = null;
  });
  setAuto(false);
  controls.forEach((node) => (node.inert = true));
  $("#launch .postmark").textContent = data.product + "   /   " + data.period;
  $(".stamp-year").textContent = data.period;
  $(".south .face").textContent = sessions ? t("세션을 시작한 날은?", "Days with new sessions?")
    : t("기록을 남긴 날은?", "How many days did you record?");
  $("#launch strong").textContent = t("밀랍을 눌러 열기", "Break the seal");
  skip.textContent = t("건너뛰기", "Skip intro");
  skip.onclick = land;
  launch.onclick = begin;
  cover.hidden = false;
  if (embedded) begin();
}
