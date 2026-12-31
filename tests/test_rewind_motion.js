// Optional browser regression test. Run with node --test tests/test_rewind_motion.js
// with Playwright and Chromium installed. All inputs are synthetic and local.
const assert = require("node:assert/strict");
const test = require("node:test");
const fs = require("node:fs");
const path = require("node:path");

let chromium;
try {
  ({ chromium } = require("playwright"));
} catch (error) {
  if (error.code !== "MODULE_NOT_FOUND") throw error;
}

const assets = path.join(__dirname, "../scripts/viewer_ui");
const read = file => fs.readFileSync(path.join(assets, file), "utf8");
const edition = {
  product: "Agent2Topic", period: "2024", calendar_days: ["2024-01-02"],
  active_days: 1, record_count: 6, topic_count: 2, leaders: [
    {topic: "Alpha", active_days: 1, record_count: 4},
    {topic: "Beta", active_days: 1, record_count: 2},
  ],
  book_pages: {Alpha: [{start: "2024-01-02", end: "2024-01-02", days: 1,
    branch: "Chapter <one>", records: 4, alongside: ["Art/Ink"]}]},
  stories: [
    {kind: "overtake", topics: ["Alpha", "Beta"],
      evidence: {month: 2, before: [3, 1], after: [1, 4]}},
    {kind: "duet", topics: ["Alpha", "Beta"], evidence: {shared_days: 1, active_days: [1, 1]}},
    {kind: "signature", topics: [], evidence: {activity: "feature", days: 3, total: 4}},
  ],
};
const player = data => `<!doctype html><html lang="en"><style>${read("rewind-player.css")}</style>
  <body>${read("rewind-player.html")}<script>${read("dashboard-kit.js")}
  ${read("offline.js")}
  playRewind(${JSON.stringify(data)});
  </script></body></html>`;
const html = player(edition);

test("Agent Rewind previews one combined session count, restores edits and confirms downloaded names", {
  skip: !chromium && "Install Playwright to exercise the browser dashboard",
}, async t => {
  const browser = await chromium.launch({channel: process.env.REWIND_BROWSER || undefined});
  t.after(() => browser.close());
  const page = await browser.newPage({locale: "ko-KR", reducedMotion: "reduce", viewport: {width: 375, height: 800}});
  page.setDefaultTimeout(7000);
  const requests = [];
  const scans = [];
  const sources = ["codex", "claude", "gemini"];
  const counts = () => page.locator("#agent-counts b").allTextContents();
  const playData = {product:"Agent2Topic", sessions:true, period:"2024", calendar_days:["2024-12-20"],
    active_days:1, record_count:1, topic_count:1, leaders:[{topic:"Alpha", active_days:1, record_count:1}],
    book_pages:{Alpha:[{start:"2024-12-20",end:"2024-12-20",days:1,branch:"2024-12",records:1}]},stories:[]};
  await page.route("http://127.0.0.1/**", route => {
    const url = new URL(route.request().url());
    if (url.pathname === "/watch") return route.fulfill({contentType: "text/event-stream", body: ": ok\n\n"});
    if (url.pathname === "/options") return route.fulfill({json: {mode: null, language_auto: true, sources}});
    if (url.pathname === "/catalog") {
      const {mode} = route.request().postDataJSON();
      scans.push(route.request().postDataJSON());
      const year = route.request().postDataJSON().year || "2024";
      return route.fulfill({json: {
        mode, year, years: ["2024", "2023"], counts: {compressed: 3}, language_auto: true, sources,
        agent_counts: {codex:1, claude:1, gemini:1},
        edition: {status: year === "2024" ? "ready" : "locked", through: year + "-12-20", available_on: "2025-12-20"},
        projects: [
          {key: "first", name: "Alpha", dates: [year + "-12-20", year + "-12-31"],
            agent_counts:{codex:0, claude:1, gemini:1}},
          {key: "second", name: "Beta", dates: [year + "-12-30"], agent_counts:{codex:1, claude:0, gemini:0}},
        ],
      }});
    }
    if (url.pathname === "/play") {
      requests.push(route.request().postDataJSON());
      return route.fulfill({contentType: "text/html", body: player(playData),
        headers: {"X-A2T-Rewind-Receipt": "temporary"}});
    }
    return route.fulfill({path: path.join(assets, url.pathname === "/" ? "instant.html" : url.pathname)});
  });
  await page.goto("http://127.0.0.1/");
  await page.locator("#setup").waitFor();
  assert.equal(await page.title(), "Agent Rewind · 세션 미리보기");
  assert.equal(await page.locator("#setup input:checked").inputValue(), "work");
  assert.equal(await page.locator("#setup select").count(), 0);
  assert.deepEqual(await page.locator("#sources li").allTextContents(), ["Codex", "Claude Code", "Gemini CLI"]);
  assert.match(await page.locator("#intro").textContent(), /일지/);
  assert.deepEqual(scans, []);
  await page.click("#start");
  await page.locator("#edit").waitFor();
  assert.deepEqual(scans, [{mode:"work"}]);
  assert.deepEqual(await counts(), ["1", "1", "1"]);
  assert.equal(await page.locator("html").getAttribute("lang"), "ko");
  assert.ok(await page.locator("#warning code").isVisible());
  assert.ok(await page.locator("#open").isEnabled());
  assert.deepEqual(await page.locator("#list span").allTextContents(), ["Alpha", "Beta"]);
  assert.equal(await page.locator("#list input").count(), 0);
  await page.click("#edit");
  assert.equal(await page.locator("#list :checked").count(), 2);
  await page.locator("#filter").fill("Alpha");
  await page.locator("#all").click();
  assert.deepEqual(await counts(), ["1", "0", "0"]);
  assert.ok(await page.locator("#open").isDisabled());
  await page.locator("#all").click();
  await page.locator("#filter").fill("Beta");
  await page.locator("#all").click();
  await page.click("#edit");
  assert.deepEqual(await page.locator("#list span").allTextContents(), ["Alpha"]);
  assert.deepEqual(await counts(), ["0", "1", "1"]);
  await page.reload();
  await page.locator("#setup").waitFor();
  assert.deepEqual(scans, [{mode:"work"}]);
  await page.click("#start");
  await page.locator("#edit").waitFor();
  assert.deepEqual(await page.locator("#list span").allTextContents(), ["Alpha"]);
  assert.deepEqual(await counts(), ["0", "1", "1"]);
  assert.ok(await page.locator("#status").isVisible());
  assert.doesNotMatch(await page.evaluate(() => JSON.stringify(sessionStorage)), /Alpha|Beta/);
  await page.locator("#lang").click();
  assert.equal(await page.title(), "Agent Rewind · Session preview");
  assert.match(await page.locator("#through").textContent(), /1 session start/);
  assert.match(await page.locator("#unit").textContent(), /separate from your journal/);
  assert.deepEqual(await page.locator("#numbers b").allTextContents(), ["1", "2", "2"]);
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), 375);
  await page.locator("#open").click();
  const frame = page.frameLocator("iframe");
  await frame.locator("#save").waitFor();
  assert.match(await page.locator("dialog aside").textContent(), /Could not save/);
  await page.locator("dialog aside button").click();
  assert.equal(await page.locator("dialog aside").count(), 0);
  assert.deepEqual(requests, [{year: "2024", projects: ["first"], mode: "work", language: "en", auto_language: false}]);
  assert.equal(await frame.locator("#cards").isVisible(), false);
  await frame.locator("#save").click();
  await page.locator("#download[open]").waitFor();
  assert.deepEqual(await page.locator("#download-projects li").allTextContents(), ["Alpha"]);
  assert.ok((await page.locator("#download").boundingBox()).height < 480);
  await page.click("#cancel-save");
  await frame.locator("#save").click();
  const [file] = await Promise.all([page.waitForEvent("download"), page.click("#save-html")]);
  assert.equal(file.suggestedFilename(), "Agent-Rewind-work-2024.html");
  const output = fs.readFileSync(await file.path(), "utf8");
  assert.match(output, /Alpha/);
  assert.doesNotMatch(output, /Beta/);
  await frame.locator("#close").click();
  await page.locator("iframe").waitFor({state: "detached"});
  await page.selectOption("#year", "2023");
  await page.getByText("SEALED", {exact: true}).waitFor();
  assert.ok(await page.locator("#open").isDisabled());
  await page.click("#scope");
  assert.equal(await page.locator("#list .project").count(), 0);
  await page.check('[value="personal"]');
  await page.click("#start");
  await page.locator("#edit").waitFor();
  assert.deepEqual(scans, [{mode:"work"}, {mode:"work"}, {year:"2023",mode:"work"}, {mode:"personal"}]);
  assert.match(await page.locator("#scope").textContent(), /Personal/);
  assert.deepEqual(await counts(), ["1", "1", "1"]);
});

test("dashboard editor suggests, assigns, overrides, renames and deletes local groups", {
  skip: !chromium && "Install Playwright to exercise the browser dashboard",
}, async () => {
  const browser = await chromium.launch({channel: process.env.REWIND_BROWSER || undefined});
  try {
    const page = await browser.newPage({viewport:{width:1150,height:800}});
    page.setDefaultTimeout(5000);
    await page.route("http://127.0.0.1/**", route => route.fulfill({contentType:"text/html", body:"<!doctype html>"}));
    await page.goto("http://127.0.0.1/");
    await page.setContent('<div id="group-switch"></div><button id="by-group"></button>' +
      '<button id="by-topic"></button><button id="by-project"></button><button id="manage-groups"></button>' +
      '<div id="group-label"></div><nav id="recap-trail"></nav><div id="projects-label"></div>' +
      '<div id="directory-title"></div><div id="panorama"></div><select id="project"></select>' +
      '<dialog id="group-editor" style="width:900px"></dialog>');
    await page.addScriptTag({content:read("groups.js")});
    await page.addScriptTag({content:read("dashboard-kit.js")});
    await page.evaluate(() => {
      const $ = id => document.getElementById(id);
      const el = (tag,cls,text,parent) => {
        const n = document.createElement(tag);
        n.className = cls;
        if (text) n.textContent = text;
        parent.append(n);
        return n;
      };
      const home = ["Lab","Other"].map(x=>({category:["Projects",x,"Analysis"]}));
      const host = { rows:()=>home, grouping:()=>window.saved,
        saveGroups: async value => { window.saved = value; } };
      const change = () => { model.sync(); model.controls(true); };
      const model = createGrouping({...createProjectMarks(), $, el, t:(ko,en)=>en, icon:()=>{}, host, change});
      change();
    });
    const one = sel => page.locator(sel).first();
    await page.click("#by-group");
    await page.click(".ge-add");
    await one(".ge-group input").fill("Lab");
    assert.equal(await page.locator(".ge-suggest").count(),1);
    await page.click(".ge-suggest");
    await one(".ge-name input").fill("Studio");
    await one(".ge-expand").click();
    await one(".nested select").selectOption("");
    await page.locator(".ge-grip").last().dragTo(one(".ge-group"));
    await one(".ge-shape").click();
    await page.click(".ge-footer .solid");
    const draft = await page.evaluate(()=>window.saved);
    assert.equal(draft.aliases[0].name,"Studio");
    assert.equal(draft.rules.filter(r=>r.group===draft.groups[0].id).length,2);
    assert.equal(draft.rules.find(r=>r.path.length===3).group,"");
    await page.click("#manage-groups");
    await one(".ge-group input").fill("Renamed");
    await page.click(".ge-footer .solid");
    assert.equal(await page.evaluate(()=>window.saved.groups[0].name),"Renamed");
    await page.click("#manage-groups");
    await page.click(".ge-remove");
    await page.click(".ge-footer .solid");
    assert.equal(await page.evaluate(()=>window.saved.groups.length),0);
    assert.equal(await page.locator("#by-project").getAttribute("aria-pressed"),"true");
  } finally {
    await browser.close();
  }
});

test("only a ready edition takes over the letterbox, preserving older replays", {
  skip: !chromium && "Install Playwright to exercise the browser dashboard",
}, async t => {
  const browser = await chromium.launch({channel: process.env.REWIND_BROWSER || undefined});
  t.after(() => browser.close());
  const page = await browser.newPage({reducedMotion: "reduce"});
  const panel = read("index.html").match(/<aside class="edition"[\s\S]*?<\/aside>/)[0];
  await page.setContent(`<!doctype html><style>${read("letterbox.css")}</style>${panel}
    <script>${read("dashboard-kit.js")}</script>`);
  const draw = (status, years, days = 30) => page.evaluate(([status, years, days]) => {
    presentEdition({status, year: "2026", opened_years: years, days_left: days},
      false, year => window.lastOpened = year);
  }, [status, years, days]);
  const visible = id => page.locator("#" + id).isVisible();
  await draw("locked", []);
  assert.ok(await visible("mail-drawer"));
  assert.equal(await visible("editionYear"), false);
  assert.equal(await visible("annual-open"), false);
  assert.equal(await page.locator("#mail-count").textContent(), "0 letters");
  await draw("locked", ["2025"], 1);
  assert.equal(await page.locator("#editionYear").textContent(), "Tomorrow");
  assert.equal(await page.locator(".letter").isVisible(), false);
  await draw("ready", ["2025"]);
  assert.ok(await visible("annual-open"));
  assert.equal(await visible("mail-drawer"), false);
  await page.locator("#archive button").click();
  assert.equal(await page.evaluate(() => window.lastOpened), "2025");
  await page.locator(".letter").click();
  assert.equal(await page.evaluate(() => window.lastOpened), "2026");
  await draw("opened", ["2026", "2025", "2024", "2023", "2022", "2021"]);
  assert.equal(await page.locator(".keepsake").count(), 5);
  assert.equal(await page.locator("#archive button").count(), 6);
  await page.locator("#archive button").last().click();
  assert.equal(await page.evaluate(() => window.lastOpened), "2021");
  await draw("unavailable", []);
  assert.equal(await page.locator("#archive button, .keepsake").count(), 0);
  assert.equal(await visible("annual-open"), false);
});

test("Rewind uses the primary browser language unless the saved edition has a fixed language", {
  skip: !chromium && "Install Playwright to exercise the browser player",
}, async t => {
  const browser = await chromium.launch({channel: process.env.REWIND_BROWSER || undefined});
  t.after(() => browser.close());
  for (const [locale, auto, expected] of [["ko-KR", true, "ko"], ["fr-FR", true, "en"], ["ko-KR", false, "en"]]) {
    const page = await browser.newPage({locale});
    await page.setContent(player({...edition, auto_language: auto}));
    assert.equal(await page.locator("html").getAttribute("lang"), expected);
    assert.equal(await page.locator("#launch strong").textContent(), expected === "ko" ? "밀랍을 눌러 열기" : "Break the seal");
    await page.close();
  }
});

test("private Rewind uses group names and artwork from the edition on the shelf and in stories", {
  skip: !chromium && "Install Playwright to exercise the browser player",
}, async t => {
  const browser = await chromium.launch({channel: process.env.REWIND_BROWSER || undefined});
  t.after(() => browser.close());
  const page = await browser.newPage({reducedMotion:"reduce"});
  page.setDefaultTimeout(5000);
  const errors = [];
  page.on("pageerror", error => errors.push(error.message));
  const topics = ["group:ga","group:"];
  await page.setContent(player({...edition, grouped:true, topic_labels:{
    "group:ga":{name:"Team <A>",color:3,shape:6}, "group:":{name:"",color:10,shape:1}},
    leaders:edition.leaders.map((item,i)=>({...item,topic:topics[i]})),
    book_pages:{"group:ga":[{...edition.book_pages.Alpha[0],branch:"Notebook / Tests"}]},
    stories:[{...edition.stories[0],topics}]}));
  assert.match(await page.locator(".hit .sub").textContent(), /2 groups/);
  assert.equal(await page.locator(".library h2").textContent(), "Your most visited groups");
  assert.deepEqual(await page.locator(".spine b").allTextContents(), ["Team <A>","Ungrouped"]);
  assert.deepEqual(await page.locator("section.race .tile b").allTextContents(), ["Team <A>","Ungrouped"]);
  assert.ok(await page.evaluate(() => {
    const box = document.createElement("div");
    createProjectMarks().mark(box, {color:3,shape:6});
    return box.innerHTML === document.querySelector(".spine .stamp").innerHTML;
  }));
  await page.click("#launch");
  await page.click(".hit");
  await page.click("#next");
  await page.click(".spine:first-of-type");
  assert.equal(await page.locator(".endpaper h3").textContent(),"Team <A>");
  assert.match(await page.locator(".lines").textContent(), /Tests.*Notebook/);
  assert.doesNotMatch(await page.locator("main").textContent(), /group:/);
  assert.deepEqual(errors,[]);
});

test("Rewind waits for the seal, finishes each gesture, and resets on replay", {
  skip: !chromium && "Install Playwright to exercise the browser player",
}, async t => {
  const browser = await chromium.launch({channel: process.env.REWIND_BROWSER || undefined});
  t.after(() => browser.close());
  const page = await browser.newPage({reducedMotion: "no-preference"});
  page.setDefaultTimeout(8000);
  const errors = [];
  page.on("pageerror", e => errors.push(e.message));
  await page.setContent(html);
  const click = selector => page.locator(selector).evaluate(node => node.click());
  assert.equal(await page.locator(".active").count(), 0);
  const timeline = await page.evaluate(() => {
    document.querySelector("#launch").click();
    return document.querySelector("#cover").getAnimations({subtree: true}).map(a => a.animationName);
  });
  for (const name of ["peel", "lift-flap", "pull", "unfold-top", "unfold-bottom", "iris"]) {
    assert.ok(timeline.includes(name), name);
  }
  await page.waitForSelector("#cover", {state: "hidden"});
  await page.waitForSelector("#year.active");
  assert.equal(await page.locator("#auto").getAttribute("aria-pressed"), "false");
  const phase = value => page.waitForFunction(
    state => document.querySelector("main").dataset.phase === state, value);
  const hidden = () => page.locator("#next").isHidden();
  const next = async (state = "choose") => {
    await phase("ready");
    assert.equal(await hidden(), false);
    await click("#next");
    await phase(state);
  };
  await phase("choose");
  assert.ok(await hidden());
  await click("#next");
  assert.ok(await page.locator("#year").isVisible());
  await page.keyboard.press("ArrowRight");
  await phase("playing");
  assert.ok(await hidden());
  await next();
  await click(".spine:first-of-type");
  assert.ok(await hidden());
  await phase("ready");
  assert.equal(await page.locator(".lines strong").textContent(), "4 records");
  assert.match(await page.locator(".lines").textContent(), /Chapter <one>/);
  await click(".volume:nth-child(2)");
  assert.ok(await hidden());
  await phase("ready");
  assert.equal(await page.locator(".endpaper h3").textContent(), "Beta");
  await next();
  const answer = () => page.locator("section.race .winner b").textContent();
  assert.equal(await answer(), "Alpha");
  await click("section.race .tile:nth-child(2)");
  assert.equal(await answer(), "Alpha");
  await page.waitForSelector("[data-verdict=correct] .prize");
  assert.ok(await hidden(), "leave time for the verdict, including the burst");
  await phase("ready");
  assert.equal(await answer(), "Beta");
  await click("section.race .tile:first-child");
  assert.equal(await answer(), "Beta");
  assert.equal(await page.locator(".verdict").count(), 1);
  await next();
  await click("section.duet .tile:first-child");
  assert.ok(await hidden());
  assert.match(await page.locator("#help").textContent(), /other/);
  await click("section.duet .tile:nth-child(2)");
  await phase("ready");
  assert.equal(await page.locator(".joint").textContent(), "1 day");
  await next();
  await click(".key:first-child");
  await phase("ready");
  await page.waitForSelector("[data-verdict=missed] .evidence");
  assert.match(await page.locator("section.keys .evidence").textContent(), /75%/);
  await click("#prev");
  await phase("ready");
  assert.equal(await page.locator("section.duet.active.joined").count(), 1);
  await next("ready");
  await next("ready");
  await click("#next");
  await click("#skip");
  await phase("choose");
  assert.equal(await answer(), "Alpha");
  assert.equal(await page.locator(".joined, .verdict, .reading").count(), 0);
  await page.goto("about:blank");
  await page.setContent(html);
  await click("#launch");
  await page.emulateMedia({reducedMotion: "reduce"});
  await page.waitForSelector("#cover", {state: "hidden"});
  for (let i = 0; i < 3; i++) {
    await phase("choose");
    await click("#help");
    await phase("ready");
    if (i < 2) await click("#next");
  }
  assert.equal(await answer(), "Beta");
  assert.equal(await page.locator("[data-verdict=answer]").count(), 1);
  assert.equal(await page.evaluate(() => document.getAnimations().length), 0);
  // Turning on auto at a completed result must leave its verdict intact.
  await click("#auto");
  await phase("ready");
  assert.equal(await page.locator("section.race").getAttribute("data-verdict"), "answer");
  await page.waitForSelector("section.duet.active");
  await click("#auto");
  assert.equal(await page.locator("#auto").getAttribute("aria-pressed"), "false");
  await click("#help");
  await phase("ready");
  assert.equal(await page.locator(".joint").textContent(), "1 day");
  assert.deepEqual(errors, []);
});
