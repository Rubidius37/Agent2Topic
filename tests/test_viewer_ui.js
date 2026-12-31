// Run with node --test tests/test_viewer_ui.js. No browser, workspace or network.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

class Element {
  constructor(tag) {
    this.tag = tag;
    if (tag === "input") this.value = "";
    this.parentElement = {};
    this.children = [];
    this.className = "";
    this.classList = {
      toggle: (name, on) => {
        const names = this.className.split(" ").filter(c => c && c !== name);
        if (on) names.push(name);
        this.className = names.join(" ");
      },
      add: name => this.classList.toggle(name, true),
      remove: name => this.classList.toggle(name, false),
    };
    this.style = { setProperty(key, value) { this[key] = value; } };
  }
  set innerHTML(value) {
    this.html = value;
    this.children = [];
  }
  addEventListener(name, callback) { this[name] = callback; }
  setAttribute(name, value) { this[name] = value; }
  appendChild(child) { this.children.push(child); }
  append(...children) { this.children.push(...children); }
  prepend(...children) { this.children.unshift(...children); }
  replaceChildren(...children) { this.children = children; this.textContent = ""; }
  showModal() { this.open = true; }
  close() { this.open = false; }
  focus() { this.focused = true; }
  getBoundingClientRect() { return { width: 900, height: 440, left: 0 }; }
  querySelector(selector) { return this.children.find(c => "." + c.className === selector); }
  getAttribute(name) { return this[name]; }
  scrollIntoView() { this.scrolled = true; }
  querySelectorAll() { return []; }
}

const nextFrame = () => new Promise(resolve => setImmediate(resolve));

async function viewer(content, entries = [], file = "Daily_Logs/2026-01/2026-01-01.md", release = {}, privacy = {}) {
  const elements = {
    area: Object.assign(new Element("select"), { options: [{}, {}] }),
    recap: Object.assign(new Element("section"), { hidden: true }),
    panorama: Object.assign(new Element("div"), { hidden: true }),
  };
  const document = {
    body: Object.assign(new Element("body"), { replaceChildren() { privacy.cleared = true; } }),
    documentElement: {},
    createElement: tag => new Element(tag),
    createElementNS: (_, tag) => new Element(tag),
    getElementById: id => (elements[id] ??= new Element(id)),
  };
  const fetch = async (url, options) => url === "/api/recap/activity" && privacy.movie
    ? privacy.movie(JSON.parse(options.body)) : ({
    ok: true,
    json: async () => url.startsWith("/api/rewind/edition?") ? privacy.edition
      : url === "/api/groups" ? privacy.saveGroups(JSON.parse(options.body))
      : url === "/api/rewind/open" ? {status:"opened",year:JSON.parse(options.body).year}
      : url === "/api/recap/export" ? privacy.publicView || {cases: [], visibility: 0}
      : url === "/api/version" ? release : url === "/api/visibility"
      ? { visibility: privacy.revision } : url === "/api/tree"
      ? { status: "ok", language: "en", review_entries: entries, default_file: file, visibility: 0,
          home: privacy.home, grouping: privacy.grouping }
      : url.startsWith("/api/source?id=") ? privacy.source(url)
      : url.startsWith("/api/recap?") ? (typeof privacy.recap === "function" ? privacy.recap(url) : privacy.recap)
      : { status: "ok", path: file, content },
  });
  const js = ["dashboard-kit.js", "wrapped.js", "dashboard.js", "groups.js", "welcome.js", "storage.js", "recap.js", "viewer.js"].map(
    file => fs.readFileSync(path.join(__dirname, "../scripts/viewer_ui", file), "utf8")
  ).join("\n");
  const window = new Element("window");
  window.navigator = {languages: privacy.languages};
  window.innerWidth = privacy.width || 1280;
  window.innerHeight = 820;
  privacy.post = (source, data) => window.message({source,data});
  window.location = { pathname: privacy.route || "/", search: privacy.search || "",
    reload() { privacy.reloaded = true; } };
  window.history = { replaceState(a, b, url) {
    privacy.url = url;
    window.location.pathname = url.split("?")[0];
    window.location.search = url.includes("?") ? "?" + url.split("?")[1] : "";
  } };
  window.setInterval = (check) => { privacy.check = check; };
  if (privacy.playback) window.matchMedia = query => ({
    matches: query.includes("prefers-reduced-motion") && !!privacy.reduce, addEventListener() {},
  });
  vm.runInNewContext(js, { document, fetch, window, URLSearchParams, AbortController, URL,
    setTimeout(callback) { privacy.tick=callback; return 1; },
    clearTimeout() { privacy.tick=null; }
  });
  await nextFrame();
  return elements;
}

test("dashboard follows the first browser language and preserves a manual language in navigation", async () => {
  for (const [languages, search, label] of [
    [["ko-KR", "en"], "", "대시보드"], [["fr", "ko"], "", "Dashboard"],
    [["ko"], "?lang=en", "Dashboard"], [["ja"], "?lang=ko", "대시보드"],
    [["kok-IN"], "?lang=invalid", "Dashboard"],
  ]) {
    const privacy = {languages, search};
    const ui = await viewer("", [], null, {}, privacy);
    assert.equal(ui["my-home"].textContent, label);
    ui["recap-lang"].onclick();
    assert.equal(ui["my-home"].textContent, label === "Dashboard" ? "대시보드" : "Dashboard");
    assert.equal(ui["my-recaps"].href, "/recap?lang=" + (label === "Dashboard" ? "ko" : "en"));
  }
});

function boardData(period = "2024-02") {
  const months = period.length === 4
    ? Array.from({length: 12}, (_, i) => period + "-" + String(i + 1).padStart(2, "0"))
    : period.includes("-Q")
    ? [2, 1, 0].map(n => period.slice(0, 5) + String(3 * Number(period.at(-1)) - n).padStart(2, "0"))
    : [period];
  const entries = Array.from({ length: 23 }, (_, i) => ({
    source_id: String(i), topic: i === 1 ? "Projects/B" : "Projects/A", date: months.at(-1) + "-15",
    review_state: "candidate", title: "<a>Untrusted</a>", fields: { outcome: "<img src=x>" },
    selection_reasons: i < 2 ? ["verification"] : undefined, revision: 0,
  }));
  return { period, periods: ["2024-01", "2024-02"], candidate_count: 23, record_count: 23,
    month_counts: Object.fromEntries(months.map(m => [m, m === months.at(-1) ? 23 : 0])),
    weekly_records: [0, 0, 23, 0, 0], confirmed_cases: 0, entries, project_count: 2, active_days: 1,
    highlight_count: 2, visibility: 0, as_of: months.at(-1) + "-20T12:30:00", timezone: "local" };
}

const recapPage = privacy => viewer("Example", [], undefined, {}, { route: "/recap", ...privacy });

test("annual entry opens a film first, authenticates its end and skips safely", async () => {
  const data = boardData("2024");
  data.annual = {year:"2024", credited_count:0, evidence_count:0, representative_ids:[],
    months:Object.entries(data.month_counts).map(([month,records]) => ({ month, records, status:"unknown", credited:0 }))};
  data.wrapped_stories = [{kind:"streak",topics:["Projects/A"],days:3}];
  data.edition = {year:"2024",status:"opened",opened_years:["2024"]};
  data.rewind_counts = {active_days:1};
  const requests = [];
  const opt = { edition:data.edition,home: [{date:"2024-01-02", category:["Projects","A"], title:"First"}],
    width:390, recap:data, movie: async payload => {
      requests.push(payload);
      return {ok:true,blob:async()=>new Blob(["preview"])};
    } };
  const ui = await viewer("Example", [], undefined, {}, opt);
  assert.equal(ui["annual-open"].hidden, true);
  await ui.archive.children[0].onclick();
  await nextFrame();
  assert.equal(ui.wrapped.open, true);
  assert.equal(requests[0].layout,"portrait");
  assert.equal(requests[0].presentation,"rewind");
  assert.ok(requests[0].personal && requests[0].music);
  const frame = ui["w-body"].children[0].children.at(-1);
  assert.match(frame.src, /#intro$/);
  frame.contentWindow = {};
  opt.post({}, "a2t:wrapped-ended");
  assert.ok(ui.wrapped.open);
  opt.post(frame.contentWindow, "a2t:wrapped-ended");
  assert.equal(ui.wrapped.open, false);
  assert.equal(ui["year-flow"].hidden, false);
  await ui["recap-refresh"].onclick();
  assert.equal(requests.length,1);
  await ui.period.onchange();
  assert.equal(requests.length,1);
  await ui.archive.children[0].onclick();
  await nextFrame();
  ui["w-nav"].children[0].onclick();
  assert.equal(ui.wrapped.open, false);
  assert.equal(ui["w-body"].children.length,0);
});

function testHierarchy() {
  const base = ["Projects", "Alpha"];
  return {
    grouping: {revision:1, groups:[{id:"ga",name:"Research",color:3,shape:6},{id:"gb",name:"Tools",color:1,shape:2}],
      aliases:[{path:base,name:"Notebook"}], rules:[
        {path:base,group:"ga"}, {path:[...base,"Build"],group:"gb"},
        {path:[...base,"Build","Docs"],group:""}, {path:["Projects","Beta"],group:"ga"}]},
    home:[base,[...base,"Build","Tests"],[...base,"Build","Docs"],["Projects","Beta"],["Projects","Gamma"]]
      .map((category,i)=>({source_id:String(i),date:"2024-02-09",category,title:"Item " + i}))
  };
}

test("group, project and topic maps assign each visible record once and keep direct overrides", async () => {
  const ui = await viewer("", [], null, {}, testHierarchy());
  const names = () => Array.from(ui.list.children, r => r.querySelector(".p-name").textContent);
  assert.deepEqual(names(),["Research","Ungrouped","Tools"]);
  assert.equal(ui["home-heading"].textContent,"Group map");
  assert.equal(ui["dash-cards"].children[2].children[0].children.at(-1).textContent,"Groups");
  ui.list.children[0].onclick();
  assert.deepEqual(names(),["Notebook","Beta"]);
  ui.list.children[0].onclick();
  assert.equal(ui["home-heading"].textContent,"Notebook");
  assert.equal(ui.feed.querySelector(".records").children.length,1);
  ui.crumbs.children[0].onclick();
  ui["find-record"].value="tools";
  ui["find-record"].oninput();
  assert.deepEqual(names(),["Tools"]);
  ui["find-record"].value="";
  ui["by-project"].onclick();
  assert.deepEqual(names(),["Notebook","Beta","Gamma"]);
  ui["by-topic"].onclick();
  assert.equal(names().length,5);
  ui["by-group"].onclick();
  ui.area.value = "days";
  ui.area.onchange();
  assert.equal(ui.list.children[0].children.at(-1).textContent, "33.3%");
});

test("recap grouping cannot add dashboard-only records or drop a selected group's candidates", async () => {
  const opt = testHierarchy(), recap = boardData();
  recap.entries = recap.entries.slice(0,2).map(row=>({...row,topic:"Projects/Alpha"}));
  recap.candidate_count = 2;
  const ui = await recapPage({...opt,recap,search:"?period=2024-02"});
  assert.equal(ui.list.children.length,2);
  ui.list.children[0].onclick();
  assert.equal(ui.list.children.length,1);
  assert.equal(ui.list.children[0].querySelector(".p-name").textContent,"Notebook");
  ui.list.children[0].onclick();
  assert.equal(ui.drawer.open,true);
  ui.close.onclick();
  ui["recap-trail"].children[0].onclick();
  ui["by-project"].onclick();
  assert.equal(ui.list.children.length,1);
  ui["by-topic"].onclick();
  assert.equal(ui.list.children.length,2);
});

const childrenText = node => [node.textContent, ...node.children.map(childrenText)].join(" ");

test("saving groups refetches monthly selections and cards keep their group scope after a drill-down", async () => {
  const opt = testHierarchy();
  let saved = false, requests = 0;
  const ui = await recapPage({...opt,search:"?period=2024-02&view=grid",
    saveGroups(draft) {
      saved = true;
      assert.equal(draft.visibility, 0);
      assert.equal(draft.rules.find(r => r.path[2] === "Build").group, "ga");
      return {visibility:0, grouping:{...draft,revision:2}};
    },
    recap() {
      requests++;
      const data = boardData();
      data.grouped = true;
      data.topic_labels = {"group:ga":opt.grouping.groups[0], "group:gb":opt.grouping.groups[1],
        "Projects/Alpha":{name:"Notebook"}};
      data.entries = data.entries.slice(0,2).map((r,i)=>({...r, topic:"Projects/Alpha",
        group_topic: !saved && i ? "group:gb" : "group:ga",
        selection_reasons:saved && i ? undefined : r.selection_reasons}));
      data.candidate_count = 2;
      data.project_count = data.highlight_count = saved ? 1 : 2;
      return data;
    }
  });
  assert.match(ui.caption.textContent,/three highlights per group/);
  assert.equal(ui.board.children.length,2);
  ui["manage-groups"].onclick();
  const dialog = ui["group-editor"];
  const list = dialog.querySelector(".ge-body").querySelector(".ge-projects").querySelector(".ge-list");
  list.children[0].querySelector(".ge-name").querySelector(".ge-expand").onclick();
  const assign = list.children[1].children.at(-1);
  assign.value = "ga";
  assign.onchange();
  await dialog.querySelector(".ge-footer").querySelector(".solid").onclick();
  await nextFrame();
  assert.equal(dialog.open,false);
  assert.equal(requests,2);
  assert.equal(ui.board.children.length,1);
  assert.equal(ui.metrics.children[0].children[0].textContent,"1");
  ui.board.children[0].onclick();
  assert.match(childrenText(ui.board),/Notebook/);
  ui["wrapped-open"].onclick();
  assert.match(childrenText(ui["w-body"]),/Groups/);
  ui.wrapped.onkeydown({key:"ArrowRight",preventDefault(){}});
  assert.match(childrenText(ui["w-body"]),/Research.*100\.0%/);
  ui.wrapped.onkeydown({key:"ArrowRight",preventDefault(){}});
  assert.match(childrenText(ui["w-body"]),/Research \/ Notebook/);
  assert.equal(requests,2);
});

test("grouped cards rotate through groups before repeats and honor the monthly shortlist", async () => {
  const opt = testHierarchy(), data = boardData();
  data.grouped = true;
  data.topic_labels = {"group:ga":opt.grouping.groups[0], "group:gb":opt.grouping.groups[1]};
  data.entries = ["Skipped", "First", "Second", "Third", "Other"].map((title,i)=>({
    ...data.entries[i], title, group_topic:i===4 ? "group:gb" : "group:ga",
    review_state:i===4 ? "candidate" : "confirmed", selection_reasons:i ? ["verification"] : undefined
  }));
  data.candidate_count = 5;
  data.highlight_count = 4;
  const ui = await recapPage({...opt,search:"?period=2024-02",recap:data});
  ui["wrapped-open"].onclick();
  const next = () => ui.wrapped.onkeydown({key:"ArrowRight",preventDefault(){}});
  next();
  for (const expected of ["First", "Other", "Second"]) {
    next();
    assert.match(childrenText(ui["w-body"]), new RegExp(expected));
  }
});

test("annual review and private stories show grouped selections, alias, and the ungrouped bucket", async () => {
  const opt = testHierarchy(), data = boardData("2024");
  data.grouped = true;
  data.topic_labels = {"group:ga":opt.grouping.groups[0], "group:":{name:"",color:10,shape:1},
    "Projects/Alpha":{name:"Notebook"}};
  const context = {topic:"Projects/Alpha",group_topic:"group:ga"};
  data.entries = data.entries.map((r,i)=>({...r,...context,group_topic:i ? "group:" : "group:ga"}));
  data.portfolio = { case_count: 1, credited_count: 1, changes: {}, cases: [
    {...context, case_id:"id", title:"Sample", revision:1, change:"new", review_state:"confirmed",
      credited_here:true, credit_period:"2024-12", origin_period:"2024-Q4", sources:["0"],
      source_dates:{"0":"2024-12-15"}, added_sources:[], changed_sources:[], document:[]}
  ]};
  data.annual = {year:"2024", credited_count:1, recorded_months:1, evidence_count:1,
    unknown_months:[], representative_ids:["id"], top_projects:[{topic:"group:",candidates:22}],
    months:Object.entries(data.month_counts).map(([month,records])=>({month,records,credited:0,status:"unknown"})),
    statements:[{...context,case_id:"id",sources:["0"],career_statement:"Reviewed"}],
    metrics:[], corrections:[], manual_sources:[]};
  data.wrapped_stories = [
    {kind:"streak",topics:["group:ga"],dates:["2024-12-01","2024-12-07"],days:7,examples:["0"]},
    {kind:"overtake",topics:["group:ga","group:"],dates:[],examples:[],month:4,before:[13,8],after:[6,22]},
  ];
  const ui = await recapPage({...opt,search:"?period=2024",recap:data});
  assert.match(childrenText(ui.metrics),/Groups/);
  ui.portfolio.onclick();
  assert.match(childrenText(ui.entries),/Research \/ Notebook · Sample/);
  assert.match(childrenText(ui.entries),/Groups by candidate count.*Ungrouped · 22 candidates/);
  assert.doesNotMatch(childrenText(ui.entries),/group:/);
  ui.close.onclick();
  ui["wrapped-open"].onclick();
  ui.wrapped.onkeydown({key:"ArrowRight",preventDefault(){}});
  assert.match(childrenText(ui["w-body"]),/Which group.*Research \/ Notebook/);
  ui.wrapped.onkeydown({key:"ArrowRight",preventDefault(){}});
  assert.match(childrenText(ui["w-body"]),/Research.*Ungrouped/);
  assert.doesNotMatch(childrenText(ui["w-body"]),/group:/);
});

test("home filters and drills down without opening the entire daily file", async () => {
  const home = [
    { source_id: "abcdef01", category: ["Projects","Alpha","Build"], title: "Run", date: "2024-03-02" },
    { source_id: "abcdef02", category: ["Projects","Alpha"], title: "Notes", date: "2024-06-01" },
    { source_id: "abcdef03", category: ["Projects","Beta"], title: "Sign off", date: "2024-06-02" },
  ];
  const opt = { home, source(url) {
    assert.equal(url, "/api/source?id=abcdef01");
    return { visibility:0, content:"**First**", path:"Daily_Logs/a.md" };
  } };
  const ui = await viewer("Not selected", [], undefined, {}, opt);
  assert.equal(ui.map.children.length, 2);
  assert.equal(ui["dash-cards"].children.length, 4);
  ui["month-tab"].onclick();
  assert.equal(ui.period.value,"2024-06");
  ui["quarter-tab"].onclick();
  assert.equal(ui.period.value,"2024-Q2");
  ui["year-tab"].onclick();
  assert.equal(ui.period.value,"2024");
  ui["all-time"].onclick();
  assert.equal(ui.period.value,"");
  ui.map.children[0].onclick();
  assert.equal(ui["home-heading"].textContent, "Alpha");
  assert.equal(ui.list.children.length, 2);
  ui.period.value = "2024-Q1";
  ui.period.onchange();
  assert.equal(ui.list.children.length, 1);
  ui.list.children[0].onclick();
  assert.equal(ui.map.children.length, 0);
  await ui.feed.querySelector(".records").children[0].onclick();
  assert.match(ui["source-body"].html, /<strong>First/);
  ui["source-close"].onclick();
  ui.crumbs.children[0].onclick();
  ui["find-record"].value = "nothing";
  ui["find-record"].oninput();
  assert.equal(ui.feed.children.length, 0);
  assert.equal(ui["no-entries"].hidden, false);
});

test("review instructions offer a read-only lookup, never interpolate untrusted journal text", async () => {
  const data = boardData();
  Object.assign(data.entries[0], {source_id:"0123456789abcdef", title:"unsafe; other-command", revision:2});
  const ui = await recapPage({search:"?period=2024-02&view=grid", recap:data});
  ui.board.children[0].onclick();
  const article = ui.entries.querySelector(".results").children[0].children[0];
  const guide = article.querySelector(".review-guide");
  assert.match(childrenText(guide), /Review as an achievement.*my_role.*outcome.*credit_period/);
  const command = guide.querySelector(".review-steps").querySelector(".review-command");
  assert.match(command.children[0].textContent, /recap show --period 2024-02 --id 0123456789abcdef$/);
  assert.doesNotMatch(command.children[0].textContent, /unsafe|other-command|--state|--stdin/);
  await command.children[1].onclick();
  assert.equal(command.children[1].textContent, "Copy manually");
  data.entries[0].source_id = "0123456789abcdef; other-command";
  ui.board.children[0].onclick();
  assert.doesNotMatch(childrenText(ui.entries), /recap show/);
});

test("monthly cards show project names and open text-only evidence in batches", async () => {
  const privacy = { route: "/recap", search: "?period=2024-02&view=grid", recap: boardData() };
  const ui = await viewer("Example", [], undefined, {}, privacy);
  assert.equal(ui.screen.hidden, false);
  assert.equal(ui.grid["aria-pressed"], "true");
  assert.equal(ui.board.children.length, 2);
  const card = ui.board.children[0];
  assert.equal(card.querySelector(".card-top").children[0].textContent, "A");
  const title = card.querySelector(".card-main").querySelector(".lead");
  assert.equal(title.textContent, "<a>Untrusted</a>");
  assert.equal(title.html, undefined);
  card.onclick();
  assert.equal(ui.drawer.open, true);
  assert.equal(ui["drawer-label"].textContent, "Projects/A");
  const box = ui.entries.querySelector(".results");
  assert.equal(box.children[0].children.length, 1);
  const outcome = box.children[0].children[0].children.find(c => c.tag === "p");
  assert.equal(outcome.textContent, "<img src=x>");
  assert.equal(outcome.html, undefined);
  ui.entries.querySelector(".tabs").children[1].onclick();
  assert.equal(box.children[0].children.length, 20);
  box.children[1].onclick();
  assert.equal(box.children[0].children.length, 22);
  assert.equal(box.children[1].hidden, true);
  ui.close.onclick();
  ui.project.value = "Projects/B";
  ui.project.onchange();
  assert.equal(ui.board.children.length, 1);
  ui["recap-lang"].onclick();
  assert.equal(ui.headline.textContent, "2월의 하이라이트");
  assert.equal(ui.project.value, "Projects/B");
  await ui.documents.onclick();
  assert.equal(privacy.url, "/documents?lang=ko");
  assert.equal(ui.recap.hidden, true);
  assert.equal(ui.board.children.length, 0);
  assert.equal(ui.entries.children.length, 0);
});

test("all three views switch locally and period changes restore the appropriate default", async () => {
  const requests = [];
  const privacy = { route: "/recap", search: "?period=2024-02", recap: url => {
    const period = url.split("=")[1];
    requests.push(period);
    return boardData(period);
  } };
  const ui = await viewer("Example", [], undefined, {}, privacy);
  assert.equal(ui.period.value, "2024-02");
  assert.deepEqual(ui.modes.children, [ui["map-mode"], ui.grid, ui.kanban]);
  assert.equal(ui["map-mode"]["aria-pressed"], "true");
  const color = ui.map.children[0].style["--paper"];
  assert.ok(color);
  assert.ok(ui.period.children.some(group => group.children.some(o => o.textContent.includes("Saved"))));
  ui.kanban.onclick();
  assert.equal(ui.board.className, "kanban");
  ui["map-mode"].onclick();
  assert.equal(ui.map.children.length, 2);
  ui.area.value = "days";
  ui.area.onchange();
  assert.equal(privacy.url, "/recap?period=2024-02&area=days");
  assert.equal(ui.list.children[0].children.at(-1).textContent, "50.0%");
  ui.grid.onclick();
  assert.deepEqual(requests, ["2024-02"]);
  ui.period.value = "2024-Q4";
  await ui.period.onchange();
  assert.equal(ui["map-mode"]["aria-pressed"], "true");
  assert.deepEqual(ui.modes.children, [ui["map-mode"], ui.grid, ui.kanban]);
  assert.equal(ui.board.hidden, true);
  assert.equal(ui.map.children[0].style["--paper"], color);
  ui.list.children[0].onclick();
  assert.equal(ui["drawer-title"].textContent, "A");
  ui.close.onclick();
  ui.grid.onclick();
  assert.equal(ui.board.children.length, 2);
  ui.kanban.onclick();
  assert.equal(privacy.url, "/recap?period=2024-Q4&view=kanban");
  await ui.next.onclick();
  assert.equal(ui.period.value, "2025-Q1");
  assert.equal(ui["map-mode"]["aria-pressed"], "true");
  await ui.prev.onclick();
  ui.period.value = "2024-12";
  await ui.period.onchange();
  assert.deepEqual(ui.modes.children, [ui["map-mode"], ui.grid, ui.kanban]);
  assert.equal(ui["map-mode"]["aria-pressed"], "true");
  await ui.next.onclick();
  assert.equal(privacy.url, "/recap?period=2025-01&area=days");
  assert.deepEqual(requests, ["2024-02", "2024-Q4", "2025-Q1", "2024-Q4", "2024-12", "2025-01"]);
});

test("annual review has twelve monthly shortcuts, evidence, statements and separate totals", async () => {
  const ui = await recapPage({ search: "?period=2024", recap: url => {
    const data = boardData(url.split("=")[1]);
    if (data.period.length !== 4) return data;
    data.portfolio = { case_count: 1, credited_count: 1, changes: {}, cases: [
      { case_id: "id", topic: "Projects/A", title: "Sample", revision: 1, change: "new",
        review_state: "confirmed", credited_here: true, credit_period: "2024-12",
        origin_period: "2024-Q4", sources: ["ref"], source_dates: {ref: "2024-12-01"},
        added_sources: [], changed_sources: [], document: [] }
    ] };
    data.annual = { year: data.period, credited_count: 1, recorded_months: 1, evidence_count: 2,
      unknown_months: [], representative_ids: ["id"], top_projects: [{ topic: "Projects/A", candidates: 22 }],
      months: Object.entries(data.month_counts).map(([month, records]) =>
        ({ month, records, credited: records ? 1 : 0, status: records ? "credited" : "unknown" })),
      statements: [{ topic: "Projects/A", case_id: "id", sources: ["ref"], career_statement: "<i>Done</i>" }],
      metrics: [{metric: "Time", before: "3", after: "2", unit: "min", case_ids: ["id"]}],
      corrections: [], manual_sources: [{source: "Report", topic: "Projects/A", date: "2024-12-01"}] };
    return data;
  } });
  assert.equal(ui.headline.textContent, "2024 in review");
  assert.equal(ui["map-mode"]["aria-pressed"], "true");
  assert.equal(ui.activity.hidden, true);
  assert.equal(ui["year-flow"].querySelector(".months").children.length, 12);
  assert.deepEqual(ui.metrics.children.map(m => m.children[0].textContent), ["1","2","23","2"]);
  ui.portfolio.onclick();
  const text = node => [node.textContent, ...node.children.flatMap(text)];
  assert.ok(text(ui.entries).includes("A · Sample"));
  assert.ok(text(ui.entries).includes("<i>Done</i>"));
  assert.ok(text(ui.entries).includes("3 → 2 min"));
  assert.ok(text(ui.entries).includes("2024-12-01 · Projects/A · Report"));
  ui.close.onclick();
  await ui.prev.onclick();
  assert.equal(ui.period.value, "2023");
  await ui.next.onclick();
  await ui["year-flow"].querySelector(".months").children[11].onclick();
  assert.equal(ui.period.value, "2024-12");
  assert.equal(ui["year-flow"].hidden, true);
  assert.equal(ui.activity.hidden, false);
  assert.equal(ui["map-mode"]["aria-pressed"], "true");
});

test("quarterly portfolio drawer separates credited cases and changed evidence", async () => {
  const data = boardData("2024-Q1");
  const sample = { topic: "Projects/A", title: "Review", revision: 2, change: "updated",
    review_state: "confirmed", confirmed_outcome: "<i>Done</i>", credit_period: "2024-01",
    origin_period: "2024-Q1", sources: ["ref"], source_dates: {ref: "2024-01-05"},
    added_sources: [], changed_sources: [], credited_here: true, document: [{section: "action", text: "Test"}] };
  data.portfolio = { case_count: 2, credited_count: 1, changes: { needs_review: 1 },
    cases: [sample, {...sample, review_state: "needs_review", change: "needs_review",
      changed_sources: ["ref"], credited_here: false, confirmed_outcome: null}] };
  const ui = await recapPage({ search: "?period=2024-Q1", recap: data });
  assert.equal(ui.portfolio.hidden, false);
  ui.portfolio.onclick();
  assert.equal(ui.drawer.open, true);
  const rows = () => ui.entries.querySelector(".results").children[0].children;
  assert.equal(rows().length, 2);
  ui.entries.querySelector(".tabs").children[1].onclick();
  assert.equal(rows().length, 1);
  assert.ok(rows()[0].children.some(c => c.textContent === "<i>Done</i>" && !c.html));
  ui.close.onclick();
  await ui.documents.onclick();
  assert.equal(ui.portfolio.children.length, 0);
});

test("medium heatmap tiles keep the project artwork, name and share together", async () => {
  const data = boardData("2024-Q1");
  const ui = await recapPage({search: "?period=2024-Q1", recap:data});
  ui.map.getBoundingClientRect = () => ({width: 166, height: 180});
  ui["map-mode"].onclick();
  const tile = ui.map.children[0];
  assert.equal(tile.className,"tile mini");
  assert.equal(tile.children[0].tag,"svg");
  assert.equal(tile.children[1].textContent,"A");
  assert.match(tile.children[2].textContent,/%$/);
  assert.equal(JSON.stringify(tile.children[0]),JSON.stringify(ui.list.children[0].querySelector(".badge").children[0]));
});

test("Wrapped supports keyboard navigation, private evidence and scope switches", async () => {
  const ui = await recapPage({search:"?period=2024-02", recap:url=>{
    const data=boardData(url.split("=")[1]);
    data.entries[0].title="긴 제목 ".repeat(40);
    return data;
  }});
  const text = n => [n.textContent, ...n.children.flatMap(text)].join(" ");
  const keys = key => ui.wrapped.onkeydown({key,preventDefault(){}});
  const content=()=>text(ui["w-body"]);
  ui["wrapped-open"].onclick();
  assert.equal(ui.wrapped.open,true);
  assert.match(content(),/Days in the journal/);
  keys("ArrowRight");
  assert.match(content(),/Most candidates/);
  keys("ArrowRight");
  assert.match(content(),/긴 제목/);
  assert.match(content(),/Evidence/);
  keys("Home");
  assert.match(content(),/Days in the journal/);
  keys("End");
  assert.match(content(),/Evidence/);
  await ui["w-range"].children[1].onclick();
  assert.equal(ui.period.value,"2024-Q1");
  await ui["w-range"].children[2].onclick();
  assert.equal(ui.period.value,"2024");
  await ui["w-range"].children[0].onclick();
  assert.equal(ui.period.value,"2024-02");
  await ui["w-nav"].children.at(-1).onclick();
  assert.match(content(),/No current approvals/);
  assert.doesNotMatch(content(),/긴 제목/);
  ui.wrapped.oncancel();
  assert.equal(ui.wrapped.open,false);
  assert.equal(ui["w-body"].children.length,0);
});

test("annual stories reveal on request, keep evidence private and reset on period switch", async () => {
  const data = boardData("2024");
  data.wrapped_stories = [
    {kind:"streak", topics:["Projects/A"], dates:["2024-01-01","2024-01-07"], days:7, examples:["0"]},
    {kind:"overtake", topics:["Projects/A","Projects/B"], dates:[], examples:[],
      month:4, before:[13,8], after:[6,22]},
  ];
  const ui = await recapPage({search:"?period=2024", recap: url =>
    url.endsWith("=2024") ? data : boardData(url.split("=")[1])});
  const text = n => [n.textContent, ...n.children.flatMap(text)].join(" ");
  const card = () => ui["w-body"].children[0];
  ui["wrapped-open"].onclick();
  assert.match(text(card()), /2 stories/);
  ui.wrapped.onkeydown({key:"ArrowRight", preventDefault(){}});
  const main = card().querySelector(".w-main");
  const answer = main.querySelector(".w-answer");
  const evidence = card().querySelector(".w-evidence");
  assert.ok(answer.hidden && evidence.hidden);
  main.children[1].onclick();
  assert.equal(answer.hidden, false);
  assert.equal(evidence.hidden, false);
  assert.match(text(answer), /7 days straight/);
  assert.equal(answer.querySelector(".w-days").children.length, 7);
  assert.match(text(evidence), /<a>Untrusted<\/a>/);
  ui.wrapped.onkeydown({key:"End", preventDefault(){}});
  assert.match(text(card()), /monthly lead/);
  assert.ok(card().querySelector(".w-main").querySelector(".w-answer").hidden);
  await ui["w-range"].children[0].onclick();
  assert.match(text(card()), /Days in the journal/);
  assert.doesNotMatch(text(card()), /monthly lead/);
});

test("private movie waits for choices and complete results, with uninterrupted music and replay", async () => {
  const player = ["dashboard-kit.js", "story_art.js", "story_player.js"].map(file =>
    fs.readFileSync(path.join(__dirname, "../scripts/viewer_ui", file), "utf8")).join("\n");
  const stage = new Element("div");
  stage.parentElement = new Element("main");
  stage.insertBefore = (node, before) => stage.children.splice(stage.children.indexOf(before), 0, node);
  stage.append = node => { node.parentElement = stage; stage.children.push(node); };
  const document = new Element("document");
  document.body = new Element("body");
  document.body.classList.contains = name => name === "wide";
  document.createElementNS = (_, tag) => new Element(tag);
  document.createElement = tag => {
    const node = new Element(tag);
    if (tag === "canvas") node.getContext = () => new Proxy({}, { get: () => () => {} });
    node.querySelector = name => node.children.find(c => c.tag === name);
    node.contains = () => false;
    return node;
  };
  const video = document.createElement("video");
  video.addEventListener = (name, callback) => {video["on" + name] = callback;};
  video.pause = () => {video.paused = true;};
  video.play = () => {video.paused = false; return Promise.resolve();};
  const track = {
    src:"theme.mp3", duration:36, paused:true, currentTime:0,
    play() { this.paused = false; return Promise.resolve(); },
    pause() { this.paused = true; },
  };
  stage.querySelector = tag => tag === "audio" ? track : video;
  stage.contains = () => false;
  const window = {matchMedia: () => ({matches:false}), addEventListener() {}};
  const frames = new Map();
  let serial = 0;
  function runFrame(time) {
    const queued = Array.from(frames.values());
    frames.clear();
    for (const fn of queued) fn(time);
  }
  const cues = [
    {kind:"streak", at:4.625, days:7},
    {kind:"overtake", at:8.625, values:[4,9,4,3,5]},
    {kind:"signature", at:12.625, values:[0,2,4], answer:2},
  ];
  const captions = [{kind:"title"}, {kind:"streak",answer:"7 days",values:[7]},
    {kind:"overtake",bars:["9 → 3", "4 → 5"]}, {kind:"signature"}, {kind:"duet"}, {kind:"closing"}];
  const labels = [["Projects/A"], [{topic:"Projects/A",name:"Notebook"},
    {topic:"group:ga",name:"Research",color:3,shape:6}], [], ["Projects/B", "Projects/A"]];
  vm.runInNewContext(player + "\nplayStories(stage, cues, true, labels, captions);", {
    document, window, stage, cues, captions, labels,
    requestAnimationFrame(fn) { frames.set(++serial, fn); return serial; },
    cancelAnimationFrame(id) { frames.delete(id); },
    setTimeout(fn, delay) { if (delay === 650) fn(); }, clearTimeout(){},
  });
  const [art, copy, panel, feedback, projects, pins] = stage.children;
  const [tools] = stage.parentElement.children;
  const [next, sound, toggle] = tools.children;
  assert.equal(tools.className, "story-tools");
  assert.equal(next.hidden,true);
  assert.equal(sound.title, "Mute");
  assert.equal(toggle.title, "Play straight through");
  assert.equal(sound["aria-pressed"], "true");
  assert.equal(toggle["aria-pressed"], "true");
  assert.match(copy.className, /chapter-title revealed/);
  video.onplaying();
  assert.equal(track.paused,false);
  function at(seconds) {
    video.currentTime = seconds;
    video.ontimeupdate();
  }
  at(3.4);
  assert.equal(next.hidden,true);
  at(4.66);
  assert.equal(video.currentTime,4.66);
  const board = await recapPage({ search: "?period=2024-02&view=grid", recap: boardData() });
  const boardMark = board.board.children[0].children.find(c => c.class === "mark");
  const compareMark = el => assert.equal(JSON.stringify(el),JSON.stringify(boardMark));
  compareMark(projects.children[0].children[0]);
  assert.equal(projects.children[0].children[1].textContent,"A");
  assert.equal(video.controls,false);
  assert.equal(video.paused,true);
  track.currentTime = 4.65;
  video.onpause();
  video.onseeking();
  video.onwaiting();
  video.onseeked();
  assert.equal(track.paused,false);
  assert.equal(track.currentTime,4.65);
  assert.doesNotMatch(copy.className,/revealed/);
  track.currentTime = 12;
  sound.onclick();
  assert.equal(sound.title, "Unmute");
  assert.equal(sound["aria-pressed"], "false");
  assert.equal(track.paused,true);
  sound.onclick();
  assert.equal(track.paused,false);
  document.hidden = true;
  document.visibilitychange();
  assert.equal(track.paused,true);
  document.hidden = false;
  document.visibilitychange();
  assert.equal(track.paused,false);
  panel.children[0].children[0].onclick();
  assert.equal(video.paused,false);
  video.onplaying();
  assert.equal(track.currentTime,12);
  video.pause();
  video.onpause();
  assert.equal(track.paused,true);
  video.play();
  video.onplaying();
  assert.equal(track.currentTime,12);
  assert.ok(!video.controls && panel.hidden);
  at(4.81);
  assert.equal(video.paused,false);
  at(5.6);
  assert.match(copy.className,/revealed/);
  assert.equal(copy.children[2].textContent,"7 days");
  at(7.3);
  video.onpause();
  assert.ok(video.paused && !next.hidden && !track.paused);
  assert.ok(stage.children.find(n => n.className === "story-start").hidden);
  assert.equal(art.hidden,false);
  runFrame(100);
  const pin = pins.children[0];
  const initialY = pin.style.top;
  runFrame(180);
  assert.notEqual(pin.style.top,initialY);
  assert.equal(video.currentTime,7.3);
  assert.equal(copy.children[2].textContent,"7 days");
  document.hidden = true;
  document.visibilitychange();
  assert.equal(frames.size,0);
  assert.ok(track.paused);
  document.hidden = false;
  document.visibilitychange();
  assert.equal(frames.size,1);
  const lastY = pin.style.top;
  runFrame(9000);
  assert.equal(pin.style.top,lastY);
  video.onclick();
  assert.equal(frames.size,0);
  at(7.3);
  assert.equal(pin.style.top,lastY);
  at(7.4);
  assert.ok(!video.paused && next.hidden);
  at(7.85);
  assert.ok(copy.style.opacity > 0 && copy.style.opacity < 1);
  at(8.74);
  assert.equal(art.hidden,true);
  const bars = panel.children[1];
  compareMark(bars.children[0].children[0].children[0]);
  assert.match(bars.children[0].children[1].textContent,/Month 3/);
  bars.children[0].onclick();
  assert.match(feedback.textContent,/Research took the lead/);
  assert.match(bars.children[0].children[1].textContent,/Month 4/);
  at(10);
  assert.equal(copy.children.at(-1).children[1].textContent,"4 → 5");
  compareMark(copy.children.at(-2).children[0]);
  at(11.3);
  assert.ok(video.paused && !next.hidden && feedback.hidden);
  next.onclick();
  at(12.69);
  panel.children[1].children[1].onclick();
  assert.match(feedback.textContent,/You got it/);
  at(15.35);
  assert.equal(next.hidden,false);
  next.onclick();
  at(19.3);
  assert.ok(video.paused && !next.hidden);
  toggle.onclick();
  assert.ok(!video.paused && next.hidden);
  toggle.onclick();
  at(23.4);
  assert.ok(!video.paused && next.hidden);
  video.currentTime = 24;
  video.onended();
  assert.match(copy.className,/chapter-closing revealed/);
  assert.equal(track.paused,true);
  video.currentTime = 0;
  video.onseeked();
  assert.equal(track.currentTime,0);
  at(4.7);
  assert.ok(!panel.hidden && video.paused);
  toggle.onclick();
  assert.equal(toggle.title, "Make interactive");
  assert.equal(toggle["aria-pressed"], "false");
  at(8.7);
  assert.ok(panel.hidden && !video.paused);
  at(11.38);
  assert.ok(next.hidden && !video.paused);
  document.hidden = true;
  document.visibilitychange();
  assert.ok(video.paused);
});

test("Wrapped pauses, advances on a timer, observes reduced motion and stops on close", async () => {
  const options = {route:"/recap",search:"?period=2024-02",recap:boardData(), playback:true};
  const ui=await viewer("Example",[],undefined,{},options);
  const play=()=>ui["w-nav"].children[0].children[0];
  ui["wrapped-open"].onclick();
  assert.equal(play().title,"Pause");
  options.tick();
  assert.equal(ui["w-nav"].children[0].children[2].textContent,"02 / 04");
  play().onclick();
  assert.equal(options.tick,null);
  assert.equal(play().title,"Play");
  play().onclick();
  ui["w-close"].onclick();
  assert.equal(options.tick,null);
  options.reduce=true;
  ui["wrapped-open"].onclick();
  assert.equal(play().title,"Play");
  assert.equal(options.tick,null);
});

test("empty Wrapped stays navigable and public preview only uses server projections", async () => {
  const data=boardData();
  Object.assign(data,{entries:[],candidate_count:0,record_count:0,month_counts:{"2024-02":0}});
  const ui=await recapPage({search:"?period=2024-02",recap:data,
    publicView:{visibility:0,cases:[{title:"Reviewed",role:"Role",result:"Result",evidence:"Evidence"}]}});
  ui["wrapped-open"].onclick();
  const text=n=>[n.textContent,...n.children.flatMap(text)].join(" ");
  assert.match(text(ui["w-body"]),/No records in scope/);
  assert.equal(ui["w-nav"].children[0].children.at(-1).disabled,true);
  await ui["w-nav"].children.at(-1).onclick();
  assert.match(text(ui["w-body"]),/Reviewed/);
  assert.match(text(ui["w-nav"]),/HTML PDF/);
  ui.documents.onclick();
  assert.equal(ui.wrapped.open,false);
});

test("tiny tiles use the same artwork as the ranked list, with an accessible project label", async () => {
  const data = boardData("2024-Q1");
  const ui = await recapPage({ search: "?period=2024-Q1", recap: data });
  const tile = ui.map.children[1];
  const listed = ui.list.children[1];
  assert.equal(tile.className, "tile symbol");
  assert.equal(tile.children.length, 1);
  assert.equal(tile.children[0].tag, "svg");
  assert.match(tile["aria-label"], /^B · /);
  assert.equal(listed.querySelector(".idx").textContent, "02");
  assert.equal(JSON.stringify(tile.children[0]), JSON.stringify(listed.querySelector(".badge").children[0]));
  tile.onclick();
  assert.equal(ui["drawer-title"].textContent, "B");
});

test("project symbols follow the same path across ranking and period changes", async () => {
  const ui = await recapPage({ search: "?period=2024-02&view=grid", recap: url => {
    const data = boardData(url.split("=")[1]);
    if (data.period.includes("Q")) for (const row of data.entries) {
      row.topic = row.topic === "Projects/A" ? "Projects/B" : "Projects/A";
    }
    return data;
  } });
  const mark = el => el.children.find(c => c.class === "mark");
  const initial = mark(ui.board.children[0]);
  assert.ok(initial?.children.length);
  ui.period.value = "2024-Q1";
  await ui.period.onchange();
  const second = ui.list.children[1];
  assert.equal(second.querySelector(".p-name").textContent, "A");
  assert.equal(JSON.stringify(mark(second.querySelector(".badge"))), JSON.stringify(initial));
});

test("explicit view links survive refresh, and empty quarters have no stale tiles", async () => {
  const ui = await recapPage({ search: "?period=2024-Q1&view=kanban", recap: url => {
    const data = boardData(url.split("=")[1]);
    if (data.period === "2024-Q2") Object.assign(data, { entries: [], candidate_count: 0 });
    return data;
  } });
  await ui["recap-refresh"].onclick();
  assert.equal(ui.kanban["aria-pressed"], "true");
  ui["map-mode"].onclick();
  assert.equal(ui.list.children.length, 2);
  await ui.next.onclick();
  assert.equal(ui["no-entries"].hidden, false);
  assert.equal(ui.list.children.length, 0);
  assert.equal(ui.map.children.length, 0);
});

test("a late recap cannot replace a reopened document", async () => {
  let resolve;
  const recap = new Promise(done => { resolve = done; });
  const ui = await viewer("Example", [], undefined, {}, { recap });
  const pending = ui["my-recaps"].click({ preventDefault() {} });
  await ui.documents.onclick();
  resolve(boardData());
  await pending;
  assert.equal(ui.recap.hidden, true);
  assert.equal(ui.board.children.length, 0);
});

test("a visibility change invalidates displayed and in-flight recap data", async () => {
  const privacy = { route: "/recap", search: "?period=2024-Q1", revision: 0, recap: boardData("2024-Q1") };
  const ui = await viewer("Example", [], undefined, {}, privacy);
  ui.list.children[0].onclick();
  privacy.revision++;
  await privacy.check();
  assert.ok(privacy.cleared && privacy.reloaded);
  assert.equal(ui.drawer.open, false);
  assert.equal(ui.entries.children.length, 0);
  assert.equal(ui.map.children.length, 0);
  const stale = { ...privacy, cleared: false, reloaded: false, recap: { ...privacy.recap, visibility: 1 } };
  const page = await viewer("Example", [], undefined, {}, stale);
  assert.ok(stale.cleared && stale.reloaded);
  assert.equal(page.recap.hidden, true);
});

test("a privacy change clears an already open document before reloading", async () => {
  const privacy = { revision: 0 };
  await viewer("Private page", [], undefined, {}, privacy);
  await privacy.check();
  assert.ok(!privacy.cleared);
  privacy.revision++;
  await privacy.check();
  assert.ok(privacy.cleared && privacy.reloaded);
});

test("update notice uses text only and never runs an installer", async () => {
  const ui = await viewer("Example", [], undefined, { latest: "2.0.1", managed: true });
  assert.equal(ui["version-notice"].hidden, false);
  assert.match(ui["version-notice"].textContent, /Update available v2.0.1.*a2t upgrade --dry-run/);
  ui["lang-toggle"].click();
  assert.match(ui["version-notice"].textContent, /새 버전/);
  const offline = await viewer("Example", [], undefined, { latest: "<p>test</p>" });
  assert.ok(!offline["version-notice"].textContent);
});

test("review toggle shows pending entries with missing files and filters by ID", async () => {
  const ui = await viewer("Example", [
    { source_id: "a1", title: "Parent <entry>", path: "Subject/Projects/note.md" },
    { source_id: "b2", title: "Old", path: null },
  ]);
  const toggle = ui["stats-bar"].children[3];
  assert.equal(toggle.tag, "button");
  assert.equal(toggle.textContent, "Needs Review 2");
  toggle.click();
  assert.equal(toggle["aria-pressed"], "true");
  const tree = ui["folder-tree"];
  assert.equal(tree.children.length, 2);
  assert.equal(tree.children[0].textContent, "Parent <entry>");
  assert.equal(tree.children[1].disabled, true);
  ui["tree-search"].input({ target: { value: "b2" } });
  assert.equal(tree.children.length, 1);
  assert.equal(tree.children[0].textContent, "Old");
  toggle.click();
  assert.equal(toggle["aria-pressed"], "false");
  assert.equal(ui["tree-search"].value, "");
});

test("nested list items stay under their parents with mixed list types", async () => {
  const ui = await viewer("- Result\n  - A\n    1. Detail\n  - B\n- Next");
  assert.equal(ui["markdown-view"].html,
    "<ul><li>Result<ul><li>A<ol><li>Detail</li></ol></li><li>B</li></ul></li><li>Next</li></ul>");
});

test("wiki images use vault attachments and Markdown images remain relative", async () => {
  const ui = await viewer("![[image 1.png]] ![[attachments/image.png|Fig]] ![Fig](local.png)");
  const html = ui["markdown-view"].html;
  assert.ok(html.includes('src="/workspace/attachments/image%201.png"'));
  assert.ok(html.includes('src="/workspace/attachments/image.png" alt="Fig"'));
  assert.ok(html.includes('src="/workspace/Daily_Logs/2026-01/local.png"'));
});

const titles = ui => ui["toc-list"].children.map(a => a.textContent);

test("daily log groups nonadjacent topics by parent, preserving every H6 and its body", async () => {
  const md = [
    "# Project A", "## A-1", "### Test", "###### Run", "First result.",
    "# Project B", "## A-1", "### Test", "###### Run", "Other result.",
    "# Project A", "## A-2", "### Test", "###### Run", "Second result.",
    "# Project A", "## A-1", "### Test", "###### Run", "Last result.",
  ].join("\n");
  const ui = await viewer(md);
  assert.equal(ui["mode-rendered"].textContent, "By topic");
  assert.equal(ui["mode-chronological"].hidden, false);
  assert.deepEqual(titles(ui), [
    "Project A", "A-1", "Test", "Run", "Run", "A-2", "Test", "Run",
    "Project B", "A-1", "Test", "Run",
  ]);
  const html = ui["markdown-view"].html;
  assert.deepEqual(html.match(/\w+ result\./g),
    ["First result.", "Last result.", "Second result.", "Other result."]);
  assert.equal((html.match(/<h1 /g) || []).length, 2);
  assert.equal((html.match(/<h6 /g) || []).length, 4);
  ui["toc-list"].children.forEach((link, index) => {
    assert.equal(link.href, "#heading-" + (index + 1));
    assert.ok(html.includes('id="' + link.href.slice(1) + '">' + link.textContent + "</h"));
  });
  assert.match(ui["toc-list"].children[3].className, /toc-depth-3/);
  ui["mode-chronological"].click();
  assert.equal(titles(ui).filter(t => t === "Project A").length, 3);
  assert.deepEqual(ui["markdown-view"].html.match(/\w+ result\./g),
    ["First result.", "Other result.", "Second result.", "Last result."]);
  ui["mode-raw"].click();
  assert.equal(ui["raw-view"].textContent, md);
  assert.equal(ui["toc-panel"].hidden, true);
  ui["mode-rendered"].click();
  assert.equal(ui["toc-panel"].hidden, false);
  assert.equal(ui["markdown-view"].html, html);
  ui["lang-toggle"].click();
  assert.equal(ui["mode-rendered"].textContent, "주제별");
});

test("grouping keeps preambles, quoted headings, code and distinct numbered topics", async () => {
  const ui = await viewer([
    "Intro", "# A", "## A-1", "### A-1-1", "~~~", "# Code", "~~~", "> # Quote",
    "# A", "## A-2", "### A-2-1", "Body", "# A", "## A-1", "### A-1-2", "More",
  ].join("\n"));
  assert.deepEqual(titles(ui), ["A", "A-1", "A-1-1", "A-1-2", "A-2", "A-2-1"]);
  const html = ui["markdown-view"].html;
  assert.ok(html.startsWith("<p>Intro</p>"));
  assert.ok(html.includes("<pre><code># Code</code></pre>"));
  assert.ok(html.includes("<blockquote><h1>Quote</h1></blockquote>"));
  assert.equal((html.match(/id="heading-/g) || []).length, 6);
});

test("entries recorded directly on a parent stay outside the last child topic", async () => {
  const ui = await viewer([
    "# Project A", "## A-1", "### Child", "###### Child entry", "Child result.",
    "## A-1", "###### Parent entry", "Parent result.",
  ].join("\n"));
  assert.deepEqual(titles(ui), ["Project A", "A-1", "Parent entry", "Child", "Child entry"]);
  assert.match(ui["toc-list"].children[2].className, /toc-depth-2/);
  assert.match(ui["toc-list"].children[4].className, /toc-depth-3/);
  ui["mode-chronological"].click();
  assert.deepEqual(titles(ui), ["Project A", "A-1", "Child", "Child entry", "A-1", "Parent entry"]);
});

test("generated record details keep links, escape markup and preserve the original file", async () => {
  const md = "# Field notes\n\n**Kind**: experiment\n**Files**: `data/field.csv`\n" +
    "**Commit**: `abc1234`\n\n**Files**: <img>\nKeep this visible.";
  const ui = await viewer(md);
  const html = ui["markdown-view"].html;
  assert.match(html, /<details class="entry-meta"><summary><b>experiment<\/b><span>Record details/);
  assert.match(html, /<code>abc1234<\/code>.*<\/details>/);
  assert.match(html, /<p><strong>Files<\/strong>: &lt;img&gt;<br>Keep this visible\.<\/p>/);
  assert.equal(ui["raw-view"].textContent, md);
  const subject = await viewer("**Date/Log**: [April](../Daily_Logs/day.md)\n**Source ID**: 123\n\nText", [], "Subject/Fruit.md");
  assert.match(subject["markdown-view"].html, /<details .*data-md-path="Daily_Logs\/day.md".*<\/details>/);
});

test("subject and review documents retain repeated section labels in source order", async () => {
  for (const file of ["Subject/Example.md", "Topic_Reviews/Example.md"]) {
    const ui = await viewer("# Title\n## A\nText\n## B\nMore\n## A\nEnd", [], file);
    assert.deepEqual(titles(ui), ["Title", "A", "B", "A"]);
    assert.equal(ui["mode-chronological"].hidden, true);
    assert.equal(ui["mode-rendered"].textContent, "Rendered");
  }
});

test("chronology reconstructs interleaved paths and leaves old entries in order", async () => {
  const record = (n, name) => "###### " + name + "\r\n<!-- a2t-" + n + "-source-id: abcdef0" + n + " -->\r\nResult " + n;
  const md = [
    "# A", "## Alpha", "###### Legacy", "<!-- research-notes-source-id: abcdef00 -->", "Old",
    record(4, "Parent"), "### Child", record(1, "First"), record(3, "Third"),
    "## Beta", record(2, "Second"), "# B", record(5, "Last"),
  ].join("\r\n");
  const ui = await viewer(md);
  assert.deepEqual(titles(ui), ["A", "Alpha", "Legacy", "Parent", "Child", "First", "Third", "Beta", "Second", "B", "Last"]);
  ui["mode-chronological"].click();
  assert.deepEqual(titles(ui), ["A", "Alpha", "Legacy", "A", "Alpha", "Child", "First",
    "Beta", "Second", "Alpha", "Child", "Third", "Alpha", "Parent", "B", "Last"]);
  assert.deepEqual(ui["markdown-view"].html.match(/Result \d/g), ["Result 1", "Result 2", "Result 3", "Result 4", "Result 5"]);
  assert.equal(ui["raw-view"].textContent, md);
  assert.ok(!ui["markdown-view"].html.includes("source-id"));
});
