/* Only numeric aggregates and fixed scene codes enter this player. */
function playStories(stage, cues, english = false) {
  const video = stage.querySelector("video");
  if (!video || !cues.length) return () => {};
  const t = (ko, en) => english ? en : ko;
  function add(parent, tag, cls, text) {
    const item = document.createElement(tag);
    item.className = cls;
    if (text != null) item.textContent = text;
    parent.append(item);
    return item;
  }
  const panel = add(stage, "div", "story-prompt");
  const feedback = add(stage, "span", "story-reply");
  const toggle = add(stage, "button", "story-toggle");
  panel.hidden = feedback.hidden = true;
  panel.setAttribute("role", "group");
  feedback.setAttribute("role", "status");
  let active, frame, timeout, fading, automatic = false;
  const seen = new Set();
  const names = english
    ? ["Experiment", "Measurement", "Feature", "Bug fix", "Decision", "Release", "Review"]
    : ["실험", "측정", "기능 추가", "버그 수정", "의사 결정", "배포", "검토"];
  function answer(text, picked) {
    if (!active) return;
    seen.add(active.at);
    const focused = panel.contains(document.activeElement);
    active = null;
    const finish = () => {
      panel.hidden = true;
      video.controls = true;
    };
    if (!automatic && !window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
      panel.classList.add("answered");
      picked?.classList.add("picked");
      fading = setTimeout(finish, 675);
    } else finish();
    if (focused) video.focus({preventScroll:true});
    if (text) {
      feedback.textContent = text;
      feedback.hidden = false;
      clearTimeout(timeout);
      timeout = setTimeout(() => { feedback.hidden = true; }, 2450);
    }
    video.play().catch(finish);
  }
  function ask(cue) {
    clearTimeout(fading);
    feedback.hidden = true;
    active = cue;
    video.pause();
    video.controls = false;
    // Lock on a clean frame after the transition and before the reveal.
    video.currentTime = cue.at;
    panel.replaceChildren();
    panel.className = "story-prompt prompt-" + cue.kind;
    panel.hidden = false;
    const prompt = (title) => {
      panel.setAttribute("aria-label", title);
      add(panel, "strong", "story-question", title);
    };
    if (cue.kind === "streak") {
      const calendar = add(panel, "div", "story-calendar");
      for (let i = 0; i < 21; i++) {
        const cell = add(calendar, i ? "i" : "button", "", i ? "" : "1");
        if (i && i < cue.days) {
          cell.className = "recorded";
          cell.style.transitionDelay = i * 23 + "ms";
        }
        if (!i) {
          cell.setAttribute("aria-label", t("첫날부터 달력 채우기", "Fill in the calendar from day one"));
          cell.onclick = () => answer();
        }
      }
      prompt(t("첫날을 눌러 기록을 이어보세요", "Touch day one to fill the calendar"));
    } else if (cue.kind === "overtake") {
      const [month, left, right, nextA, nextB] = cue.values;
      prompt(t(month + "월의 1위는 어느 쪽일까요?", "Who led in month " + month + "?"));
      const bars = add(panel, "div", "story-bars");
      for (const [i, count] of [left, right].entries()) {
        const option = add(bars, "button", "");
        option.style.setProperty("--amount", 100 * count / Math.max(left, right) + "%");
        add(option, "b", "", "AB"[i]);
        add(option, "span", "", t((month-1) + "월 · " + count.toLocaleString() + "건",
                                 "Month " + (month-1) + " · " + count.toLocaleString()));
        option.onclick = () => {
          [nextA, nextB].forEach((n, index) => {
            const bar = bars.children[index];
            bar.style.setProperty("--amount", 100 * n / Math.max(nextA, nextB) + "%");
            bar.querySelector("span").textContent = t(month + "월 · " + n.toLocaleString() + "건",
              "Month " + month + " · " + n.toLocaleString());
          });
          answer(i === 1 ? t("맞혔어요! B가 앞섰어요", "Correct! B took the lead")
            : t("반전이에요! B가 앞섰어요", "A twist! B took the lead"), option);
        };
      }
    } else {
      prompt(t("가장 많은 날에 기록한 활동을 골라보세요", "Which activity appeared on the most days?"));
      const choices = add(panel, "div", "story-choices");
      for (const type of cue.values) {
        const option = add(choices, "button", "", names[type]);
        option.onclick = () => answer(type === cue.answer ? t("맞혔어요!", "You got it!")
          : t("가장 자주 기록한 활동은 " + names[cue.answer], "Most frequent · " + names[cue.answer]), option);
      }
    }
    if (stage.contains(document.activeElement)) panel.querySelector("button").focus({preventScroll:true});
  }
  function check() {
    if (active || automatic || video.seeking || video.paused || video.ended) return;
    const cue = cues.find(c => !seen.has(c.at) && video.currentTime >= c.at && video.currentTime < c.at + 0.55);
    if (cue) ask(cue);
    else frame = requestAnimationFrame(check);
  }
  function play() {
    cancelAnimationFrame(frame);
    if (active) video.pause();
    else check();
  }
  function seeked() {
    if (active && Math.abs(video.currentTime - active.at) > 0.1) {
      active = null;
      panel.hidden = true;
      video.controls = true;
    }
    if (video.currentTime < 0.2) seen.clear();
    play();
  }
  function visibility() {
    if (document.hidden) video.pause();
  }
  function updateToggle() {
    toggle.textContent = automatic ? t("참여하며 보기", "Make interactive") : t("쭉 이어 보기", "Play straight through");
    toggle.setAttribute("aria-pressed", String(automatic));
  }
  updateToggle();
  toggle.onclick = () => {
    automatic = !automatic;
    updateToggle();
    if (active) answer();
    else if (automatic && video.paused) video.play().catch(() => {});
    else play();
  };
  video.addEventListener("play", play);
  video.addEventListener("seeked", seeked);
  video.addEventListener("timeupdate", play);
  document.addEventListener("visibilitychange", visibility);
  return () => {
    cancelAnimationFrame(frame);
    clearTimeout(timeout);
    clearTimeout(fading);
    document.removeEventListener("visibilitychange", visibility);
    video.removeEventListener("play", play);
    video.removeEventListener("seeked", seeked);
    video.removeEventListener("timeupdate", play);
    video.pause();
  };
}
