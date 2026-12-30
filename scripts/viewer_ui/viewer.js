(function () {
  "use strict";

  const SESSION_ID = "viewer_" + Math.random().toString(36).slice(2) + "_" + Date.now();
  const I18N = {
    ko: {
      title: "Agent2Topic 뷰어",
      searchPlaceholder: "파일 또는 주제 경로 검색...",
      expandAll: "모두 펼치기",
      collapseAll: "모두 접기",
      selectPrompt: "좌측 트리에서 문서를 선택하세요.",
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
      selectPrompt: "Select a document from the left folder tree.",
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
    lang: "ko",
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
    sidebar: document.getElementById("sidebar"),
    toolbar: document.getElementById("reader-toolbar"),
    filesMenu: document.getElementById("toggle-files"),
    projectsMenu: document.getElementById("toggle-projects"),
    recapLabel: document.getElementById("recap-label"),
    viewModes: document.getElementById("view-modes"),
    monthlyControls: document.getElementById("monthly-controls"),
    monthlyPrivate: document.getElementById("monthly-private"),
    distribution: document.getElementById("monthly-distribution"),
    monthly: document.getElementById("monthly"),
    monthlyHeading: document.getElementById("monthly-heading"),
    closeMonthly: document.getElementById("close-monthly"),
    period: document.getElementById("monthly-period"),
    savedMonths: document.getElementById("monthly-saved"),
    project: document.getElementById("monthly-project"),
    report: document.getElementById("monthly-content"),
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
    modeRendered: document.getElementById("mode-rendered"),
    modeChronological: document.getElementById("mode-chronological"),
    modeRaw: document.getElementById("mode-raw"),
    markdownView: document.getElementById("markdown-view"),
    rawView: document.getElementById("raw-view"),
    readerScroll: document.getElementById("reader-scroll"),
    tocTitle: document.getElementById("toc-title"),
    tocList: document.getElementById("toc-list"),
  };

  function t(key) {
    return (I18N[state.lang] || I18N.ko)[key] || key;
  }

  function applyLanguageUI() {
    document.documentElement.lang = state.lang;
    els.appTitle.textContent = t("title");
    const ko = state.lang === "ko";
    els.recapLabel.textContent = ko ? "내 결산" : "My recaps";
    els.filesMenu.textContent = ko ? "파일" : "Files";
    els.projectsMenu.textContent = ko ? "목차" : "Contents";
    els.monthlyPrivate.textContent = ko ? "비공개" : "Private";
    els.period.setAttribute("aria-label", ko ? "결산 월" : "Month");
    els.savedMonths.setAttribute("aria-label", ko ? "저장한 월" : "Saved months");
    els.project.setAttribute("aria-label", ko ? "프로젝트" : "Project");
    els.closeMonthly.textContent = ko ? "문서 보기" : "Documents";
    renderVersionNotice();
    els.langToggle.textContent = state.lang === "ko" ? "EN" : "한글";
    els.expandAll.textContent = t("expandAll");
    els.collapseAll.textContent = t("collapseAll");
    els.tocTitle.textContent = t("tocTitle");
    updateModeButtons();
    if (!state.currentPath && !state.month) {
      els.breadcrumb.textContent = t("selectPrompt");
    }
    renderStats();
    renderTree();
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

  function renderNodeList(nodes, container) {
    for (const node of nodes) {
      if (node.type === "folder") {
        const isCollapsed = !state.searchQuery && state.collapsedPaths.has(node.path);
        const row = document.createElement("div");
        row.className = "tree-folder-row";
        row.innerHTML = `<span class="tree-icon">${isCollapsed ? "▸" : "▾"}</span><span class="tree-label"></span>`;
        row.querySelector(".tree-label").textContent = `${node.name} (${node.count})`;
        row.addEventListener("click", () => {
          if (state.collapsedPaths.has(node.path)) {
            state.collapsedPaths.delete(node.path);
          } else {
            state.collapsedPaths.add(node.path);
          }
          renderTree();
        });
        container.appendChild(row);

        if (!isCollapsed && node.children && node.children.length > 0) {
          const childWrap = document.createElement("div");
          childWrap.className = "tree-children";
          renderNodeList(node.children, childWrap);
          container.appendChild(childWrap);
        }
      } else if (node.type === "file") {
        const row = document.createElement("div");
        row.className = "tree-file-row" + (state.currentPath === node.path ? " active" : "");
        row.innerHTML = `<span class="tree-icon">📄</span><span class="tree-label"></span>`;
        row.querySelector(".tree-label").textContent = node.name.replace(/\.md$/i, "");
        row.title = node.path;
        row.addEventListener("click", () => openFile(node.path, true));
        container.appendChild(row);
      }
    }
  }

  function renderTree() {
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

      const isCollapsed = !state.searchQuery && state.collapsedPaths.has("sec:" + sec.id);
      const header = document.createElement("div");
      header.className = "tree-section-header";
      const label = state.lang === "ko" ? sec.label_ko : sec.label_en;
      header.innerHTML = `<span>${isCollapsed ? "▸" : "▾"} ${escapeHtml(label)}</span><span class="tree-count">${sec.count}</span>`;
      header.addEventListener("click", () => {
        const key = "sec:" + sec.id;
        if (state.collapsedPaths.has(key)) {
          state.collapsedPaths.delete(key);
        } else {
          state.collapsedPaths.add(key);
        }
        renderTree();
      });
      secDiv.appendChild(header);

      if (!isCollapsed && filteredChildren.length > 0) {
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
      html.push(`<p>${paraLines.join("<br>")}</p>`);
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
        const content = renderInline(rawTitle, currentFilePath);
        const heading = `<h${level}${anchor}>${content}</h${level}>`;
        return child.children.length ? heading + "\n" + emit(child.children, depth + 1) : heading;
      }).join("\n");
    }
    return emit(root.children, 0);
  }

  function renderToc(headings) {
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
      a.textContent = rawTitle;
      a.title = a.textContent;
      a.addEventListener("click", (e) => {
        e.preventDefault();
        document.getElementById(id)?.scrollIntoView({ behavior: "smooth", block: "start" });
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
    els.tocList.parentElement.hidden = mode === "raw";
    if (mode === "raw") return;
    const outline = [];
    const grouped = isDailyLog() && mode === "rendered";
    els.markdownView.innerHTML = renderMarkdownToHtml(
      state.currentContent, state.currentPath, grouped, outline, isDailyLog() && mode === "chronological"
    );
    renderToc(outline);
    els.tocList.parentElement.scrollTop = 0;
  }

  let readerRequest = 0;

  function togglePanel(button) {
    if (button) {
      document.body.style.setProperty("--toolbar-height", els.toolbar.offsetHeight + "px");
    }
    for (const [control, panel] of [[els.filesMenu, els.sidebar], [els.projectsMenu, els.tocList.parentElement]]) {
      const open = control === button && control.getAttribute("aria-expanded") !== "true";
      panel.classList?.toggle("open", open);
      control.setAttribute("aria-expanded", String(open));
    }
  }

  for (const menu of [els.filesMenu, els.projectsMenu]) {
    menu.addEventListener("click", () => togglePanel(menu));
  }
  window.addEventListener("keydown", event => {
    if (state.month && event.key === "Escape") togglePanel();
  });
  els.readerScroll.addEventListener("click", () => { if (state.month) togglePanel(); });

  function remember(path, pushHistory) {
    if (pushHistory && state.history[state.historyIndex] !== path) {
      state.history = state.history.slice(0, state.historyIndex + 1);
      state.historyIndex = state.history.push(path) - 1;
    }
    updateHistoryButtons();
  }

  function readerPage(month) {
    togglePanel();
    state.month = month;
    document.body.classList?.toggle("recap-page", !!month);
    els.monthly.hidden = els.monthlyControls.hidden = !month;
    els.viewModes.hidden = !!month;
    els.recaps.setAttribute("aria-current", month ? "page" : "false");
    els.tocTitle.textContent = month ? (state.lang === "ko" ? "프로젝트 목차" : "Projects") : t("tocTitle");
    if (window.history) {
      const path = month ? "/recap?period=" + month : "/";
      if (month || window.location.pathname === "/recap") window.history.replaceState(null, "", path);
    }
    clearMonthly();
  }

  async function openFile(relPath, pushHistory) {
    if (relPath.startsWith("recap:")) return loadMonthly(relPath.slice(6), pushHistory);
    const request = ++readerRequest;
    try {
      const res = await fetch("/api/file?path=" + encodeURIComponent(relPath));
      const data = await res.json();
      if (readerRequest !== request) return;
      if (!res.ok || data.status !== "ok") {
        throw new Error(data.message || "HTTP " + res.status);
      }
      readerPage(null);
      state.currentPath = data.path;
      state.currentContent = data.content;
      els.breadcrumb.textContent = data.path;
      els.rawView.textContent = data.content;
      setViewMode(state.viewMode);

      remember(data.path, pushHistory);
      renderTree();
    } catch (err) {
      if (readerRequest !== request) return;
      if (state.month) {
        els.breadcrumb.textContent = t("loadError") + err.message;
        return;
      }
      els.markdownView.innerHTML = `<div class="empty-notice">${escapeHtml(t("loadError") + err.message)}</div>`;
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

  const fieldNames = {
    problem: "문제", my_role: "내 역할", team_role: "팀 역할", ai_role: "AI 역할",
    outcome: "결과", evidence: "증빙", limitations: "한계", public_copy: "공개용 초안",
    work_period: "작업 기간", verified_on: "검증일", credit_period: "귀속 월", verification: "검증 단계",
    before: "변경 전", after: "변경 후", unit: "단위", baseline: "비교 대상", sample_size: "표본 수",
    conditions: "조건", exclusions: "제외 범위",
  };

  function monthlyText(parent, type, text) {
    const child = document.createElement(type);
    child.textContent = text;
    parent.appendChild(child);
    return child;
  }

  function ui(ko, en) {
    return state.lang === "ko" ? ko : en;
  }

  function number(value) {
    return value.toLocaleString(state.lang === "ko" ? "ko-KR" : "en-US");
  }

  function block(parent, type, className, text = "") {
    const node = monthlyText(parent, type, text);
    node.className = className;
    return node;
  }

  function projectName(topic) {
    return topic.replace(/^Projects\//, "");
  }

  function projectOutline(groups) {
    els.tocList.innerHTML = "";
    els.tocList.parentElement.scrollTop = 0;
    const peak = Math.max(1, ...groups.map(g => g.rows.length));
    for (const { name, rows, section } of groups) {
      const link = block(els.tocList, "a", "toc-item project-link");
      link.href = "#" + section.id;
      block(link, "span", "project-link-name", name);
      block(link, "span", "project-count", number(rows.length));
      const bar = block(link, "span", "project-bar");
      bar.style.width = (100 * rows.length / peak) + "%";
      link.addEventListener("click", event => {
        event.preventDefault();
        togglePanel();
        section.scrollIntoView({ block: "start" });
      });
    }
  }

  function distribution(data) {
    const panel = els.distribution;
    panel.innerHTML = "";
    panel.hidden = !data.record_count;
    if (panel.hidden) return;
    block(panel, "h2", "toc-title", ui("월간 기록 분포", "Monthly activity"));
    const peak = Math.max(1, ...data.weekly_records);
    const [year, month] = data.period.split("-").map(Number);
    const last = new Date(year, month, 0).getDate();
    data.weekly_records.forEach((count, i) => {
      const first = 7 * i + 1;
      if (first > last) return;
      const range = first === last ? first : first + "–" + Math.min(first + 6, last);
      const cell = block(panel, "div", "week");
      monthlyText(cell, "span", range + ui("일", ""));
      const bar = block(cell, "span", "week-bar");
      block(bar, "span", "week-fill").style.width = (100 * count / peak) + "%";
      monthlyText(cell, "strong", number(count));
    });
  }

  const selectionLabels = {
    confirmed: ["사용자 확정", "Confirmed by you"], authored: ["결과 작성됨", "Outcome recorded"],
    completed: ["완료 상태", "Marked complete"], release: ["배포 기록", "Release record"],
    delivery: ["구현·수정 기록", "Implementation or fix"], verification: ["검증 기록", "Verification record"],
    experiment: ["실험·측정 기록", "Experiment or measurement"], decision: ["판단·발견 기록", "Decision or finding"],
    change: ["변경·문서 기록", "Change or documentation"], delivery_title: ["제목에 구현·배포 등 언급", "Delivery terms in title"],
    check_title: ["제목에 검증 등 언급", "Test terms in title"], commit: ["커밋 연결", "Linked commit"],
    result_section: ["결과·검증 항목 작성됨", "Result or verification section"],
    files: ["파일 참조", "File reference"],
  };

  function renderCandidate(parent, row, highlight) {
    const item = block(parent, "article", highlight ? "highlight" : "other-entry");
    const labels = { confirmed: ui("확정", "Confirmed"), draft: ui("검토 중", "Draft"),
      candidate: ui("검토 후보", "Candidate"), needs_review: ui("근거 변경 · 재검토", "Evidence changed") };
    const meta = block(item, "div", "entry-meta");
    block(meta, "span", "review-state " + row.review_state, labels[row.review_state]);
    monthlyText(meta, "time", row.date);
    if (row.kind) monthlyText(meta, "span", row.kind);
    monthlyText(item, "h3", row.title);
    if (row.fields?.outcome) block(item, "p", "outcome", row.fields.outcome);
    else if (row.excerpt) block(item, "p", "excerpt", row.excerpt);
    const detail = block(item, "details", "entry-details");
    const reasons = (row.selection_reasons || []).map(key => ui(...selectionLabels[key]));
    monthlyText(detail, "summary", reasons.length ? ui("선정 이유와 근거", "Selection and sources") :
      ui("근거 보기", "Sources"));
    if (reasons.length) monthlyText(detail, "p", reasons.join(" · "));
    for (const [key, value] of Object.entries(row.fields || {})) {
      if (!value || key === "outcome") continue;
      const field = monthlyText(detail, "p", "");
      monthlyText(field, "strong", ui(fieldNames[key], key.replaceAll("_", " ")) + " · ");
      monthlyText(field, "span", value);
    }
    monthlyText(detail, "p", ui("원문 ID ", "Source ID ") + (row.sources || [row.source_id]).join(", ") +
      " · " + ui("버전 ", "Revision ") + row.revision);
  }

  function renderProject(group, index) {
    const { name, topic, rows } = group;
    const picks = rows.filter(row => row.selection_reasons?.length);
    const others = rows.filter(row => !row.selection_reasons?.length);
    const section = block(els.report, "section", "recap-project");
    section.id = "project-" + index;
    group.section = section;
    const header = block(section, "header", "project-heading");
    const title = block(header, "h2", "project-name", name);
    title.title = topic;
    block(header, "span", "project-total", ui("후보 ", "Candidates ") + number(rows.length));
    const confirmed = rows.filter(r => r.review_state === "confirmed").length;
    const changed = rows.filter(r => r.review_state === "needs_review").length;
    const context = [ui("대표 ", "Highlights ") + picks.length, ui("확정 ", "Confirmed ") + confirmed];
    if (changed) context.push(ui("재검토 ", "Recheck ") + changed);
    block(section, "div", "project-context", context.join("   ·   "));
    if (!picks.length) {
      block(section, "p", "no-picks", ui("대표 후보를 선별할 근거가 부족합니다.", "No highlights with sufficient evidence."));
    }
    for (const row of picks) renderCandidate(section, row, true);
    if (!others.length) return;
    const more = block(section, "details", "more-entries");
    monthlyText(more, "summary", ui("나머지 후보 ", "More candidates ") + number(others.length) + ui("건", ""));
    others.sort((a, b) => Number(b.review_state === "needs_review") - Number(a.review_state === "needs_review")
      || b.date.localeCompare(a.date));
    let offset = 0;
    const list = block(more, "div", "more-list");
    const next = block(more, "button", "toolbar-btn", ui("다음 20건", "Next 20"));
    function appendBatch() {
      for (const row of others.slice(offset, offset + 20)) renderCandidate(list, row, false);
      offset += 20;
      next.hidden = offset >= others.length;
    }
    more.addEventListener("toggle", () => {
      if (more.open && !offset) appendBatch();
    });
    next.addEventListener("click", appendBatch);
  }

  function renderMonthly(data) {
    els.report.innerHTML = "";
    els.readerScroll.scrollTop = 0;
    const groups = new Map();
    for (const row of data.entries) {
      if (els.project.value && row.topic !== els.project.value) continue;
      if (!groups.has(row.topic)) groups.set(row.topic, { name: projectName(row.topic), topic: row.topic, rows: [] });
      groups.get(row.topic).rows.push(row);
    }
    const ordered = Array.from(groups.values()).sort((a, b) => b.rows.length - a.rows.length);
    const metrics = block(els.report, "dl", "monthly-metrics");
    for (const [label, count] of [
      [ui("전체 기록", "Records"), data.record_count], [ui("기록일", "Active days"), data.active_days],
      [ui("프로젝트", "Projects"), data.project_count], [ui("대표 선별", "Highlights"), data.highlight_count],
      [ui("확정 사례", "Confirmed"), data.confirmed_cases],
    ]) {
      const pair = monthlyText(metrics, "div", "");
      monthlyText(pair, "dt", label);
      monthlyText(pair, "dd", number(count));
    }
    const date = data.as_of.slice(0, 16).replace("T", " ");
    const status = [date + " (" + data.timezone + ")", data.changed ? ui("미저장 미리보기", "Unsaved preview") :
      ui("저장된 초안", "Saved draft")];
    if (data.pending_in_scope) status.push(ui("기록 대기 ", "Pending ") + data.pending_in_scope);
    block(els.report, "div", "monthly-status", status.join(" · "));
    if (data.changed) block(els.report, "code", "save-command", "a2t recap refresh --period " + data.period);
    if (ordered.length) {
      block(els.report, "p", "selection-hint", ui(
        "프로젝트별 최대 3건을 선별했습니다. 직접 확인한 사례만 확정 건수에 포함됩니다.",
        "Up to three highlights per project. Only cases you confirm count as confirmed."));
    } else {
      block(els.report, "p", "selection-hint", ui("후보가 없습니다. 선택한 월과 결산 포함 설정을 확인하세요.",
        "No candidates. Check this month’s records and recap permissions."));
    }
    ordered.forEach(renderProject);
    projectOutline(ordered);
    distribution(data);
  }

  function clearMonthly() {
    els.project.innerHTML = "";
    els.savedMonths.innerHTML = "";
    els.savedMonths.hidden = true;
    els.distribution.hidden = true;
    els.distribution.innerHTML = "";
    els.project.onchange = null;
    els.report.innerHTML = "";
  }

  function localPeriod() {
    const now = new Date();
    return now.getFullYear() + "-" + String(now.getMonth() + 1).padStart(2, "0");
  }

  async function loadMonthly(period, pushHistory = true, project = "") {
    if (!/^[0-9]{4}-(0[1-9]|1[0-2])$/.test(period)) return;
    const request = ++readerRequest;
    state.currentPath = null;
    readerPage(period);
    els.period.value = period;
    els.breadcrumb.textContent = ui("내 결산", "My recaps") + " / " + period;
    const [year, month] = period.split("-");
    els.monthlyHeading.textContent = ui(year + "년 " + Number(month) + "월 결산", "Monthly recap · " + period);
    els.markdownView.hidden = els.rawView.hidden = true;
    els.tocList.parentElement.hidden = false;
    els.tocList.innerHTML = "";
    els.readerScroll.scrollTop = 0;
    els.project.hidden = true;
    els.report.textContent = ui("기록을 불러오는 중…", "Loading records…");
    remember("recap:" + period, pushHistory);
    renderTree();
    try {
      const res = await fetch("/api/recap?period=" + encodeURIComponent(period), { cache: "no-store" });
      if (!res.ok) throw new Error();
      const data = await res.json();
      if (request !== readerRequest) return;
      if (data.periods?.length) {
        monthlyText(els.savedMonths, "option", ui("저장한 월", "Saved months")).value = "";
        for (const month of data.periods.slice().reverse()) {
          monthlyText(els.savedMonths, "option", month).value = month;
        }
        els.savedMonths.hidden = false;
      }
      monthlyText(els.project, "option", ui("전체 프로젝트", "All projects")).value = "";
      const topics = new Set(data.entries.map(row => row.topic));
      for (const topic of topics) monthlyText(els.project, "option", projectName(topic)).value = topic;
      els.project.value = topics.has(project) ? project : "";
      els.project.hidden = topics.size === 0;
      els.project.onchange = () => renderMonthly(data);
      renderMonthly(data);
    } catch {
      if (request !== readerRequest) return;
      clearMonthly();
      els.report.textContent = ui("결산을 불러오지 못했습니다. 월과 색인을 확인하세요.",
        "Cannot open the recap. Check the selected month and workspace index.");
    }
  }

  els.recaps.addEventListener("click", event => {
    if (event.ctrlKey || event.metaKey || event.shiftKey) return;
    event.preventDefault();
    return loadMonthly(els.period.value || localPeriod());
  });
  els.period.addEventListener("change", () => loadMonthly(els.period.value));
  els.savedMonths.addEventListener("change", () => {
    if (els.savedMonths.value) return loadMonthly(els.savedMonths.value);
  });
  els.closeMonthly.addEventListener("click", () => {
    const previous = state.history.slice(0, state.historyIndex).reverse().find(path => !path.startsWith("recap:"));
    const path = previous || state.defaultFile;
    if (path) return openFile(path, true);
  });

  let visibilityRevision;
  let disconnected = false;

  function discardPrivateView() {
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
      if (selectDefault && data.language) {
        state.lang = data.language === "en" ? "en" : "ko";
      }
      state.sections = data.sections || [];
      state.defaultFile = data.default_file;
      els.closeMonthly.disabled = !state.defaultFile && !state.history.some(path => !path.startsWith("recap:"));
      state.reviewEntries = data.review_entries || [];
      if (!state.reviewEntries.length) state.reviewOnly = false;
      applyLanguageUI();
      if (state.month) {
        await loadMonthly(state.month, false, els.project.value);
      } else if (selectDefault && window.location.pathname === "/recap") {
        const requested = new URLSearchParams(window.location.search).get("period");
        await loadMonthly(/^[0-9]{4}-(0[1-9]|1[0-2])$/.test(requested) ? requested : localPeriod());
      } else if (selectDefault && !state.currentPath && data.default_file) {
        await openFile(data.default_file, true);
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

  els.langToggle.addEventListener("click", () => {
    state.lang = state.lang === "ko" ? "en" : "ko";
    applyLanguageUI();
    if (state.month) return loadMonthly(state.month, false, els.project.value);
  });

  els.refreshTree.addEventListener("click", () => loadTree(false));

  els.treeSearch.addEventListener("input", (e) => {
    state.searchQuery = e.target.value.trim();
    renderTree();
  });

  els.expandAll.addEventListener("click", () => {
    state.collapsedPaths.clear();
    renderTree();
  });

  els.collapseAll.addEventListener("click", () => {
    for (const sec of state.sections) {
      const paths = [];
      collectAllFolderPaths(sec.children || [], paths);
      for (const p of paths) state.collapsedPaths.add(p);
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
      state.searchQuery = folderPath;
      els.treeSearch.value = folderPath;
      renderTree();
    }
  });

  setupSessionLifecycle();
  loadTree(true);
  window.setInterval?.(checkVisibility, 2000);
  window.addEventListener("focus", checkVisibility);
  fetch("/api/version").then(res => res.ok ? res.json() : null).then(data => {
    state.release = data;
    renderVersionNotice();
  }).catch(() => {}); // An offline check must never block the local reader.
})();
