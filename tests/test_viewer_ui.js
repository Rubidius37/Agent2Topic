// Run with node --test tests/test_viewer_ui.js. No browser, workspace or network.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

class Element {
  constructor(tag) {
    this.tag = tag;
    this.parentElement = {};
    this.children = [];
    this.classList = { toggle() {} };
    this.style = { setProperty() {} };
  }
  set innerHTML(value) {
    this.html = value;
    this.children = [];
  }
  addEventListener(name, callback) { this[name] = callback; }
  setAttribute(name, value) { this[name] = value; }
  appendChild(child) { this.children.push(child); }
  getAttribute(name) { return this[name]; }
  scrollIntoView() { this.scrolled = true; }
  querySelectorAll() { return []; }
}

const nextFrame = () => new Promise(resolve => setImmediate(resolve));

async function viewer(content, entries = [], file = "Daily_Logs/2026-01/2026-01-01.md", release = {}, privacy = {}) {
  const elements = {};
  const document = {
    body: Object.assign(new Element("body"), { replaceChildren() { privacy.cleared = true; } }),
    documentElement: {},
    createElement: tag => new Element(tag),
    getElementById: id => (elements[id] = new Element(id)),
  };
  const fetch = async url => ({
    ok: true,
    json: async () => url === "/api/version" ? release : url === "/api/visibility"
      ? { visibility: privacy.revision } : url === "/api/tree"
      ? { status: "ok", language: "en", review_entries: entries, default_file: file, visibility: 0 }
      : url.startsWith("/api/recap?") ? (typeof privacy.recap === "function" ? privacy.recap(url) : privacy.recap)
      : { status: "ok", path: file, content },
  });
  const js = fs.readFileSync(path.join(__dirname, "../scripts/viewer_ui/viewer.js"), "utf8");
  const window = new Element("window");
  window.location = { pathname: privacy.route || "/", search: privacy.search || "",
    reload() { privacy.reloaded = true; } };
  window.history = { replaceState(a, b, url) {
    privacy.url = url;
    window.location.pathname = url.split("?")[0];
  } };
  window.setInterval = (check) => { privacy.check = check; };
  vm.runInNewContext(js, { document, fetch, window, URLSearchParams });
  await nextFrame();
  return elements;
}

function monthlyData(period = "2024-02") {
  const entries = Array.from({ length: 23 }, (_, i) => ({
    source_id: String(i), topic: i === 1 ? "Projects/B" : "Projects/A", date: period + "-15",
    review_state: "candidate", title: "<a>Untrusted</a>", fields: { outcome: "<img src=x>" },
    selection_reasons: i < 2 ? ["verification"] : undefined,
  }));
  return { period, periods: ["2024-01", "2024-02"], candidate_count: 23, record_count: 23,
    weekly_records: [0, 0, 23, 0, 0], confirmed_cases: 0, entries, project_count: 2, active_days: 1,
    highlight_count: 2, as_of: period + "-20T12:30:00", timezone: "local" };
}

test("monthly page groups by project, links the outline and loads other candidates on demand", async () => {
  const privacy = { recap: monthlyData() };
  const ui = await viewer("Example", [], undefined, {}, privacy);
  const report = ui["monthly-content"];
  const sections = () => report.children.filter(c => c.tag === "section");
  await ui["my-recaps"].click({ preventDefault() {} });
  assert.equal(ui.monthly.hidden, false);
  assert.equal(ui["monthly-saved"].children[1].textContent, "2024-02");
  assert.equal(ui["monthly-distribution"].children.length, 6);
  assert.equal(sections().length, 2);
  assert.equal(sections()[0].children[0].children[0].textContent, "A");
  const highlight = sections()[0].children[2];
  assert.equal(highlight.children[1].textContent, "<a>Untrusted</a>");
  assert.equal(highlight.children[2].textContent, "<img src=x>");
  assert.equal(highlight.children[3].children[1].textContent, "Verification record");
  const more = sections()[0].children.at(-1);
  assert.equal(more.children[1].children.length, 0);
  more.open = true;
  more.toggle();
  assert.equal(more.children[1].children.length, 20);
  more.children[2].click();
  assert.equal(more.children[1].children.length, 21);
  assert.equal(more.children[2].hidden, true);
  ui["toggle-projects"].click();
  ui["toc-list"].children[1].click({ preventDefault() {} });
  assert.equal(ui["toggle-projects"]["aria-expanded"], "false");
  assert.ok(sections()[1].scrolled);
  ui["monthly-project"].value = "Projects/B";
  ui["monthly-project"].onchange();
  assert.equal(sections().length, 1);
  await ui["lang-toggle"].click();
  assert.equal(sections()[0].children[0].children[0].textContent, "B");
  assert.equal(ui["toc-title"].textContent, "프로젝트 목차");
  await ui["close-monthly"].click();
  assert.equal(privacy.url, "/");
  assert.equal(sections().length, 0);
  assert.equal(ui["monthly-project"].onchange, null);
});

test("direct recap page supports saved months and viewer navigation", async () => {
  const privacy = { route: "/recap", search: "?period=2024-02", recap: url => monthlyData(url.split("=")[1]) };
  const ui = await viewer("Example", [], undefined, {}, privacy);
  assert.equal(ui["monthly-period"].value, "2024-02");
  ui["monthly-saved"].value = "2024-01";
  await ui["monthly-saved"].change();
  assert.equal(privacy.url, "/recap?period=2024-01");
  await ui["history-back"].click();
  assert.equal(ui["monthly-period"].value, "2024-02");
  await ui["history-forward"].click();
  assert.equal(ui["monthly-period"].value, "2024-01");
  await ui["close-monthly"].click();
  assert.equal(ui.monthly.hidden, true);
});

test("a late recap cannot replace a reopened document", async () => {
  let resolve;
  const recap = new Promise(done => { resolve = done; });
  const ui = await viewer("Example", [], undefined, {}, { recap });
  const pending = ui["my-recaps"].click({ preventDefault() {} });
  await ui["close-monthly"].click();
  resolve(monthlyData());
  await pending;
  assert.equal(ui.monthly.hidden, true);
  assert.equal(ui["monthly-content"].children.length, 0);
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
  assert.equal(ui["toc-list"].parentElement.hidden, true);
  ui["mode-rendered"].click();
  assert.equal(ui["toc-list"].parentElement.hidden, false);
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
