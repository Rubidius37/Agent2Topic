// Run with node --test tests/test_document_viewer.js and optional Playwright.
// Use the shipped documents UI with an in-memory workspace and no live server.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");

let chromium;
try {
  ({ chromium } = require("playwright"));
} catch (error) {
  if (error.code !== "MODULE_NOT_FOUND") throw error;
}

const assets = path.join(__dirname, "../scripts/viewer_ui");
const staticFiles = new Set(fs.readdirSync(assets));
const origin = "http://127.0.0.1";
const guide = "Subject/Orchard/Field notes.md";
const daily = "Daily_Logs/2026-04-08.md";
const files = new Map([
  [guide, "# Field notes\n\n" + "First observation.\n\n".repeat(50) +
    "## Harvest\n\n" + "A sample paragraph.\n\n".repeat(35)],
  [daily, "# Projects\n\n## Orchard\n\n###### Planting\n<!-- a2t-1-source-id: abcd1234 -->\n\nSeedlings planted."],
]);
const file = name => ({ type: "file", name: name.split("/").at(-1), path: name });
const tree = {
  status: "ok", visibility: 0, language_auto: true, default_file: guide, review_entries: [], home: [],
  sections: [
    { id: "Subject", label_en: "Subjects", label_ko: "주제 문서", count: 1,
      children: [{type: "folder", name: "Orchard", path: "Subject/Orchard", count: 1, children: [file(guide)]}] },
    { id: "Daily_Logs", label_en: "Daily logs", label_ko: "원본 일지", count: 1, children: [file(daily)] },
  ],
};

async function openDocuments(browser, width) {
  const page = await browser.newPage({viewport: {width, height: 840}, locale: "ko-KR", reducedMotion: "reduce"});
  page.setDefaultTimeout(6000);
  const errors = [];
  page.on("pageerror", error => errors.push(error.message));
  await page.route("**/*", route => {
    const url = new URL(route.request().url());
    if (url.origin !== origin) return route.abort();
    const name = url.pathname === "/documents" ? "index.html" : url.pathname.slice(1);
    if (staticFiles.has(name)) return route.fulfill({path: path.join(assets, name)});
    if (name === "api/tree") return route.fulfill({json: tree});
    if (name === "api/file") {
      const key = url.searchParams.get("path");
      if (!files.has(key)) return route.fulfill({status: 404});
      return route.fulfill({json: {status: "ok", path: key, content: files.get(key)}});
    }
    if (name === "api/session/watch") return route.fulfill({status: 204});
    return route.fulfill({json: {visibility: 0, status: "ok", latest: null}});
  });
  await page.goto(origin + "/documents?lang=en");
  await page.locator("#markdown-view h1", {hasText: "Field notes"}).waitFor();
  assert.ok(await page.locator("#documents-page").isVisible());
  assert.equal(await page.locator("html").getAttribute("lang"), "en");
  assert.match(await page.locator("#doc-nav-current").innerText(), /Documents/);
  return {page, errors};
}

// A closed drawer may be off-canvas while still occupying a CSS layout box.
async function panel(page, selector, open) {
  await page.waitForFunction(({selector, open}) => {
    const el = document.querySelector(selector);
    const r = el.getBoundingClientRect();
    const width = Math.min(innerWidth, r.right) - Math.max(0, r.left);
    const height = Math.min(innerHeight, r.bottom) - Math.max(0, r.top);
    const visible = getComputedStyle(el).visibility === "visible" && width > 1 && height > 1;
    return visible === open;
  }, {selector, open});
}

async function checkWidth(page) {
  const overflow = await page.evaluate(() => ["html", "body", "#documents-page"]
    .filter(sel => document.querySelector(sel).scrollWidth > innerWidth + 1));
  assert.deepEqual(overflow, []);
}

async function jumpToHarvest(page) {
  await page.locator("#toc-list .toc-item", {hasText: "Harvest"}).click();
  await page.waitForFunction(() => {
    const reader = document.querySelector("#reader-scroll");
    const heading = document.querySelector("#markdown-view h2").getBoundingClientRect();
    const frame = reader.getBoundingClientRect();
    return reader.scrollTop > 0 && heading.top >= frame.top - 1 && heading.bottom <= frame.bottom;
  });
}

async function selectDaily(page) {
  await page.locator("#tree-search").fill("2026-04-08");
  assert.equal(await page.locator("#folder-tree .tree-file-row").count(), 1);
  await page.locator("#folder-tree .tree-file-row").click();
  await page.locator("#markdown-view h6", {hasText: "Planting"}).waitFor();
}

const options = {skip: !chromium && "Install Playwright to exercise the document viewer"};

test("desktop documents preserve language, outline, file history and daily reading modes", options, async t => {
  const browser = await chromium.launch({channel: process.env.REWIND_BROWSER || undefined});
  t.after(() => browser.close());
  const {page, errors} = await openDocuments(browser, 1440);
  await checkWidth(page);
  await panel(page, "#sidebar", true);
  await panel(page, "#toc-panel", true);
  await jumpToHarvest(page);
  await page.locator('#toc-list [aria-current="location"]', {hasText: "Harvest"}).waitFor();
  await page.click("#open-library");
  await page.click("#open-outline");
  await panel(page, "#sidebar", false);
  await panel(page, "#toc-panel", false);
  await page.click("#open-library");
  await page.click("#open-outline");
  await page.click("#collapse-all");
  await page.locator("#tree-search").fill("Orchard");
  assert.equal(await page.locator("#folder-tree .tree-file-row").count(), 1);
  await page.locator("#tree-search").clear();
  assert.equal(await page.locator("#folder-tree .tree-file-row").count(), 0);
  await page.click("#expand-all");
  assert.equal(await page.locator("#folder-tree .tree-file-row").count(), files.size);
  await page.click("#lang-toggle");
  assert.equal(await page.locator("html").getAttribute("lang"), "ko");
  assert.match(await page.locator("#doc-nav-current").innerText(), /문서/);
  assert.equal(new URL(await page.locator("#my-home").getAttribute("href"), origin).searchParams.get("lang"), "ko");
  await selectDaily(page);
  await page.click("#mode-chronological");
  assert.equal(await page.locator("#mode-chronological").getAttribute("aria-pressed"), "true");
  await page.click("#mode-raw");
  assert.equal(await page.locator("#raw-view").textContent(), files.get(daily));
  await panel(page, "#toc-panel", false);
  await page.click("#mode-rendered");
  await panel(page, "#toc-panel", true);
  await page.click("#history-back");
  await page.locator("#markdown-view h1", {hasText: "Field notes"}).waitFor();
  assert.ok(await page.locator("#mode-chronological").isHidden());
  await page.click("#history-forward");
  await page.locator("#markdown-view h6", {hasText: "Planting"}).waitFor();
  assert.deepEqual(errors, []);
});

test("narrow documents keep both drawers dismissible and return to the selected passage", options, async t => {
  const browser = await chromium.launch({channel: process.env.REWIND_BROWSER || undefined});
  t.after(() => browser.close());
  const {page, errors} = await openDocuments(browser, 390);
  await checkWidth(page);
  for (const [button, drawer] of [["#open-library", "#sidebar"], ["#open-outline", "#toc-panel"]]) {
    await panel(page, drawer, false);
    await page.click(button);
    await panel(page, drawer, true);
    await checkWidth(page);
    await page.keyboard.press("Escape");
    await panel(page, drawer, false);
    assert.ok(await page.locator(button).evaluate(el => document.activeElement === el));
  }
  await page.click("#open-library");
  await page.setViewportSize({width: 960, height: 800});
  await page.locator("#reader-shade").waitFor({state: "hidden"});
  await panel(page, "#sidebar", true);
  await panel(page, "#toc-panel", false);
  await page.setViewportSize({width: 320, height: 640});
  await panel(page, "#sidebar", false);
  await checkWidth(page);
  await page.click("#open-outline");
  await jumpToHarvest(page);
  await panel(page, "#toc-panel", false);
  await page.click("#open-library");
  await selectDaily(page);
  await panel(page, "#sidebar", false);
  await checkWidth(page);
  await page.click("#mode-raw");
  assert.ok(await page.locator("#raw-view").isVisible());
  await checkWidth(page);
  assert.deepEqual(errors, []);
});
