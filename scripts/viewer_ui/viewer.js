(function () {
  "use strict";

  const SESSION_ID = "viewer_" + Math.random().toString(36).slice(2) + "_" + Date.now();
  const I18N = {
    ko: {
      title: "Agent2Topic 뷰어",
      searchPlaceholder: "파일 또는 주제 경로 검색...",
      expandAll: "모두 펼치기",
      collapseAll: "모두 접기",
      selectPrompt: "문서함에서 문서를 선택하세요.",
      emptyTree: "표시할 마크다운 파일이 없습니다.",
      statsReviews: "리뷰",
      statsSubjects: "주제 문서",
      statsLogs: "원본 일지",
      statsNeedsReview: "검토 필요",
      toggleReview: "검토할 기록만 표시하거나 전체 목록으로 돌아가기",
      missingFile: "파일 없음",
      reviewPlaceholder: "제목, 날짜, 경로 또는 ID로 검색...",
      tocTitle: "문서 내 목차",
      tocEmpty: "목차 없음",
      rendered: "본문",
      byTopic: "주제별",
      chronological: "시간순",
      loadError: "문서를 불러오지 못했습니다: ",
    },
    en: {
      title: "Agent2Topic Viewer",
      searchPlaceholder: "Filter files or topic paths...",
      expandAll: "Expand all",
      collapseAll: "Collapse all",
      selectPrompt: "Select a file from the library.",
      emptyTree: "No matching Markdown files found.",
      statsReviews: "Reviews",
      statsSubjects: "Subjects",
      statsLogs: "Daily Logs",
      statsNeedsReview: "Needs Review",
      toggleReview: "Toggle between entries needing review and all files",
      missingFile: "File unavailable",
      reviewPlaceholder: "Filter by title, date, path or ID...",
      tocTitle: "On This Page",
      tocEmpty: "No headings",
      rendered: "Rendered",
      byTopic: "By topic",
      chronological: "Chronological",
      loadError: "Could not load document: ",
    },
  };

  let state = {
    lang: "en",
    sections: [],
    reviewEntries: [],
    reviewOnly: false,
    release: null,
    currentPath: null,
    currentContent: "",
    viewMode: "rendered",
    searchQuery: "",
    collapsedPaths: new Set(),
    history: [],
    historyIndex: -1,
  };

  const els = {
    recaps: document.getElementById("my-recaps"),
    recapLabel: document.getElementById("recap-label"),
    appTitle: document.getElementById("app-title"),
    langToggle: document.getElementById("lang-toggle"),
    refreshTree: document.getElementById("refresh-tree"),
    statsBar: document.getElementById("stats-bar"),
    versionNotice: document.getElementById("version-notice"),
    treeSearch: document.getElementById("tree-search"),
    expandAll: document.getElementById("expand-all"),
    collapseAll: document.getElementById("collapse-all"),
    folderTree: document.getElementById("folder-tree"),
    historyBack: document.getElementById("history-back"),
    historyForward: document.getElementById("history-forward"),
    breadcrumb: document.getElementById("breadcrumb"),
    error: document.getElementById("reader-error"),
    modeRendered: document.getElementById("mode-rendered"),
    modeChronological: document.getElementById("mode-chronological"),
    modeRaw: document.getElementById("mode-raw"),
    markdownView: document.getElementById("markdown-view"),
    rawView: document.getElementById("raw-view"),
    readerScroll: document.getElementById("reader-scroll"),
    tocTitle: document.getElementById("toc-title"),
    tocList: document.getElementById("toc-list"),
  };

  const icon = createDashboardIcon(createProjectMarks().svg);
  const page = document.getElementById("documents-page");
  page.querySelectorAll("[data-icon]").forEach(i => icon(i, i.dataset.icon));
  const library = document.getElementById("sidebar");
  const outlinePanel = document.getElementById("toc-panel");
  const shade = document.getElementById("reader-shade");
  const panels = [
    { node: library, id: "library", compact: window.matchMedia?.("(max-width: 820px)") },
    { node: outlinePanel, id: "outline", compact: window.matchMedia?.("(max-width: 1110px)") },
  ];
  let drawer = null;

  function updatePanels() {
    for (const panel of panels) {
      const unavailable = panel.node === outlinePanel && state.viewMode === "raw";
      const open = !unavailable && (panel.compact?.matches ? drawer === panel : !panel.collapsed);
      panel.node.hidden = !open;
      panel.toggle.hidden = unavailable;
      panel.toggle.setAttribute("aria-expanded", String(open));
      panel.node.inert = !!drawer && drawer !== panel;
    }
    shade.hidden = !drawer;
    for (const node of page.querySelectorAll(".mast, .reader-toolbar, .reader-scroll")) {
      node.inert = !!drawer;
    }
  }

  function dismissDrawer() {
    if (!drawer) return;
    const { toggle } = drawer;
    drawer = null;
    updatePanels();
    toggle.focus({ preventScroll: true });
  }

  for (const panel of panels) {
    panel.toggle = document.getElementById("open-" + panel.id);
    panel.close = document.getElementById("close-" + panel.id);
    panel.toggle.addEventListener("click", () => {
      if (panel.compact?.matches) drawer = panel;
      else panel.collapsed = !panel.collapsed;
      updatePanels();
      if (drawer) panel.close.focus();
      queueTracking();
    });
    panel.close.addEventListener("click", dismissDrawer);
    panel.compact?.addEventListener("change", () => {
      dismissDrawer();
      updatePanels();
    });
  }
  shade.addEventListener("click", dismissDrawer);
  window.addEventListener("keydown", event => {
    if (event.key === "Escape") dismissDrawer();
  });
  updatePanels();

  function t(key) {
    return (I18N[state.lang] || I18N.en)[key] || key;
  }

  function toggleLanguage() {
    state.lang = state.lang === "ko" ? "en" : "ko";
    const params = new URLSearchParams(window.location.search);
    params.set("lang", state.lang);
    window.history.replaceState(null, "", window.location.pathname + "?" + params);
    applyLanguageUI();
    return state.lang;
  }

  function applyLanguageUI() {
    document.documentElement.lang = state.lang;
    const ko = state.lang === "ko";
    els.appTitle.textContent = ko ? "문서함" : "Library";
    document.getElementById("doc-nav-current").textContent = ko ? "문서" : "Documents";
    document.getElementById("doc-private").textContent = ko ? "비공개" : "Private";
    for (const panel of panels) {
      const title = panel.node === library ? els.appTitle.textContent : t("tocTitle");
      panel.toggle.title = title;
      panel.toggle.setAttribute("aria-label", title);
      panel.close.setAttribute("aria-label", ko ? title + " 닫기" : "Close " + title);
    }
    document.title = t("title");
    document.getElementById("my-home").href = localizedPath("/");
    els.recaps.href = localizedPath("/recap");
    els.langToggle.title = ko ? "영어로 보기" : "Switch to Korean";
    els.refreshTree.title = ko ? "폴더 목록 새로고침" : "Refresh folders";
    document.getElementById("history-back").title = ko ? "뒤로" : "Back";
    document.getElementById("history-forward").title = ko ? "앞으로" : "Forward";
    document.getElementById("folder-tree").setAttribute("aria-label", ko ? "작업 공간 파일" : "Workspace files");
    els.tocList.setAttribute("aria-label", t("tocTitle"));
    els.langToggle.setAttribute("aria-label", els.langToggle.title);
    els.recapLabel.textContent = ko ? "내 결산" : "My recaps";
    document.getElementById("my-home").textContent = ko ? "대시보드" : "Dashboard";
    for (const button of [els.refreshTree, els.historyBack, els.historyForward]) {
      button.setAttribute("aria-label", button.title);
    }
    renderVersionNotice();
    els.langToggle.textContent = state.lang === "ko" ? "EN" : "한글";
    els.expandAll.textContent = t("expandAll");
    els.collapseAll.textContent = t("collapseAll");
    els.tocTitle.textContent = t("tocTitle");
    updateModeButtons();
    localizeDetails();
    if (!state.currentPath) {
      els.breadcrumb.textContent = t("selectPrompt");
    }
    renderStats();
    renderTree();
  }

  function localizeDetails() {
    for (const label of els.markdownView.querySelectorAll(".entry-meta summary span")) {
      label.textContent = state.lang === "ko" ? "기록 정보" : "Record details";
    }
  }

  function renderStats() {
    els.statsBar.innerHTML = "";
    const counts = {};
    for (const sec of state.sections) {
      counts[sec.id] = sec.count || 0;
    }
    const pills = [
      { text: `${t("statsReviews")} ${counts.Topic_Reviews || 0}`, warn: false },
      { text: `${t("statsSubjects")} ${counts.Subject || 0}`, warn: false },
      { text: `${t("statsLogs")} ${counts.Daily_Logs || 0}`, warn: false },
    ];
    const needsReview = state.reviewEntries.length;
    if (needsReview > 0) {
      pills.push({ text: `${t("statsNeedsReview")} ${needsReview}`, warn: true });
    }
    for (const item of pills) {
      const pill = document.createElement(item.warn ? "button" : "span");
      pill.className = "stat-pill" + (item.warn ? " warn" : "");
      pill.textContent = item.text;
      if (item.warn) {
        pill.type = "button";
        pill.title = t("toggleReview");
        pill.setAttribute("aria-controls", "folder-tree");
        pill.setAttribute("aria-pressed", String(state.reviewOnly));
        pill.addEventListener("click", () => {
          state.reviewOnly = !state.reviewOnly;
          pill.setAttribute("aria-pressed", String(state.reviewOnly));
          state.searchQuery = "";
          els.treeSearch.value = "";
          renderTree();
        });
      }
      els.statsBar.appendChild(pill);
    }
  }

  function filterNodes(nodes, query) {
    if (!query) return nodes;
    const q = query.toLowerCase();
    const out = [];
    for (const node of nodes) {
      if (node.type === "file") {
        if (node.name.toLowerCase().includes(q) || node.path.toLowerCase().includes(q)) {
          out.push(node);
        }
      } else if (node.type === "folder") {
        const filteredChildren = filterNodes(node.children || [], query);
        if (filteredChildren.length > 0 || node.name.toLowerCase().includes(q)) {
          out.push(Object.assign({}, node, { children: filteredChildren }));
        }
      }
    }
    return out;
  }

  function treeButton(cls, symbol, label, count, key) {
    const row = document.createElement("button");
    row.className = cls;
    row.title = label;
    icon(row, symbol);
    const name = document.createElement("span");
    name.className = "tree-label";
    name.textContent = label;
    row.appendChild(name);
    if (key) {
      const badge = document.createElement("span");
      badge.className = "tree-count";
      badge.textContent = count;
      row.appendChild(badge);
      icon(row, "right");
      row.setAttribute("aria-expanded", String(!isCollapsed(key)));
      row.addEventListener("click", () => {
        const collapsed = currentFolds();
        if (collapsed.has(key)) collapsed.delete(key);
        else collapsed.add(key);
        renderTree(key);
      });
      row.dataset.key = key;
    }
    return row;
  }

  // Searching opens matching branches without changing the user's normal tree.
  const searchFolds = new Set();
  const currentFolds = () => state.searchQuery ? searchFolds : state.collapsedPaths;
  const isCollapsed = key => currentFolds().has(key);

  function renderNodeList(nodes, container) {
    for (const node of nodes) {
      if (node.type === "folder") {
        container.appendChild(treeButton("tree-folder-row", "folder", node.name, node.count, node.path));
        if (!isCollapsed(node.path) && node.children?.length) {
          const childWrap = document.createElement("div");
          childWrap.className = "tree-children";
          renderNodeList(node.children, childWrap);
          container.appendChild(childWrap);
        }
      } else if (node.type === "file") {
        const row = treeButton("tree-file-row", "file", node.name.replace(/\.md$/i, ""));
        if (state.currentPath === node.path) {
          row.classList.add("active");
          row.setAttribute("aria-current", "page");
        }
        row.title = node.path;
        row.addEventListener("click", () => openFile(node.path, true));
        container.appendChild(row);
      }
    }
  }

  function renderTree(focusKey) {
    els.folderTree.innerHTML = "";
    els.treeSearch.placeholder = t(state.reviewOnly ? "reviewPlaceholder" : "searchPlaceholder");
    els.treeSearch.setAttribute("aria-label", els.treeSearch.placeholder);
    els.expandAll.parentElement.hidden = state.reviewOnly;
    let totalRendered = 0;

    if (state.reviewOnly) {
      const query = state.searchQuery.toLowerCase();
      for (const entry of state.reviewEntries) {
        const fields = [entry.title, entry.path, entry.source_id, entry.date];
        if (!fields.some(value => value && value.toLowerCase().includes(query))) continue;
        const row = document.createElement("button");
        row.type = "button";
        row.className = "tree-file-row review-entry";
        row.disabled = !entry.path;
        row.textContent = entry.title;
        row.title = entry.path || t("missingFile");
        const detail = document.createElement("small");
        const date = entry.date === "0000-00-00" ? "" : entry.date;
        detail.textContent = [date, entry.source_id, entry.path ? "" : t("missingFile")]
          .filter(Boolean).join(" · ");
        row.appendChild(detail);
        if (entry.path) {
          row.classList.toggle("active", state.currentPath === entry.path);
          row.addEventListener("click", () => openFile(entry.path, true));
        }
        els.folderTree.appendChild(row);
        totalRendered++;
      }
    } else {
      totalRendered = renderSections();
    }

    if (focusKey) {
      const rows = els.folderTree.querySelectorAll("[data-key]");
      Array.from(rows).find(row => row.dataset.key === focusKey)?.focus({ preventScroll: true });
    }
    if (totalRendered === 0) {
      const empty = document.createElement("div");
      empty.className = "empty-notice";
      empty.textContent = t("emptyTree");
      els.folderTree.appendChild(empty);
    }
  }

  function renderSections() {
    let totalRendered = 0;
    for (const sec of state.sections) {
      const filteredChildren = filterNodes(sec.children || [], state.searchQuery);
      if (state.searchQuery && filteredChildren.length === 0) continue;

      const secDiv = document.createElement("div");
      secDiv.className = "tree-section";

      const key = "sec:" + sec.id;
      const label = state.lang === "ko" ? sec.label_ko : sec.label_en;
      const symbol = { Subject: "book", Daily_Logs: "calendar", Topic_Reviews: "tiles" }[sec.id];
      secDiv.appendChild(treeButton("tree-section-header", symbol || "folder", label, sec.count, key));

      if (!isCollapsed(key) && filteredChildren.length > 0) {
        const childrenContainer = document.createElement("div");
        childrenContainer.className = "tree-children";
        renderNodeList(filteredChildren, childrenContainer);
        secDiv.appendChild(childrenContainer);
      }
      els.folderTree.appendChild(secDiv);
      totalRendered += filteredChildren.length;
    }

    return totalRendered;
  }

  function collectAllFolderPaths(nodes, out) {
    for (const n of nodes) {
      if (n.type === "folder") {
        out.push(n.path);
        collectAllFolderPaths(n.children || [], out);
      }
    }
  }

  function escapeHtml(str) {
    return String(str || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function normalizePosixPath(pathStr) {
    const parts = String(pathStr || "").replace(/\\/g, "/").split("/");
    const stack = [];
    for (const part of parts) {
      if (!part || part === ".") continue;
      if (part === "..") {
        stack.pop();
      } else {
        stack.push(part);
      }
    }
    return stack.join("/");
  }

  function resolveRelativeTarget(currentFilePath, rawTarget) {
    let target = String(rawTarget || "").trim();
    if (target.startsWith("<") && target.endsWith(">")) {
      target = target.slice(1, -1).trim();
    }
    const spaceQuote = target.match(/\s+["'(]/);
    if (spaceQuote) {
      target = target.slice(0, spaceQuote.index).trim();
    }
    const hashIdx = target.indexOf("#");
    const hash = hashIdx >= 0 ? target.slice(hashIdx) : "";
    const pathPart = hashIdx >= 0 ? target.slice(0, hashIdx) : target;

    if (!pathPart || /^[a-zA-Z][a-zA-Z0-9+.-]*:/.test(pathPart)) {
      return { external: true, url: target };
    }

    let decoded = pathPart;
    try {
      decoded = decodeURIComponent(pathPart);
    } catch (_e) {}

    const baseDir = currentFilePath.includes("/")
      ? currentFilePath.slice(0, currentFilePath.lastIndexOf("/"))
      : "";
    const joined = decoded.startsWith("/")
      ? normalizePosixPath(decoded.slice(1))
      : normalizePosixPath((baseDir ? baseDir + "/" : "") + decoded);

    return {
      external: false,
      path: joined,
      hash: hash,
      isDirectory: decoded.endsWith("/"),
      isMarkdown: /\.md$/i.test(joined),
    };
  }

  function renderInline(text, currentFilePath) {
    const codeTokens = [];
    let working = String(text || "").replace(/`([^`]+)`/g, (_m, code) => {
      const id = `\x00CODE${codeTokens.length}\x00`;
      codeTokens.push(`<code>${escapeHtml(code)}</code>`);
      return id;
    });

    working = escapeHtml(working);

    working = working.replace(/!\[\[([^\]]+)\]\]/g, (_m, inner) => {
      const parts = inner.split("|");
      const rawPath = parts[0].trim().replace(/\\/g, "/");
      const alt = (parts[1] || rawPath).trim();
      // Unqualified wiki images live in the vault's attachments folder.
      let target = rawPath;
      if (!rawPath.includes("/")) target = "/attachments/" + rawPath;
      else if (rawPath.startsWith("attachments/")) target = "/" + rawPath;
      const resolved = resolveRelativeTarget(currentFilePath, target);
      const src = resolved.external ? resolved.url : "/workspace/" + encodeURI(resolved.path);
      return `<img src="${escapeHtml(src)}" alt="${escapeHtml(alt)}">`;
    });

    working = working.replace(/!\[([^\]]*)\]\(([^)]+)\)/g, (_m, alt, rawUrl) => {
      const resolved = resolveRelativeTarget(currentFilePath, rawUrl);
      const src = resolved.external ? resolved.url : "/workspace/" + encodeURI(resolved.path);
      return `<img src="${escapeHtml(src)}" alt="${escapeHtml(alt)}">`;
    });

    working = working.replace(/\[((?:\\.|[^\]])*)\]\(([^)]+)\)/g, (_m, label, rawUrl) => {
      const cleanLabel = label.replace(/\\([\[\]\\])/g, "$1");
      const resolved = resolveRelativeTarget(currentFilePath, rawUrl);
      if (resolved.external) {
        if (!/^(?:https?:|mailto:|#)/i.test(resolved.url)) return cleanLabel;
        return `<a href="${escapeHtml(resolved.url)}" target="_blank" rel="noopener noreferrer">${cleanLabel}</a>`;
      }
      if (resolved.isMarkdown) {
        return `<a href="#" data-md-path="${escapeHtml(resolved.path)}">${cleanLabel}</a>`;
      }
      if (resolved.isDirectory) {
        return `<a href="#" data-folder-path="${escapeHtml(resolved.path)}">${cleanLabel}</a>`;
      }
      return `<a href="/workspace/${encodeURI(resolved.path)}" target="_blank">${cleanLabel}</a>`;
    });

    working = working.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
    working = working.replace(/\*([^*]+)\*/g, "<em>$1</em>");

    working = working.replace(/\x00CODE(\d+)\x00/g, (_m, idx) => codeTokens[Number(idx)] || "");
    return working;
  }

  function splitTableCells(line) {
    let trimmed = line.trim();
    if (trimmed.startsWith("|")) trimmed = trimmed.slice(1);
    if (trimmed.endsWith("|")) trimmed = trimmed.slice(0, -1);
    return trimmed.split("|").map((c) => c.trim());
  }

  function isTableDividerLine(line) {
    const tLine = line.trim();
    if (!tLine.startsWith("|")) return false;
    const cells = splitTableCells(tLine);
    return cells.length > 0 && cells.every((c) => /^:?-{3,}:?$/.test(c));
  }

  // Keep the generated provenance accessible without filling the first screen
  // with paths. Leave ordinary prose and the raw Markdown untouched.
  const ENTRY_FIELD = /^<strong>(Kind|Files|Commit|Agent|Session|State|Supersedes)<\/strong>:/;
  const REVIEW_FIELD = /^<strong>(Category|Period|기록 기간|Entries)<\/strong>:/;

  function renderParagraph(lines, path) {
    const body = lines.join("<br>");
    if (path?.startsWith("Topic_Reviews/") && lines.every(line => REVIEW_FIELD.test(line))) {
      return `<p class="entry-meta">${body}</p>`;
    }
    const provenance = path?.startsWith("Subject/") && lines[0].startsWith("<strong>Date/Log</strong>:")
      && lines.every(line => /^<strong>[^<]+<\/strong>:/.test(line));
    const details = lines.every(line => ENTRY_FIELD.test(line)) && /<strong>(Files|Commit|Session)<\/strong>:/.test(body);
    if (provenance || details) {
      const kind = lines[0].match(/^<strong>Kind<\/strong>: ([a-z][a-z0-9_-]{0,30})$/);
      const label = state.lang === "ko" ? "기록 정보" : "Record details";
      const badge = kind ? `<b>${kind[1]}</b>` : "";
      return `<details class="entry-meta"><summary>${badge}<span>${label}</span></summary><p>${body}</p></details>`;
    }
    return `<p>${body}</p>`;
  }

  const LIST_ITEM = /^([ \t]*)([-*+]|\d+\.)\s+(.*)$/;

  function renderList(lines, start, currentFilePath) {
    // Keep the parent item open until all of its child lists are closed.
    const stack = [];
    const html = [];
    let i = start;
    while (i < lines.length) {
      const item = lines[i].match(LIST_ITEM);
      if (!item) break;
      const indent = item[1].replace(/\t/g, "    ").length;
      const tag = item[2].endsWith(".") ? "ol" : "ul";
      while (stack.length) {
        const top = stack[stack.length - 1];
        if (top.indent < indent || (top.indent === indent && top.tag === tag)) break;
        html.push(`</li></${stack.pop().tag}>`);
      }
      if (stack.length && stack[stack.length - 1].indent === indent) {
        html.push("</li>");
      } else {
        stack.push({ indent, tag });
        html.push(`<${tag}>`);
      }
      html.push("<li>", renderInline(item[3], currentFilePath));
      i++;
      while (i < lines.length && !lines[i].trim()) i++;
    }
    while (stack.length) html.push(`</li></${stack.pop().tag}>`);
    return { html: html.join(""), next: i };
  }

  // Each parent owns its own index. A returning topic reuses its original
  // position, while every H6 entry keeps its own title, body and anchor.
  function renderMarkdownToHtml(markdown, currentFilePath, groupTopics, outline, chronological = false) {
    const orders = new Map();
    if (chronological) {
      // Match the marker immediately below its entry, never an example in the body.
      const source = markdown.replace(/\r\n/g, "\n").split("\n");
      source.forEach((line, index) => {
        const marker = line.match(/^<!-- a2t-([1-9]\d{0,14})-source-id: [a-f0-9]{8,64} -->$/i);
        if (marker && index) orders.set(index - 1, Number(marker[1]));
      });
    }
    const cleaned = String(markdown || "").replace(/<!--[\s\S]*?-->/g, comment => comment.replace(/[^\n]/g, ""));
    const lines = cleaned.replace(/\r\n/g, "\n").split("\n");
    const root = { level: 0, children: [], topics: new Map() };
    const stack = [root];
    const timeline = [];
    let html = root.children;
    let i = 0;

    while (i < lines.length) {
      const line = lines[i];
      const trimmed = line.trim();

      if (!trimmed) {
        i++;
        continue;
      }

      const fenceMatch = trimmed.match(/^(```+|~~~+)(.*)$/);
      if (fenceMatch) {
        const fence = fenceMatch[1];
        const codeLines = [];
        i++;
        while (i < lines.length && !lines[i].trim().startsWith(fence)) {
          codeLines.push(lines[i]);
          i++;
        }
        if (i < lines.length) i++;
        html.push(`<pre><code>${escapeHtml(codeLines.join("\n"))}</code></pre>`);
        continue;
      }

      const headingMatch = line.match(/^\s{0,3}(#{1,6})\s+(.*)$/);
      if (headingMatch) {
        const level = headingMatch[1].length;
        const rawTitle = headingMatch[2].trim();
        while (stack.at(-1).level >= level) stack.pop();
        const parent = stack.at(-1);
        const key = level + ":" + rawTitle.normalize("NFC").replace(/\s+/g, " ").toLowerCase();
        const shared = groupTopics && level < 6;
        let section = shared && parent.topics.get(key);
        if (!section) {
          section = { level, rawTitle, children: [], topics: new Map() };
          if (level === 6 && orders.has(i)) {
            timeline.push({ order: orders.get(i), path: stack.slice(1), section });
            for (const ancestor of stack) ancestor.hasMovedEntry = true;
          } else {
            parent.children.push(section);
          }
          if (shared) parent.topics.set(key, section);
        }
        stack.push(section);
        html = section.children;
        i++;
        continue;
      }

      if (/^(\*{3,}|-{3,}|_{3,})$/.test(trimmed)) {
        html.push("<hr>");
        i++;
        continue;
      }

      if (trimmed.startsWith("|") && i + 1 < lines.length && isTableDividerLine(lines[i + 1])) {
        const headers = splitTableCells(lines[i]);
        i += 2;
        const rows = [];
        while (i < lines.length && lines[i].trim().startsWith("|")) {
          rows.push(splitTableCells(lines[i]));
          i++;
        }
        let tableHtml = "<table><thead><tr>";
        for (const h of headers) {
          tableHtml += `<th>${renderInline(h, currentFilePath)}</th>`;
        }
        tableHtml += "</tr></thead><tbody>";
        for (const r of rows) {
          tableHtml += "<tr>";
          for (let c = 0; c < headers.length; c++) {
            tableHtml += `<td>${renderInline(r[c] || "", currentFilePath)}</td>`;
          }
          tableHtml += "</tr>";
        }
        tableHtml += "</tbody></table>";
        html.push(tableHtml);
        continue;
      }

      if (trimmed.startsWith(">")) {
        const quoteLines = [];
        while (i < lines.length && lines[i].trim().startsWith(">")) {
          quoteLines.push(lines[i].replace(/^\s*>\s?/, ""));
          i++;
        }
        html.push(`<blockquote>${renderMarkdownToHtml(quoteLines.join("\n"), currentFilePath)}</blockquote>`);
        continue;
      }

      if (LIST_ITEM.test(line)) {
        const list = renderList(lines, i, currentFilePath);
        html.push(list.html);
        i = list.next;
        continue;
      }

      const paraLines = [];
      while (
        i < lines.length &&
        lines[i].trim() &&
        !lines[i].trim().startsWith("```") &&
        !lines[i].trim().startsWith("~~~") &&
        !lines[i].trim().startsWith(">") &&
        !/^\s{0,3}#{1,6}\s+/.test(lines[i]) &&
        !/^(\*{3,}|-{3,}|_{3,})$/.test(lines[i].trim()) &&
        !LIST_ITEM.test(lines[i]) &&
        !(lines[i].trim().startsWith("|") && i + 1 < lines.length && isTableDividerLine(lines[i + 1]))
      ) {
        paraLines.push(renderInline(lines[i], currentFilePath));
        i++;
      }
      html.push(renderParagraph(paraLines, currentFilePath));
    }

    if (timeline.length) {
      // Leave legacy entries in file order, then replay newer entries in write order.
      function prune(section) {
        section.children = section.children.filter(child => {
          if (!child.hasMovedEntry) return true;
          prune(child);
          return child.children.length > 0;
        });
      }
      prune(root);
      const active = [root];
      for (const entry of timeline.sort((a, b) => a.order - b.order)) {
        let common = 0;
        while (common < entry.path.length && active[common + 1]?.original === entry.path[common]) common++;
        // Returning to a parent must also close the last displayed child.
        if (common === entry.path.length && common + 1 < active.length && common) common--;
        active.length = common + 1;
        for (const original of entry.path.slice(common)) {
          const section = { original, level: original.level, rawTitle: original.rawTitle, children: [] };
          active.at(-1).children.push(section);
          active.push(section);
        }
        active.at(-1).children.push(entry.section);
      }
    }

    // Emit the article and its outline in the same order. Quoted Markdown
    // has no outline, so its headings never compete for document anchors.
    function emit(children, depth) {
      // Show a parent's own entries before its subtopics. Otherwise an H6
      // returning to the parent would appear under the last child heading.
      const ordered = groupTopics
        ? [...children.filter(item => !item.level || item.level === 6),
           ...children.filter(item => item.level && item.level < 6)]
        : children;
      return ordered.map(child => {
        if (typeof child === "string") return child;
        const { level, rawTitle } = child;
        const id = outline ? `heading-${outline.length + 1}` : "";
        if (outline) outline.push({ id, level, depth, rawTitle });
        const anchor = id ? ` id="${id}"` : "";
        const content = renderInline(rawTitle, currentFilePath)
          .replace(/^(\d{4}-\d{2}-\d{2})(?= · )/, '<time>$1</time>');
        const heading = `<h${level}${anchor}>${content}</h${level}>`;
        return child.children.length ? heading + "\n" + emit(child.children, depth + 1) : heading;
      }).join("\n");
    }
    return emit(root.children, 0);
  }

  let activeLink;
  let outlineItems = [];
  let tracking = false;

  function trackHeading() {
    tracking = false;
    if (!outlineItems.length || page.hidden || outlinePanel.hidden) return;
    const top = els.readerScroll.getBoundingClientRect().top + 32;
    let low = 0, high = outlineItems.length;
    while (low + 1 < high) {
      const mid = Math.floor((low + high) / 2);
      if (outlineItems[mid].heading.getBoundingClientRect().top > top) high = mid;
      else low = mid;
    }
    const current = outlineItems[low];
    if (activeLink === current.link) return;
    activeLink?.removeAttribute("aria-current");
    activeLink = current.link;
    activeLink.setAttribute("aria-current", "location");
    const list = els.tocList.getBoundingClientRect();
    const link = activeLink.getBoundingClientRect();
    if (link.top < list.top || link.bottom > list.bottom) {
      els.tocList.scrollTop += link.top - list.top - list.height / 3;
    }
  }

  function queueTracking() {
    if (tracking) return;
    tracking = true;
    window.requestAnimationFrame?.(trackHeading);
  }
  els.readerScroll.addEventListener("scroll", queueTracking);
  window.addEventListener("resize", queueTracking);
  els.markdownView.addEventListener("toggle", queueTracking, true);

  function renderToc(headings) {
    activeLink = null;
    outlineItems = [];
    els.tocList.scrollTop = 0;
    els.tocList.innerHTML = "";
    if (headings.length === 0) {
      const empty = document.createElement("div");
      empty.className = "toc-item";
      empty.textContent = t("tocEmpty");
      els.tocList.appendChild(empty);
      return;
    }
    for (const { id, level, depth, rawTitle } of headings) {
      const a = document.createElement("a");
      a.href = "#" + id;
      a.className = `toc-item toc-level-${level} toc-depth-${depth}`;
      const date = rawTitle.match(/^(\d{4}-\d{2}-\d{2}) · (.+)$/);
      if (date) {
        const time = document.createElement("time");
        time.textContent = date[1];
        a.append(time, date[2]);
      } else {
        a.textContent = rawTitle;
      }
      a.title = rawTitle;
      const heading = els.markdownView.querySelector("#" + id);
      outlineItems.push({ link: a, heading });
      a.addEventListener("click", (e) => {
        e.preventDefault();
        dismissDrawer();
        const reduced = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
        heading.scrollIntoView({ behavior: reduced ? "instant" : "smooth", block: "start" });
      });
      els.tocList.appendChild(a);
    }
  }

  function updateHistoryButtons() {
    els.historyBack.disabled = state.historyIndex <= 0;
    els.historyForward.disabled = state.historyIndex >= state.history.length - 1;
  }

  function isDailyLog() {
    return state.currentPath?.startsWith("Daily_Logs/");
  }

  function updateModeButtons() {
    els.modeRendered.textContent = t(isDailyLog() ? "byTopic" : "rendered");
    els.modeChronological.hidden = !isDailyLog();
    els.modeChronological.textContent = t("chronological");
    const active = !isDailyLog() && state.viewMode === "chronological" ? "rendered" : state.viewMode;
    for (const [button, mode] of [[els.modeRendered, "rendered"],
      [els.modeChronological, "chronological"], [els.modeRaw, "raw"]]) {
      button.classList.toggle("active", mode === active);
      button.setAttribute("aria-pressed", String(mode === active));
    }
  }

  function setViewMode(mode) {
    state.viewMode = mode;
    updateModeButtons();
    els.markdownView.hidden = mode === "raw";
    els.rawView.hidden = mode !== "raw";
    els.readerScroll.scrollTop = 0;
    updatePanels();
    if (mode === "raw") return;
    const outline = [];
    const grouped = isDailyLog() && mode === "rendered";
    els.markdownView.innerHTML = renderMarkdownToHtml(
      state.currentContent, state.currentPath, grouped, outline, isDailyLog() && mode === "chronological"
    );
    renderToc(outline);
    queueTracking();
  }

  let homeRows = [];
  const recaps = createRecap({
    rows: () => homeRows,
    grouping: () => state.grouping,
    saveGroups: async (draft) => {
      const response = await fetch("/api/groups", {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-A2T-Dashboard": "groups" },
        body: JSON.stringify({ ...draft, visibility: visibilityRevision }),
      });
      if (!response.ok) throw new Error(String(response.status));
      const result = await response.json();
      if (disconnected || result.visibility !== visibilityRevision) {
        discardPrivateView();
        throw new Error("409");
      }
      state.grouping = result.grouping;
    },
    markdown: (text, path) => renderMarkdownToHtml(text, path, false, []),
    refresh: () => loadTree(true),
    documents() {
      document.getElementById("documents-page").hidden = false;
      if (window.history) window.history.replaceState(null, "", localizedPath("/documents"));
      document.title = t("title");
      if (!state.currentPath && state.defaultFile) return openFile(state.defaultFile, true);
      queueTracking();
      els.readerScroll.focus();
    },
    language: toggleLanguage,
    check(data) {
      if (disconnected || data.visibility !== visibilityRevision) {
        discardPrivateView();
        return false;
      }
      return true;
    },
  });
  let readerRequest = 0;
  document.getElementById("source-body").addEventListener("click", (e) => {
    const path = e.target.closest("a")?.getAttribute("data-md-path");
    if (!path) return;
    e.preventDefault();
    recaps.clear();
    document.getElementById("documents-page").hidden = false;
    window.history.replaceState(null, "", localizedPath("/documents"));
    openFile(path, true);
  });

  function remember(path, pushHistory) {
    if (pushHistory && state.history[state.historyIndex] !== path) {
      state.history = state.history.slice(0, state.historyIndex + 1);
      state.historyIndex = state.history.push(path) - 1;
    }
    updateHistoryButtons();
  }

  for (const link of [els.recaps, document.getElementById("my-home")]) {
    link.addEventListener("click", event => {
      if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
      event.preventDefault();
      readerRequest++;
      return link === els.recaps ? recaps.open(state.lang) : recaps.home(state.lang);
    });
  }

  async function openFile(relPath, pushHistory) {
    const request = ++readerRequest;
    els.error.hidden = true;
    try {
      const res = await fetch("/api/file?path=" + encodeURIComponent(relPath));
      const data = await res.json();
      if (readerRequest !== request) return;
      if (!res.ok || data.status !== "ok") {
        throw new Error(data.message || "HTTP " + res.status);
      }
      state.currentPath = data.path;
      state.currentContent = data.content;
      dismissDrawer();
      const parts = data.path.split("/");
      const name = document.createElement("strong");
      name.textContent = parts.pop();
      const directory = document.createElement("span");
      directory.textContent = parts.length ? parts.join(" / ") + " /" : "";
      els.breadcrumb.title = data.path;
      els.breadcrumb.replaceChildren(directory, name);
      const folders = currentFolds();
      folders.delete("sec:" + parts[0]);
      while (parts.length) {
        folders.delete(parts.join("/"));
        parts.pop();
      }
      els.rawView.textContent = data.content;
      setViewMode(state.viewMode);

      remember(data.path, pushHistory);
      renderTree();
      els.folderTree.querySelector(".active")?.scrollIntoView({ block: "nearest" });
    } catch (err) {
      if (readerRequest !== request) return;
      dismissDrawer();
      els.error.textContent = t("loadError") + err.message;
      els.error.hidden = false;
      els.readerScroll.scrollTop = 0;
    }
  }

  function renderVersionNotice() {
    const { latest, managed } = state.release || {};
    if (!/^\d+\.\d+\.\d+$/.test(latest)) return;
    const ko = state.lang === "ko";
    const hint = managed ? "a2t upgrade --dry-run" :
      (ko ? "기존 설치 방법으로 업데이트하세요." : "Use your original installer.");
    els.versionNotice.textContent = (ko ? "새 버전 " : "Update available ") + "v" + latest + " · " + hint;
    els.versionNotice.hidden = false;
  }


  let visibilityRevision;
  let disconnected = false;

  function discardPrivateView() {
    disconnected = true;
    homeRows = [];
    recaps.clear();
    document.body.replaceChildren();
    window.location.reload();
  }

  async function checkVisibility() {
    if (visibilityRevision === undefined) return;
    try {
      const res = await fetch("/api/visibility", { cache: "no-store" });
      if (!res.ok) throw new Error("Viewer unavailable");
      if (disconnected || (await res.json()).visibility !== visibilityRevision) discardPrivateView();
    } catch {
      disconnected = true;
      recaps.clear();
      document.body.replaceChildren();
    }
  }

  async function loadTree(selectDefault) {
    const res = await fetch("/api/tree");
    const data = await res.json();
    if (!res.ok) {
      visibilityRevision = null;
      disconnected = true;
      document.body.replaceChildren();
      return;
    }
    if (res.ok && data.status === "ok") {
      if (visibilityRevision !== undefined && visibilityRevision !== data.visibility) {
        discardPrivateView();
        return;
      }
      visibilityRevision = data.visibility;
      if (selectDefault) state.lang = dashboardLanguage(data);
      state.sections = data.sections || [];
      homeRows = data.home || [];
      state.grouping = data.grouping;
      if (state.defaultFile === undefined) {
        for (const section of state.sections) {
          const paths = [];
          collectAllFolderPaths(section.children || [], paths);
          for (const path of paths) state.collapsedPaths.add(path);
        }
      }
      state.defaultFile = data.default_file;
      state.reviewEntries = data.review_entries || [];
      if (!state.reviewEntries.length) state.reviewOnly = false;
      applyLanguageUI();
      if (selectDefault && window.location.pathname === "/recap") {
        await recaps.open(state.lang, window.location.search);
      } else if (selectDefault && window.location.pathname !== "/documents" && (homeRows.length || !data.default_file)) {
        recaps.home(state.lang);
      } else if (selectDefault) {
        document.getElementById("documents-page").hidden = false;
        if (!state.currentPath && data.default_file) await openFile(data.default_file, true);
      }
    }
  }

  function setupSessionLifecycle() {
    fetch("/api/session/open", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ session_id: SESSION_ID }),
    }).catch(() => {});

    try {
      const es = new EventSource("/api/session/watch?session_id=" + encodeURIComponent(SESSION_ID));
      window.addEventListener("beforeunload", () => es.close());
    } catch (_e) {}

    window.addEventListener("pagehide", () => {
      const payload = JSON.stringify({ session_id: SESSION_ID });
      if (navigator.sendBeacon) {
        const blob = new Blob([payload], { type: "application/json" });
        navigator.sendBeacon("/api/session/close", blob);
      }
    });
  }

  els.langToggle.addEventListener("click", toggleLanguage);

  els.refreshTree.addEventListener("click", () => loadTree(false));

  els.treeSearch.addEventListener("input", (e) => {
    searchFolds.clear();
    state.searchQuery = e.target.value.trim();
    renderTree();
  });

  els.expandAll.addEventListener("click", () => {
    currentFolds().clear();
    renderTree();
  });

  els.collapseAll.addEventListener("click", () => {
    for (const sec of state.sections) {
      const paths = [];
      collectAllFolderPaths(sec.children || [], paths);
      currentFolds().add("sec:" + sec.id);
      for (const p of paths) currentFolds().add(p);
    }
    renderTree();
  });

  els.historyBack.addEventListener("click", () => {
    if (state.historyIndex > 0) {
      state.historyIndex--;
      return openFile(state.history[state.historyIndex], false);
    }
  });

  els.historyForward.addEventListener("click", () => {
    if (state.historyIndex < state.history.length - 1) {
      state.historyIndex++;
      return openFile(state.history[state.historyIndex], false);
    }
  });

  els.modeRendered.addEventListener("click", () => setViewMode("rendered"));
  els.modeChronological.addEventListener("click", () => setViewMode("chronological"));
  els.modeRaw.addEventListener("click", () => setViewMode("raw"));

  els.markdownView.addEventListener("click", (e) => {
    const link = e.target.closest("a");
    if (!link) return;
    const mdPath = link.getAttribute("data-md-path");
    if (mdPath) {
      e.preventDefault();
      openFile(mdPath, true);
      return;
    }
    const folderPath = link.getAttribute("data-folder-path");
    if (folderPath) {
      e.preventDefault();
      state.reviewOnly = false;
      renderStats();
      searchFolds.clear();
      state.searchQuery = folderPath;
      els.treeSearch.value = folderPath;
      renderTree();
      if (library.hidden) panels[0].toggle.click();
    }
  });

  setupSessionLifecycle();
  loadTree(true);
  window.setInterval?.(checkVisibility, 2000);
  window.addEventListener("focus", checkVisibility);
  window.addEventListener("pageshow", e => { if (e.persisted) discardPrivateView(); });
  fetch("/api/version").then(res => res.ok ? res.json() : null).then(data => {
    state.release = data;
    renderVersionNotice();
  }).catch(() => {}); // An offline check must never block the local reader.
})();
