/* Dashboard uses only visible home rows. The private edition always reloads its own scope. */
function createDashboard({$, t, el, icon, number, label, fullLabel, quantity, localMonth, shift, open, select}) {
  const tabs = ["all-time", "month-tab", "quarter-tab", "year-tab"];
  let key, serial = 0, busy = false, year;
  const monthOf = p => p.includes("-Q") ? 3 * Number(p.at(-1)) : Number(p.slice(5, 7)) || 12;
  const pad = n => String(n).padStart(2,"0");
  const kind = p => !p ? 0 : p.length === 4 ? 3 : p.includes("-Q") ? 2 : 1;
  const message = $("edition-message");
  async function enter(y) {
    if (busy) return;
    busy = true;
    const ticket = serial;
    message.hidden = true;
    $("annual-open").disabled = true;
    try {
      const res = await fetch("/api/rewind/open", {method:"POST", cache:"no-store",
        headers:{"Content-Type":"application/json","X-A2T-Rewind":"open"}, body: JSON.stringify({year:y})});
      if (!res.ok) throw Error();
      const data = await res.json();
      if (ticket !== serial) return;
      if (data.status === "opened" && data.year === y) return await open(y);
      message.textContent = t("12월 20일까지 결산에 포함된 기록이 없습니다.", "No eligible records through December 20.");
      message.hidden = false;
      refresh();
    } catch {
      if (ticket !== serial) return;
      message.textContent = t("개봉 기간과 결산 설정을 확인하세요.", "Check the opening window and recap permissions.");
      message.hidden = false;
      refresh();
    } finally {
      busy = false;
      $("annual-open").disabled = false;
    }
  }
  async function refresh() {
    if (!year) return;
    const ticket = ++serial;
    try {
      const res = await fetch("/api/rewind/edition?year=" + year, {cache:"no-store"});
      const value = await res.json();
      if (!res.ok || value.year !== year) throw Error();
      if (ticket === serial) presentEdition(value, t(true,false), enter);
    } catch {
      if (ticket === serial) presentEdition({year,status:"unavailable",opened_years:[]}, t(true,false), enter);
    }
  }
  function reset() {
    serial++;
    key = year = null;
    $("measure").onchange = null;
    $("annual-open").hidden = $("edition").hidden = message.hidden = true;
    $("archive").replaceChildren();
    $("dash-cards").replaceChildren();
    $("dash-plot").replaceChildren();
    $("peak-day").textContent = "";
  }
  let day = new Date().toDateString();
  function checkDate() {
    if (document.hidden || day === new Date().toDateString() || busy) return;
    day = new Date().toDateString();
    refresh();
  }
  document.addEventListener?.("visibilitychange",checkDate);
  window.setInterval?.(checkDate, 60000);
  function controls(p, home, recent, info) {
    key = p;
    const anchor = p || recent || localMonth();
    const y = anchor.slice(0,4);
    const m = Math.min(monthOf(anchor), y === localMonth().slice(0,4) ? monthOf(localMonth()) : 12);
    const targets = ["", y+"-"+pad(m), y+"-Q"+Math.ceil(m/3), y];
    $("nav-home").textContent = t("대시보드","Dashboard");
    $("nav-home").setAttribute("aria-current",home ? "page" : "false");
    $("switch-section").setAttribute("aria-current",home ? "false" : "page");
    $("card-label").textContent = t("회고 카드","Recap cards");
    $("intervals").setAttribute("aria-label", t("조회 기간","Period"));
    $("all-time").hidden = !home;
    const labels = t(["전체","월간","분기","연간"],["All","Month","Quarter","Year"]);
    tabs.forEach((id, i) => {
      $(id).textContent = labels[i];
      $(id).setAttribute("aria-pressed",String(i === kind(p)));
      $(id).onclick = () => { if (p !== targets[i]) select(targets[i]); };
    });
    $("prev").hidden = $("next").hidden = !p;
    if (home && p) {
      $("prev").disabled = !shift(p,-1);
      if (kind(p) === 1) $("next").disabled = p >= localMonth();
      if (kind(p) === 2) $("next").disabled = p >= localMonth().slice(0,4)+"-Q"+Math.ceil(monthOf(localMonth())/3);
      if (kind(p) === 3) $("next").disabled = y >= localMonth().slice(0,4);
    }
    if (info) {
      serial++;
      year = y;
      presentEdition(info, t(true,false), enter);
    } else if (year !== y || $("edition").hidden) {
      year = y;
      $("edition").hidden = true;
      refresh();
    }
  }

  function summary(rows, groupCount) {
    const dates = [...new Set(rows.map(r=>r.date).filter(d=>d && !d.startsWith("0000")))].sort();
    let longest = 0, run = 0, previous;
    for (const day of dates) {
      const current = Date.parse(day);
      run = current - previous === 86400000 ? run+1 : 1;
      longest = Math.max(longest,run);
      previous = current;
    }
    const cards = $("dash-cards");
    cards.replaceChildren();
    const values = [
      ["book", t("기록 수","Records"), rows.length],
      ["calendar", t("활동일","Active days"), dates.length],
      ["tiles", groupCount == null ? t("프로젝트","Projects") : t("그룹","Groups"),
        groupCount ?? new Set(rows.map(r=>r.category.slice(0,2).join("/"))).size],
      ["launch", t("최장 연속 기록","Longest streak"), longest]
    ];
    for (const [shape,title,count] of values) {
      const card = el("article","",null,cards);
      const name = el("div","",null,card);
      icon(name,shape);
      el("span","",title,name);
      el("strong","",number(count),card);
    }
    $("trend-title").textContent = t("기록 흐름","Activity");
    const measure = $("measure");
    const old = measure.value;
    measure.replaceChildren();
    measure.setAttribute("aria-label",t("그래프 지표","Chart measure"));
    el("option","",values[0][1],measure).value = "records";
    el("option","",values[1][1],measure).value = "days";
    measure.value = old || "records";
    const p = key, type = kind(p);
    const y = (p || localMonth()).slice(0,4);
    const buckets = type === 1 ? Array.from({length:new Date(Date.UTC(2000+Number(y)%400,monthOf(p),0)).getUTCDate()},
      (_,i)=>p+"-"+pad(i+1)) : type === 0 && new Set(dates.map(d=>d.slice(0,4))).size > 1
      ? [...new Set(dates.map(d=>d.slice(0,4)))] : Array.from({length:type === 2 ? 3 : 12},
        (_,i)=>(p ? y : (dates.at(-1)||localMonth()).slice(0,4))+"-"+pad((type === 2 ? monthOf(p)-2 : 1)+i));
    const title = b => type === 1 ? t(Number(b.slice(5,7))+"월 "+Number(b.slice(-2))+"일", b) : fullLabel(b);
    const renderSeries = () => {
      const counts = new Map(buckets.map(b=>[b,0]));
      const days = measure.value === "days";
      for (const d of (days ? dates : rows.map(r=>r.date))) {
        const b = d.slice(0,buckets[0].length);
        if (counts.has(b)) counts.set(b,counts.get(b)+1);
      }
      const plot = $("dash-plot");
      plot.replaceChildren();
      const peak = Math.max(0,...counts.values());
      const note = $("peak-day");
      const step = Math.max(1,Math.ceil(peak/4));
      const top = Math.max(1,Math.min(4,peak))*step;
      for (let i=0;i<=top;i+=step) el("span","dash-line",number(i),plot).style.bottom = (100*i/top)+"%";
      const detail = b => title(b) + " · " + quantity(counts.get(b), days);
      const leader = peak ? t("가장 활발한 시기","Most active")+" · "+detail(buckets.find(b=>counts.get(b)===peak)) : t("기록 없음","No records");
      note.textContent = leader;
      for (const [i,b] of buckets.entries()) {
        const n = counts.get(b), bar = el(type===1 ? "div" : "button","dash-bar",null,plot);
        bar.title = detail(b);
        bar.setAttribute("aria-label",bar.title);
        if (type !== 1) {
          bar.disabled = b > localMonth();
          bar.onclick = () => select(b);
        } else { bar.tabIndex=0; bar.setAttribute("role","img"); }
        el("i",n && peak===n ? "peak":"",null,bar).style.height = (100*n/top)+"%";
        if (type===1 ? i===0 || (i+1)%5===0 : i%Math.ceil(buckets.length/12)===0)
          el("small","",type === 1 ? String(Number(b.slice(-2))) : label(b),bar);
        bar.onfocus = bar.onpointerenter = () => {note.textContent = bar.title;};
        bar.onblur = bar.onpointerleave = () => {note.textContent = leader;};
      }
    };
    measure.onchange = renderSeries;
    renderSeries();
  }
  return {controls,summary,reset,refresh};
}
