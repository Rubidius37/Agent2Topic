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
  }
  set innerHTML(value) {
    this.html = value;
    this.children = [];
  }
  addEventListener(name, callback) { this[name] = callback; }
  setAttribute(name, value) { this[name] = value; }
  appendChild(child) { this.children.push(child); }
  querySelectorAll() { return []; }
}

const nextFrame = () => new Promise(resolve => setImmediate(resolve));

async function viewer(content, entries = []) {
  const elements = {};
  const document = {
    documentElement: {},
    createElement: tag => new Element(tag),
    getElementById: id => (elements[id] = new Element(id)),
  };
  const file = "Daily_Logs/2026-01/2026-01-01.md";
  const fetch = async url => ({
    ok: true,
    json: async () => url === "/api/tree"
      ? { status: "ok", language: "en", review_entries: entries, default_file: file }
      : { status: "ok", path: file, content },
  });
  const js = fs.readFileSync(path.join(__dirname, "../scripts/viewer_ui/viewer.js"), "utf8");
  vm.runInNewContext(js, { document, fetch, window: new Element("window") });
  await nextFrame();
  return elements;
}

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
