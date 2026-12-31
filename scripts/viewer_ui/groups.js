/* Personal presentation over existing categories. Never changes the source hierarchy. */
function createGrouping({ $, el, t, icon, identity, mark, tone, host, change }) {
  const key = path => JSON.stringify(path);
  const title = path => path.join("/").replace(/^Projects\//, "") || t("미분류", "Unclassified");
  const ungrouped = () => t("미분류", "Ungrouped");
  const defaults = { revision: 0, groups: [], rules: [], aliases: [] };
  const saved = () => host.grouping() || defaults;
  let view, selected = null, config, byId, rules, aliases, categories;
  const project = path => path.slice(0, 2);
  const groupId = (path, map) => {
    for (let n = path.length; n > 0; n--) {
      const ref = key(path.slice(0, n));
      if (map.has(ref)) return map.get(ref);
    }
    return "";
  };
  function sync() {
    if (config === saved() && categories === host.rows()) return;
    config = saved();
    categories = host.rows();
    byId = new Map(config.groups.map(g => [g.id, g]));
    rules = new Map(config.rules.map(r => [key(r.path), r.group]));
    aliases = new Map(config.aliases.map(a => [key(a.path), a.name]));
    if (view == null || (!byId.size && view === "group")) view = byId.size ? "group" : "project";
    if (selected && !byId.has(selected)) selected = null;
  }
  function choose(next, id = null, saved = false) {
    view = next;
    selected = id;
    change(saved);
  }
  const groupName = id => byId.get(id)?.name || ungrouped();
  const projectName = path => aliases.get(key(project(path))) || title(project(path));
  const atGroups = () => view === "group" && selected === null;
  const inside = (path, bucket) => selected === null || (bucket ? bucket === "group:" + selected : groupId(path, rules) === selected);
  const terms = path => [projectName(path), ...(byId.size ? [groupName(groupId(path, rules))] : [])];
  const rootTitle = () => view === "topic" ? t("주제 지도", "Topic map") :
    atGroups() ? t("그룹 지도", "Group map") : t("프로젝트 지도", "Project map");
  function root(path) {
    if (atGroups()) {
      const id = groupId(path, rules);
      const g = byId.get(id);
      return { group: id, topic: "group:" + id, name: groupName(id),
        color: g?.color ?? 10, shape: g?.shape ?? 1 };
    }
    const leaf = view === "topic";
    const target = leaf ? path : project(path);
    const topic = target.join("/");
    const name = leaf && path.length > 2 ? path.at(-1) : projectName(path);
    return { path: target, topic, name, ...identity(topic) };
  }
  function separate(buckets) {
    const names = new Set(), repeated = new Set();
    for (const b of buckets) {
      if (names.has(b.name)) repeated.add(b.name);
      names.add(b.name);
    }
    for (const b of buckets) {
      if (!repeated.has(b.name)) continue;
      if (b.path) b.name = b.name + " · " + (b.path.length > 2 ? title(b.path.slice(0, -1)) : b.topic);
      else if (b.group === "") b.name += t(" · 기본", " · Default");
    }
  }
  function controls(home, subtopics = false) {
    const modes = { group: t("그룹별", "Groups"), project: t("프로젝트별", "Projects"), topic: t("주제별", "Topics") };
    $("group-switch").setAttribute("aria-label", t("묶어 보기", "Group by"));
    for (const [name, text] of Object.entries(modes)) {
      const b = $("by-" + name);
      b.textContent = text;
      b.setAttribute("aria-pressed", String(view === name));
      b.onclick = () => name === "group" && !byId.size ? edit() : choose(name);
    }
    $("group-label").textContent = t("그룹 관리", "Manage groups");
    $("manage-groups").onclick = edit;
    const crumbs = $("recap-trail");
    crumbs.hidden = home || selected === null;
    crumbs.replaceChildren();
    if (!crumbs.hidden) {
      el("button", "", t("모든 그룹", "All groups"), crumbs).onclick = () => choose("group");
      el("span", "", "›", crumbs);
      el("strong", "", groupName(selected), crumbs);
    }
    const labels = subtopics ? [t("하위 주제","Subtopics"), t("하위 주제별 비중","Subtopic shares")] :
      atGroups() ? [t("그룹","Groups"), t("그룹별 비중","Group shares")] :
      view === "topic" ? [t("주제","Topics"), t("주제별 비중","Topic shares")] :
      [t("프로젝트","Projects"), t("프로젝트별 비중","Project shares")];
    $("projects-label").textContent = labels[0];
    $("directory-title").textContent = labels[1];
    $("panorama").setAttribute("aria-label", labels[1]);
    $("project").setAttribute("aria-label", labels[0]);
  }
  function crumbs(parent, reset) {
    el("button", "", t("전체 기록", "All records"), parent).onclick =
      () => selected === null ? reset() : choose("group");
    if (selected !== null) {
      el("span", "", "›", parent);
      el("button", "", groupName(selected), parent).onclick = reset;
    }
  }

  function edit() {
    const draft = JSON.parse(JSON.stringify(saved()));
    const dialog = $("group-editor");
    dialog.replaceChildren();
    const paths = new Map();
    for (const { category } of host.rows()) {
      for (let n = Math.min(2, category.length); n && n <= category.length; n++) {
        const path = category.slice(0, n);
        const k = key(path);
        if (!paths.has(k)) paths.set(k, { path, count: 0, children: [], direct: 0 });
        paths.get(k).count++;
        if (category.length === n) paths.get(k).direct++;
      }
    }
    const projects = [...paths.values()].filter(p => p.path.length <= 2)
      .sort((a, b) => b.count - a.count || title(a.path).localeCompare(title(b.path)));
    for (const item of paths.values()) {
      if (item.path.length > 2) paths.get(key(project(item.path))).children.push(item);
    }
    for (const p of projects) p.children.sort((a,b) => a.path.join("/").localeCompare(b.path.join("/")));
    const assigned = new Map(draft.rules.map(r => [key(r.path), r.group]));
    const labels = new Map(draft.aliases.map(a => [key(a.path), a.name]));
    const expanded = new Set();
    let drag, busy = false, active = null;
    const button = (parent, label, cls, onClick) => {
      const b = el("button", cls, label, parent);
      b.onclick = onClick;
      return b;
    };
    const header = el("div", "ge-head", null, dialog);
    const copy = el("div", "", null, header);
    el("h2", "", t("그룹 관리", "Manage groups"), copy).id = "group-title";
    el("p", "", t("프로젝트를 끌어 놓거나 목록에서 선택하세요. 저장하면 원본 일지는 그대로 두고 대표 후보와 연말 결산을 그룹별로 다시 계산합니다.",
      "Drag projects or use the menus. Saving recalculates highlights and Rewind by group. Source journals stay intact."), copy);
    const close = button(header, "", "ic", () => dialog.close());
    close.setAttribute("aria-label", t("닫기", "Close"));
    icon(close, "close");
    const body = el("div", "ge-body", null, dialog);
    const left = el("div", "ge-groups", null, body);
    const right = el("div", "ge-projects", null, body);
    const bar = el("div", "ge-bar", null, right);
    const search = el("input", "", null, bar);
    search.type = "search";
    search.placeholder = t("프로젝트 또는 주제 검색", "Search projects or topics");
    search.setAttribute("aria-label", search.placeholder);
    const scope = el("select", "", null, bar);
    scope.setAttribute("aria-label", t("프로젝트 범위", "Project scope"));
    el("option", "", t("전체", "All"), scope).value = "all";
    el("option", "", ungrouped(), scope).value = "free";
    const list = el("div", "ge-list", null, right);
    const footer = el("div", "ge-footer", null, dialog);
    const status = el("p", "", "", footer);
    status.setAttribute("role", "status");
    button(footer, t("취소", "Cancel"), "", () => dialog.close());
    const save = button(footer, t("저장", "Save"), "solid", submit);
    dialog.oncancel = event => { if (busy) event.preventDefault(); };
    function set(path, id) {
      if (id === "-") assigned.delete(key(path));
      else assigned.set(key(path), id);
      status.textContent = "";
      render();
    }
    function drop(target, id) {
      target.ondragover = e => {
        if (drag) { e.preventDefault(); target.classList.add("over"); }
      };
      target.ondragleave = () => target.classList.remove("over");
      target.ondrop = e => {
        e.preventDefault();
        if (drag) set(drag, id);
        drag = null;
      };
    }
    function groupCard(g) {
      const card = el("div", "ge-group", null, left);
      tone(card, g);
      drop(card, g.id);
      const top = el("div", "ge-top", null, card);
      const badge = button(top, "", "ge-badge", () => {
        active = active === g ? null : g;
        renderGroups();
      });
      mark(badge, g);
      badge.title = t("아이콘과 색상 변경", "Change symbol and color");
      badge.setAttribute("aria-label", badge.title + " · " + g.name);
      badge.setAttribute("aria-expanded", String(active === g));
      const name = el("input", "", null, top);
      name.setAttribute("aria-label", t("그룹 이름", "Group name"));
      name.value = g.name;
      name.maxLength = 60;
      name.oninput = () => {
        g.name = name.value;
        renderList();
        badge.setAttribute("aria-label", badge.title + " · " + g.name);
      };
      const remove = button(top, "", "ge-remove", () => {
        draft.groups = draft.groups.filter(item => item !== g);
        for (const [k, id] of assigned) if (id === g.id) assigned.set(k, "");
        render();
      });
      remove.title = t("그룹 삭제 · 연결된 항목은 미분류로 이동", "Delete group and ungroup its items");
      remove.setAttribute("aria-label", remove.title + " · " + g.name);
      icon(remove, "close");
      if (active === g) {
        const palette = el("div", "ge-palette", null, card);
        for (const prop of ["color", "shape"]) {
          const choices = el("div", "", null, palette);
          for (let i = 0; i < 12; i++) {
            const option = button(choices, "", "ge-" + prop, () => {
              g[prop] = i;
              renderGroups();
            });
            const choice = { ...g, [prop]: i };
            tone(option, choice);
            option.setAttribute("aria-pressed", String(g[prop] === i));
            option.setAttribute("aria-label", (prop === "color" ? t("색상", "Color") : t("아이콘", "Symbol")) + " " + (i + 1));
            if (prop === "shape") mark(option, choice);
          }
        }
      }
      return name;
    }
    function renderGroups() {
      left.replaceChildren();
      const heading = el("div", "ge-bar", null, left);
      el("h3", "", t("내 그룹", "My groups") + " · " + draft.groups.length, heading);
      const add = button(heading, t("＋ 새 그룹", "+ New group"), "ge-add", () => {
        const id = "g" + crypto.randomUUID().replaceAll("-", "");
        active = { id, name: "", ...identity(id) };
        draft.groups.push(active);
        render();
        left.querySelectorAll("input").item(draft.groups.length - 1).focus();
      });
      add.disabled = draft.groups.length >= 100;
      draft.groups.forEach(groupCard);
      const empty = el("div", "ge-drop", t("미분류로 이동", "Move to ungrouped"), left);
      drop(empty, "");
      if (!draft.groups.length) el("p", "", t("과제나 관심사처럼 함께 보고 싶은 프로젝트에 이름을 붙여 보세요.",
        "Create a group for a shared goal or area of interest."), left);
    }
    // Recommendations use only the visible hierarchy. Never inspect titles or write suggestions automatically.
    function suggestion(project) {
      const values = new Set([project, ...project.children].flatMap(item => item.path.map(p => p.toLowerCase())));
      const matches = draft.groups.filter(g => {
        const name = g.name.trim().toLowerCase();
        return name.length >= 2 && [...values].some(v => v === name || v.split(/[\s_-]/).includes(name));
      });
      return matches.length === 1 ? matches[0] : null;
    }
    function draw(item, parent, nested = false) {
      const { path, count, children } = item;
      const ref = key(path);
      const row = el("div", nested ? "ge-row nested" : "ge-row", null, parent);
      const handle = el("span", "ge-grip", "⠿", row);
      handle.title = t("그룹으로 끌어 놓기", "Drag to a group");
      row.draggable = true;
      row.ondragstart = e => {
        if (e.target !== row) return;
        drag = path;
        e.dataTransfer.setData("text/plain", "");
        e.dataTransfer.effectAllowed = "move";
      };
      row.ondragend = () => {
        drag = null;
        for (const card of left.querySelectorAll(".over")) card.classList.remove("over");
      };
      const box = el("div", "ge-name", null, row);
      const caption = nested ? path.slice(2).join(" › ") : title(path);
      if (!nested) {
        const alias = el("input", "", null, box);
        alias.placeholder = caption;
        alias.value = labels.get(ref) || "";
        alias.maxLength = 60;
        alias.title = alias.placeholder;
        alias.setAttribute("aria-label", t("표시 이름", "Display name") + " · " + caption);
        alias.oninput = () => {
          if (alias.value.trim()) labels.set(ref, alias.value.trim());
          else labels.delete(ref);
        };
      } else {
        el("span", "", caption, box);
        el("small", "", count.toLocaleString() + t("건", " records"), box);
      }
      const menu = el("select", "", null, row);
      menu.setAttribute("aria-label", t("그룹 선택", "Assign group") + " · " + title(path));
      if (nested) {
        const parentId = groupId(path.slice(0, -1), assigned);
        const inherited = draft.groups.find(g => g.id === parentId)?.name || ungrouped();
        el("option", "", t("상속", "Inherit") + " · " + inherited, menu).value = "-";
      }
      el("option", "", ungrouped(), menu).value = "";
      for (const g of draft.groups) el("option", "", g.name, menu).value = g.id;
      menu.value = assigned.get(ref) ?? (nested ? "-" : "");
      menu.onchange = () => set(path, menu.value);
      if (nested) return;
      const hasRules = children.some(p => assigned.has(key(p.path)));
      if (children.length) {
        const b = button(box, count.toLocaleString() + t("건 · 하위 주제", " records · Subtopics") +
          (hasRules ? t(" · 개별 설정", " · Overrides") : "") + (expanded.has(ref) ? " ▴" : " ▾"),
          "ge-expand", () => {
            if (expanded.has(ref)) expanded.delete(ref); else expanded.add(ref);
            renderList();
          });
        b.setAttribute("aria-expanded", String(expanded.has(ref)));
      }
      if (!assigned.has(ref)) {
        const pick = suggestion(item);
        if (pick) button(box, t("추천", "Suggested") + " · " + pick.name, "ge-suggest", () => set(path, pick.id));
      }
      if (expanded.has(ref)) {
        for (const p of children) draw(p, parent, true);
      }
    }
    function renderList() {
      const q = search.value.trim().toLowerCase();
      list.replaceChildren();
      for (const p of projects) {
        const ref = key(p.path);
        const below = [p, ...p.children];
        if (scope.value === "free" && !below.some(x => x.direct && !groupId(x.path, assigned))) continue;
        if (q && ![labels.get(ref), ...below.map(x => title(x.path))].some(name => name?.toLowerCase().includes(q))) continue;
        draw(p, list);
      }
      if (!list.children.length) el("p", "", t("해당하는 프로젝트가 없어요.", "No matching projects."), list);
    }
    function render() {
      renderGroups();
      renderList();
    }
    async function submit() {
      if (busy) return;
      const names = draft.groups.map(g => g.name.trim().normalize("NFC").toLowerCase());
      if (names.includes("") || new Set(names).size !== names.length) {
        status.textContent = t("각 그룹에 서로 다른 이름을 입력하세요.", "Give every group a unique name.");
        return;
      }
      busy = true;
      save.disabled = true;
      body.inert = true;
      footer.inert = true;
      close.disabled = true;
      try {
        draft.rules = [...assigned].map(([k, group]) => ({ path: JSON.parse(k), group }));
        draft.aliases = [...labels].map(([k, name]) => ({ path: JSON.parse(k), name }));
        await host.saveGroups(draft);
        dialog.close();
        choose(draft.groups.length ? "group" : "project", null, true);
      } catch (error) {
        status.textContent = error.message === "409"
          ? t("다른 곳에서 변경했습니다. 새로고침 후 다시 시도하세요.", "Settings changed. Reload and try again.")
          : t("그룹을 저장하지 못했어요. 이름과 연결을 확인하세요.", "Could not save. Check names and assignments.");
      } finally {
        busy = false;
        body.inert = footer.inert = save.disabled = close.disabled = false;
      }
    }
    search.oninput = scope.onchange = renderList;
    render();
    dialog.showModal();
  }

  return { sync, controls, crumbs, inside, root, rootTitle, separate, projectName, terms, atGroups,
    reset: () => { selected = null; },
    enter: id => choose("group", id),
    context: () => selected === null ? "" : groupName(selected),
    byProject: () => view === "project",
    byTopic: () => view === "topic" };
}
