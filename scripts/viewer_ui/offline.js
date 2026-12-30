"use strict";

// Standalone player. All personal strings go through textContent, never HTML.
function playRewind(data) {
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
  const records = (n) => number(n) + t("건", n === 1 ? " record" : " records");
  const month = (n) => (ko ? n + "월" : new Date(2000, n - 1, 1).toLocaleString("en", { month: "short" }));
  const short = (d) => d.slice(5).replace("-", ".");
  const dayAt = (date, i) => new Date(Date.parse(date) + i * 86400000).toISOString().slice(0, 10);
  const pad = (n) => String(n).padStart(2, "0");
  const range = (n, fn) => Array.from({ length: n }, (_, i) => fn(i)).join("");
  const embedded = window.parent !== window && location.hash === "#intro";
  const product = a ? "a2t" : "l2t";
  const marks = new Map();
  for (const path of [...data.stories.flatMap((s) => s.topics), ...(data.leaders || []).map((x) => x.topic)]) {
    const leaf = path.split("/").pop();
    if (!marks.has(leaf)) marks.set(leaf, new Set());
    marks.get(leaf).add(path);
  }
  function name(path) {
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
    if (topic) g.mark(host, g.identity(topic));
    else {
      const svg = $("header svg").cloneNode(true);
      svg.removeAttribute("id");
      svg.querySelector("path").removeAttribute("id");
      svg.setAttribute("class", "mark");
      host.append(svg);
    }
  }
  root.dataset.product = product;
  $("#app").textContent = data.product;
  $("header sup").textContent = data.period.slice(-2);
  $("#logo").setAttribute(
    "d",
    a
      ? "M7 24L17 7h5L12 24Zm9 0 7-12 6 12h-5l-1.5-3.3L21 24Z"
      : "M6 26 17 7h5L11 26Zm8 0 6-10h5l-3.5 6H30l-2.4 4Z",
  );
  $("#logo").setAttribute("fill", a ? "#315cf4" : "#00786b");
  $("#date").textContent = data.period + t(" · 12월 20일까지", " · Through Dec 20");
  const topicCount = number(data.topic_count) + (a ? t("개 프로젝트", " projects") : t("개 주제", " topics"));
  const pages = [];
  function register(page, title, help, action, auto = action) {
    page.setAttribute("aria-label", title);
    pages.push({ page, title, help, action, auto });
  }
  const first = Date.parse(data.period + "-01-01");
  const length = 1 + (Date.parse(data.period + "-12-20") - first) / 86400000;
  const filled = new Set((data.calendar_days || []).map((d) => (Date.parse(d) - first) / 86400000));
  const yearPrompt = t("올해, 기록을 남긴 날", "Days you left a mark");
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
  $(".calendar b").textContent = t("기록이 가장 잦았던 달은?", "Your busiest month");
  label($(".hit"), days(data.active_days) + " · " + showMonths);
  label($(".calendar"), t("월별 기록 닫기", "Close monthly view"));
  const showCalendar = () => {
    const open = $("#year").classList.toggle("show");
    $("#help span").textContent = open ? t("다시 원으로 보기", "Back to the year") : showMonths;
    $(open ? ".calendar" : ".hit").focus({ preventScroll: true });
  };
  $(".hit").onclick = $(".calendar").onclick = showCalendar;
  register(
    $("#year"),
    yearPrompt,
    () => ($("#year").classList.contains("show") ? t("다시 원으로 보기", "Back to the year") : showMonths),
    showCalendar,
    null,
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
      ' 0)"><rect fill="' +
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
    const title = a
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
    let picked = -1;
    books.forEach(({ topic, active_days, record_count }, i) => {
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
      label(el, topic + " · " + days(active_days));
      el.setAttribute("aria-pressed", false);
      el.onclick = () => {
        picked = i;
        all(".spine").forEach((v, j) => {
          v.classList.toggle("open", i === j);
          v.setAttribute("aria-pressed", i === j);
          v.style.zIndex = i === j ? 6 : 4 - j;
        });
        $("#caption").textContent = topic + " · " + days(active_days) + " · " + records(record_count);
      };
    });
    register($("#shelf"), title, t("책을 꺼내 기록 수 보기", "Pull a book to see counts"), () =>
      all(".spine")[(picked + 1) % books.length].click(),
    );
  }

  function pass(story) {
    const e = story.evidence,
      path = story.topics[0],
      b = $(".pass");
    const title = a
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
    grid.style.setProperty("--n", Math.min(e.days, 10));
    grid.classList.toggle("dense", e.days > 10);
    if (e.days > 30) grid.classList.add("dots");
    for (let i = 0; i < e.days; i++) {
      const day = dayAt(e.start, i);
      const stamp = add(grid, "span", "", e.days <= 30 ? day.slice(-2) : "");
      stamp.title = day;
      stamp.style.rotate = [2, -6, 3, -1, 6, -4, 0, -6, 4][i % 9] + "deg";
    }
    $(".back .serial").textContent = path
      ? days(e.active_days) + " · " + records(e.record_count)
      : e.start + " → " + e.end;
    $(".tagline").textContent = (path ? path + " · " : "") + e.start + " → " + e.end;
    b.onclick = () => b.setAttribute("aria-pressed", b.getAttribute("aria-pressed") !== "true");
    register($("#run"), title, flip, () => b.click());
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
    function finish(skin, title, hint, action, auto = action) {
      page.classList.add(skin);
      heading.textContent = title;
      kicker.textContent = data.period + "   /   " + skin.toUpperCase();
      register(page, title, hint, action, auto);
    }
    function tile(path, index) {
      const button = add(object, "button", "tile");
      button.style.setProperty("--index", index);
      label(button, path);
      icon(add(button, "span", "symbol"), path);
      add(button, "b", "", name(path));
      return button;
    }
    function flip(b, update) {
      b.setAttribute("aria-pressed", false);
      b.onclick = () => {
        const on = b.getAttribute("aria-pressed") !== "true";
        b.setAttribute("aria-pressed", on);
        page.classList.toggle("turned", on);
        update(on);
      };
      update(false);
      return () => b.click();
    }
    if (kind === "first_page" || kind === "discovery" || kind === "debut") {
      const opening = kind === "first_page",
        when = e.day || e.first_day || e.start;
      const b = tile(subject, 0);
      const scene = add(b, "span", "print");
      icon(scene, subject);
      const date = add(scene, "strong", "", short(when));
      add(b, "span", "tape");
      const hint = t("사진을 눌러 기록 보기", "Tap the print to reveal");
      label(b, hint);
      const action = flip(b, (on) => {
        date.textContent = on && !opening ? days(e.active_days || e.days) : short(when);
        b.querySelector("b").textContent = on ? subjectName : when;
        detail.textContent = on
          ? opening
            ? subject
            : days(e.active_days || e.days) + (e.count ? " · " + records(e.count) : "")
          : t("이 날짜에 어떤 기록이 있었을까요?", "What did you record that day?");
      });
      finish(
        "polaroid",
        opening
          ? t("올해의 첫 페이지", "The first page")
          : a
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
      const disc = add(object, "button", "vinyl");
      label(disc, hint);
      const sleeve = add(disc, "span", "sleeve");
      for (const item of interest ? [{ topic: subject }] : data.leaders || []) icon(sleeve, item.topic);
      const stat = add(disc, "strong", "");
      const action = flip(disc, (on) => {
        stat.textContent = interest
          ? on
            ? days(e.active_days)
            : "?"
          : on
            ? number(e.root_count)
            : number(e.topic_count);
        detail.textContent = interest
          ? (on ? days(e.active_days) + " / " + days(e.total_days) + " · " : "") + subject
          : on
            ? t(
                "상위 분류 " + e.root_count + "개 · 여러 주제를 기록한 날 " + days(e.shared_days),
                e.root_count + " categories · " + days(e.shared_days) + " with multiple topics",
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
          if (page.classList.contains("joined")) {
            page.classList.remove("joined");
            buttons.forEach((x) => x.setAttribute("aria-pressed", false));
            detail.textContent = join;
            total.textContent = "+";
            return;
          }
          b.setAttribute("aria-pressed", true);
          detail.textContent = path + (e.active_days ? " · " + days(e.active_days[i]) : "");
          if (buttons.every((x) => x.getAttribute("aria-pressed") === "true")) {
            page.classList.add("joined");
            total.textContent = days(shared);
            detail.textContent = t("함께 기록한 날", "Days recorded together") + " · " + days(shared);
          }
        };
        return b;
      });
      const total = add(object, "strong", "joint", "+");
      detail.textContent = join;
      const connect = () => {
        if (!page.classList.contains("joined")) buttons.forEach((x) => x.click());
        else buttons[0].click();
      };
      finish("duet", t("올해의 단짝", "Better together"), t("두 기록 연결하기", "Connect the pair"), connect);
    } else if (kind === "overtake" || kind === "reversal") {
      const to = e.month || Number(e.end.slice(-2));
      const racers = topics.map((path, i) => {
        const b = tile(path, i);
        add(b, "strong", "");
        return b;
      });
      const hint = t("다음 달 1위 맞히기", "Pick next month’s leader");
      let after = false;
      function turn(choice) {
        after = !after;
        update(choice);
      }
      function update(choice) {
        const counts = after ? e.after : e.before;
        racers.forEach((b, i) => {
          b.onclick = () => turn(i);
          b.style.setProperty("--progress", (100 * counts[i]) / Math.max(...counts) + "%");
          b.classList.toggle("winner", counts[i] === Math.max(...counts));
          b.querySelector("strong").textContent = a ? records(counts[i]) : days(counts[i]);
          b.setAttribute("aria-pressed", after && choice === i);
        });
        heading.textContent = month(after ? to : to - 1) + t("의 선두", " in the lead");
        detail.textContent = after
          ? (choice === 1 ? t("맞혔어요! ", "Correct! ") : "") +
            name(topics[1]) +
            t(" · 새로운 1위", " · New leader")
          : month(to) + t("에는 어느 쪽이 1위일까요?", " — who takes over?");
      }
      finish(
        "race",
        t("순위가 바뀐 순간", "A change in the lead"),
        () => (after ? t("이전 달 보기", "Previous month") : hint),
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
      const hint = t("필름을 눌러 날짜 보기", "Develop the film");
      label(b, hint);
      const action = flip(b, (on) => {
        detail.textContent = on ? short(e.start) + " → " + short(e.end) + " · " + subject : subject;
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
      const hint = t("하나를 골라 확인하기", "Pick one to reveal");
      function reveal(choice) {
        buttons.forEach((b, i) => {
          b.classList.toggle("match", options[i] === answer);
          b.classList.toggle("miss", choice === i && options[i] !== answer);
        });
        const prefix = choice != null && options[choice] === answer ? t("맞혔어요! ", "Correct! ") : "";
        detail.textContent =
          prefix +
          buttons[options.indexOf(answer)].textContent +
          " · " +
          days(signature ? e.days : e.month_days) +
          " / " +
          days(signature ? e.total : e.active_days);
      }
      options.forEach((value, i) => {
        const b = add(object, "button", "key", signature ? labels[i] : month(value));
        b.onclick = () => reveal(i);
        buttons.push(b);
      });
      detail.textContent = signature
        ? t("기록한 날이 가장 많은 활동", "Most days with this activity")
        : subject;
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
      const sample = topics.map(name).join(" · ");
      const result = agenda
        ? note + " · " + (amount > topics.length ? t("일부 · ", "Including · ") : "") + sample
        : subjectName + " · " + t("이틀 이상 기록한 하위 주제", "Subtopics on two or more days");
      const hint = t("배지를 눌러 펼치기", "Open the badge");
      label(b, hint);
      const action = flip(b, (on) => {
        total.textContent = on ? number(amount) + t("개", "") : note;
        detail.textContent = on
          ? result
          : agenda
            ? t("이날 기록한 " + (a ? "프로젝트" : "주제") + " 수", "How many on this day?")
            : subject;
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
  const receipt = add(end, "div", "receipt");
  add(receipt, "small", "", data.product + "    /    " + data.period);
  add(receipt, "h2", "", t("기록으로 남은 한 해", "A year on the record"));
  add(receipt, "b", "total", records(data.record_count));
  add(receipt, "p", "", days(data.active_days) + " · " + topicCount);
  const logos = add(receipt, "div", "logos");
  for (const item of data.leaders || []) icon(logos, item.topic);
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
    if (!fx || muted || ctx?.state !== "running") return;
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
  $("#cards").hidden = !(embedded && a);
  label($("#cards"), t("근거 카드와 공개본 보기", "Evidence and public preview"));
  $("#cards").onclick = () => parentMessage("rewind:cards");
  label($("#save"), t("개인용 HTML 저장 · 이름 포함", "Save private HTML with names"));
  $("#save").onclick = () => parentMessage("rewind:save");
  label($("#close"), t("연간 통계로 이동", "Exit to yearly stats"));
  $("#close").onclick = close;

  function schedule(reveal = false) {
    clearTimeout(timer);
    if (!automatic || document.hidden || position === pages.length - 1) return;
    const current = pages[position];
    if (reveal && current.auto) {
      timer = setTimeout(() => {
        current.auto();
        tap();
        hint();
        schedule();
      }, 2350);
    } else timer = setTimeout(() => render(position + 1), 6500);
  }
  function setAuto(on) {
    automatic = on;
    $("#auto").textContent = on ? "Ⅱ" : "▷";
    label($("#auto"), on ? t("자동 재생 멈춤", "Pause auto play") : t("자동 재생", "Auto play"));
    $("#auto").setAttribute("aria-pressed", automatic);
    schedule(true);
  }
  $("#auto").onclick = () => setAuto(!automatic);
  function hint() {
    const action = pages[position].help;
    $("#help span").textContent = typeof action === "function" ? action() : action;
  }
  function render(i) {
    if (i < 0 || i >= pages.length || i === position) return;
    clearTimeout(timer);
    const prev = pages[position]?.page;
    const { page, title } = pages[i];
    position = i;
    const last = i === pages.length - 1;
    root.dataset.i = page.id === "shelf" ? 1 : page.id === "run" ? 2 : 0;
    root.className = page.classList.contains("poster") ? page.classList[1] : "";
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
      section.style.animation = "none";
    }
    if (prev && !reduced.matches) {
      void page.offsetWidth;
      page.style.animation = "reveal .55s cubic-bezier(.4,0,.1,1) both";
      setTimeout(() => {
        if (prev.inert) prev.classList.remove("active");
      }, 580);
    } else prev?.classList.remove("active");
    hint();
    if (last) setAuto(false);
    else schedule(true);
    tap();
  }
  function finish() {
    if (embedded) close();
    else render(0);
  }
  $("#help").onclick = () => {
    pages[position].action();
    hint();
  };
  $("#next").onclick = () => (position === pages.length - 1 ? finish() : render(position + 1));
  $("#prev").onclick = () => render(position - 1);
  document.addEventListener("click", (event) => {
    if (event.target.closest("section,#help")) {
      tap();
      hint();
      schedule();
    }
  });
  function begin() {
    $("#cover").hidden = true;
    started = true;
    resume();
    render(0);
    if (!embedded) $("#next").focus({ preventScroll: true });
  }
  document.addEventListener("keydown", (e) => {
    if (e.altKey || e.ctrlKey || e.metaKey || e.repeat) return;
    if (e.key === "Escape" && embedded) close();
    if (!started) return;
    if (e.key === " " && !e.target.closest?.("button")) {
      e.preventDefault();
      $("#next").click();
    }
    if (e.key === "ArrowLeft") $("#prev").click();
    if (e.key === "ArrowRight") $("#next").click();
  });
  window.addEventListener("message", (e) => {
    if (embedded && e.source === parent && e.data === "a2t:toggle") $("#next").click();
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
  if (embedded) begin();
  else {
    $("#launch span").textContent = data.product + "   /   " + data.period;
    $("#launch strong").textContent = t("이야기 시작하기", "Play my year") + "   →";
    $("#launch").onclick = begin;
    $("#cover").hidden = false;
    $("#launch").focus({ preventScroll: true });
  }
}
