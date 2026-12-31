/* Only the personal player receives names. Labels always use textContent. */
function playStories(stage, cues, english = false, labels = [], captions = []) {
  const video = stage.querySelector("video");
  if (!video) return () => {};
  const t = (ko, en) => english ? en : ko;
  function add(parent, tag, cls, text) {
    const item = document.createElement(tag);
    item.className = cls;
    if (text != null) item.textContent = text;
    parent.append(item);
    return item;
  }
  const copy = captions.length ? add(stage, "div", "story-copy") : null;
  const panel = add(stage, "div", "story-prompt");
  const feedback = add(stage, "span", "story-reply");
  const tools = add(stage.parentElement, "div", "story-tools");
  tools.setAttribute("role", "group");
  tools.setAttribute("aria-label", t("영상 설정", "Playback settings"));
  panel.hidden = feedback.hidden = true;
  panel.setAttribute("role", "group");
  feedback.setAttribute("role", "status");
  let active, frame, timeout, fading, automatic = false;
  let holding = false, lastResult = -1;
  const waiting = () => Boolean(active || holding);
  const hasResults = captions.length > 2;
  const marks = labels.some(list => list.length) ? createProjectMarks() : null;
  const displayName = topic => typeof topic === "string" ? topic.replace(/^Projects\//, "")
    : topic.name || t("미분류", "Ungrouped");
  const seen = new Set();
  const names = english
    ? ["Experiment", "Measurement", "Feature", "Bug fix", "Decision", "Release", "Review"]
    : ["실험", "측정", "기능 추가", "버그 수정", "의사 결정", "배포", "검토"];
  const projects = (time) => labels[Math.floor(time / 4) - 1] || [];
  const namesBox = add(stage, "div", "story-names");
  const pins = add(stage, "div", "story-pins");
  pins.setAttribute("aria-hidden", "true");
  const fx = add(stage, "div", "story-fx");
  fx.setAttribute("aria-hidden", "true");
  const starter = add(stage, "button", "story-start", t("▶  이야기 시작", "▶  Play story"));
  const track = stage.querySelector("audio");
  let enabled = true, context, scene = -1, revealed = -1, printed = -1;
  const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const embedded = window.parent && window.parent !== window;
  const cinematic = document.body?.classList.contains("wide") || document.body?.classList.contains("portrait");
  const automaticIntro = embedded && cinematic && window.location.hash === "#intro";
  const hasControls = !cinematic;
  stage.classList.add("cover");
  if (track?.dataset?.title) add(tools, "span", "story-track", track.dataset.title);
  const next = add(tools, "button", "story-next", t("다음 이야기 →", "Next story →"));
  next.hidden = true;
  // Only fixed, local paths are used for the icons. Track titles stay plain text.
  function control(cls, label, on, off) {
    const button = add(tools, "button", cls);
    button.setAttribute("aria-label", label);
    button.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true">' +
      '<path d="' + on + '"/><path d="' + off + '"/></svg>';
    return button;
  }
  const speaker = "M11 4 5.5 9H2v6h3.5l5.5 5z ";
  const sound = control("story-sound", t("소리", "Sound"),
    speaker + "M15 8a6 6 0 0 1 0 8M18 5a10 10 0 0 1 0 14",
    speaker + "M16 9l6 6m0-6-6 6");
  const toggle = control("story-toggle", t("참여하며 보기", "Interactive playback"),
    "M7 10V5a1.6 1.6 0 0 1 3.2 0v7-4a1.6 1.6 0 0 1 3.2 0v4-2.5a1.6 1.6 0 0 1 3.2 0V13v-1.6a1.6 1.6 0 0 1 3.2 0V15q0 4-3 6H9l-6-7c-1.5-2 .6-4 2.5-2.2L7 13z",
    "M3 5l9 7-9 7zM12 5l9 7-9 7z");
  const previous = control("story-previous", t("이전 이야기","Previous story"), "M15 5l-7 7 7 7", "");
  previous.title = t("이전 이야기","Previous story");
  previous.hidden = true;
  previous.onclick = () => {
    if (!cinematic || scene <= 1 || video.seeking) return;
    const target = scene - 1;
    setHold(false);
    clearTimeout(fading);
    active = null;
    panel.hidden = feedback.hidden = true;
    lastResult = revealed = -1;
    for (const cue of cues) if (cue.at >= target * 4) seen.delete(cue.at);
    video.currentTime = target * 4;
    unlock();
    video.play().catch(paused);
  };
  function soundLabel() {
    sound.title = enabled ? t("소리 끄기", "Mute") : t("소리 켜기", "Unmute");
    sound.setAttribute("aria-pressed", String(enabled));
  }
  function unlock() {
    if (!enabled) return;
    try {
      context ??= new (window.AudioContext || window.webkitAudioContext)();
      if (context.state === "suspended") context.resume().catch(() => {});
    } catch { /* The movie and theme can still play without Web Audio. */ }
  }
  // Short filtered noise envelopes for a swipe, a tap and a paper burst.
  function hit(type) {
    if (!enabled || context?.state !== "running") return;
    const swipe = type === "swipe", pop = type === "pop";
    const seconds = swipe ? .36 : pop ? .16 : .09;
    const now = context.currentTime;
    const buffer = context.createBuffer(1, Math.ceil(context.sampleRate * seconds), context.sampleRate);
    const channel = buffer.getChannelData(0);
    for (let i = 0; i < channel.length; i++) channel[i] = Math.random() * 2 - 1;
    const node = context.createBufferSource();
    node.buffer = buffer;
    const filter = context.createBiquadFilter();
    filter.type = "bandpass";
    filter.frequency.setValueAtTime(swipe ? 380 : pop ? 2100 : 950, now);
    filter.frequency.exponentialRampToValueAtTime(swipe ? 3200 : pop ? 400 : 210, now + seconds);
    const gain = context.createGain();
    gain.gain.setValueAtTime(0, now);
    gain.gain.linearRampToValueAtTime(swipe ? .13 : .28, now + (swipe ? .12 : .005));
    gain.gain.exponentialRampToValueAtTime(.0001, now + seconds);
    node.connect(filter).connect(gain).connect(context.destination);
    node.start(now);
  }
  function setTrackRate() {
    if (track?.src) track.playbackRate = video.playbackRate;
  }
  function pauseTrack() {
    if (track?.src) track.pause();
  }
  // Waiting suspends the film timeline, leaving the music and scene motion independent.
  function interrupted() {
    if (!waiting()) pauseTrack();
  }
  function startTrack() {
    if (document.hidden || video.ended || !enabled || !track?.src || !track.paused) return;
    if (!waiting() && (video.paused || video.seeking)) return;
    track.volume = .45;
    setTrackRate();
    track.play().catch(error => {
      if (error.name !== "AbortError" && enabled && (waiting() || !video.paused)) {
        enabled = false;
        soundLabel();
      }
    });
  }
  sound.onclick = () => {
    enabled = !enabled;
    soundLabel();
    if (enabled) {
      unlock();
      startTrack();
      hit("tap");
    } else {
      pauseTrack();
      context?.suspend().catch(() => {});
    }
  };
  starter.onclick = () => {
    unlock();
    video.play().then(() => hit("tap")).catch(() => { starter.hidden = false; });
  };
  function setHold(on) {
    stopMotion();
    holding = on;
    next.hidden = !on;
    if (!on) return;
    lastResult = scene;
    clearTimeout(timeout);
    feedback.hidden = true;
    fx.replaceChildren();
    starter.hidden = true;
    video.setAttribute("aria-label", next.textContent);
    video.pause();
    if (!reduced) motionFrame = requestAnimationFrame(moveResult);
    startTrack();
  }
  function advance() {
    if (!holding) return;
    if (document.activeElement === next && next.matches(":focus-visible")) video.focus({preventScroll:true});
    setHold(false);
    unlock();
    video.play().catch(() => setHold(true));
  }
  next.onclick = advance;
  function togglePlayback() {
    if (active || !cinematic) return;
    if (holding) return advance();
    if (video.paused) starter.onclick();
    else video.pause();
  }
  function shortcut(event) {
    if (event.key === "ArrowLeft" && !previous.hidden && !event.repeat && !event.altKey && !event.ctrlKey && !event.metaKey) {
      event.preventDefault(); previous.onclick(); return;
    }
    if (!cinematic || active || event.repeat || event.altKey || event.ctrlKey || event.metaKey) return;
    if ((event.key === "Enter" && event.target === video) ||
        (event.key === " " && !event.target.closest?.("button,input,label"))) {
      event.preventDefault();
      togglePlayback();
    }
  }
  function parentCommand(event) {
    if (automaticIntro && event.source === window.parent && event.data === "a2t:toggle") togglePlayback();
  }
  function paused() {
    if (waiting()) return;
    pauseTrack();
    if (!cinematic || video.ended) return;
    starter.textContent = t("▶  이어 보기", "▶  Resume");
    starter.hidden = false;
    video.setAttribute("aria-label", t("재생", "Play"));
  }
  if (cinematic) {
    video.controls = false;
    video.setAttribute("aria-label", t("재생", "Play"));
    video.addEventListener("click", togglePlayback);
    document.addEventListener("keydown", shortcut);
    window.addEventListener("message", parentCommand);
  }
  video.addEventListener("pointerdown", unlock);
  video.addEventListener("keydown", unlock);
  soundLabel();
  function burst() {
    if (reduced) return;
    fx.replaceChildren();
    for (let i = 0; i < 28; i++) {
      const dot = add(fx, "i", "");
      const angle = i * 2.4;
      const distance = 26 + (i * 17) % 32;
      dot.style.setProperty("--x", Math.cos(angle) * distance + "cqw");
      dot.style.setProperty("--y", Math.sin(angle) * distance + "cqw");
      dot.style.setProperty("--turn", i * 71 + "deg");
    }
  }
  function projectIcon(parent, topic) {
    const id = topic.color == null ? marks.identity(topic.topic || topic) : topic;
    marks.tone(parent, id);
    marks.mark(parent, id);
  }
  function paintLabels(time) {
    const index = Math.floor(time / 4);
    if (printed === index) return;
    printed = index;
    const list = projects(time);
    const race = captions[index]?.kind === "overtake";
    namesBox.replaceChildren();
    pins.replaceChildren();
    pins.classList.toggle("cluster", list.length > 2);
    namesBox.classList.toggle("many", list.length > 2);
    namesBox.classList.toggle("pair", list.length === 2);
    namesBox.classList.toggle("race", race);
    for (const topic of list) {
      const item = add(namesBox, "span", "story-project");
      projectIcon(item, topic);
      add(item, "span", "project-name", displayName(topic));
      if (captions[index]?.values && !race) projectIcon(add(pins, "span", "story-pin"), topic);
    }
  }
  // Keep the final data fixed but integrate motion while the story clock waits.
  // Resume at that same phase through the dissolve, then reset on chapter change.
  const drawArt = copy ? createStoryArt(copy, pins, document.body.classList.contains("wide")) : null;
  let motionFrame, previousTime, motionOffset = 0;
  function stopMotion() {
    cancelAnimationFrame(motionFrame);
    previousTime = undefined;
  }
  function moveResult(now) {
    if (!holding || document.hidden || reduced) return;
    if (previousTime !== undefined) {
      motionOffset += Math.min(now - previousTime, 100) / 1000;
    }
    previousTime = now;
    const tick = video.currentTime % 4;
    drawArt(captions[scene], tick, tick + motionOffset, 1);
    motionFrame = requestAnimationFrame(moveResult);
  }
  function smooth(value) {
    const u = Math.max(0, Math.min(1, value));
    return u * u * (3 - 2 * u);
  }
  let captionIndex = -1;
  function paintCaptions(time) {
    if (!copy) return;
    const index = Math.min(captions.length - 1, Math.floor(time / 4));
    const cue = captions[index];
    const tick = time - index * 4;
    if (index !== captionIndex) {
      motionOffset = 0;
      captionIndex = index;
      copy.replaceChildren();
      copy.className = "story-copy chapter-" + cue.kind;
      copy.style.color = cue.ink;
      copy.style.setProperty("--primary", cue.primary);
      add(copy, "span", "story-chapter", "Agent2Topic　/　" + cue.chapter);
      add(copy, "span", "story-heading", cue.question);
      add(copy, "strong", "story-result", cue.answer);
      add(copy, "span", "story-detail", cue.detail);
      cue.bars?.forEach((value, i) => {
        const bar = add(copy, "span", "story-bar-label");
        const topic = projects(time)[i];
        if (topic) projectIcon(bar, topic);
        else add(bar, "strong", "", "AB"[i]).style.color = i ? cue.accent : cue.primary;
        add(bar, "span", "", value);
      });
    }
    // Reveals use film time. Only the decorative motion advances while reading a result.
    const bookend = cue.kind === "title" || cue.kind === "closing";
    const entrance = index ? smooth(tick / .48) : 1;
    const exit = index === captions.length - 1 ? 1 : smooth((4 - tick) / .46);
    drawArt(cue, tick, tick + motionOffset, smooth((tick - 1.22) / .45) * exit);
    const reveal = bookend ? 1 : smooth((tick - 1.32) / .38);
    copy.classList.toggle("revealed", reveal > 0);
    copy.style.opacity = entrance * exit;
    copy.style.setProperty("--answer-opacity", reveal);
    namesBox.style.opacity = exit * (cue.kind === "overtake" ? reveal : smooth((tick - .12) / .46));
    if (!reduced) {
      copy.style.transform = "translateY(" + ((exit - entrance) * 1.4) + "cqw)";
      copy.style.setProperty("--rise", (1 - reveal) * 1.2 + "cqw");
      namesBox.style.transform = copy.style.transform;
    }
  }
  paintCaptions(0);
  function animate() {
    const time = video.currentTime;
    if (track?.src && Number.isFinite(video.duration)) {
      // Fade against the end of the film even if the theme has looped.
      track.volume = .45 * Math.min(1, Math.max(0, (video.duration - time) / 1.65));
    }
    const index = Math.floor(time / 4);
    paintLabels(time);
    paintCaptions(time);
    if (scene !== index) {
      stage.classList.toggle("cover", index === 0);
      if (scene >= 0 && time % 4 < .35) hit("swipe");
      scene = index;
      previous.hidden = !cinematic || index <= 1 || index >= captions.length-1;
    }
    if (index && revealed !== index && time % 4 >= 1.36 && !(cinematic && video.duration - time < 4)) {
      revealed = index;
      if (time % 4 < 1.65) {
        hit("tap");
        burst();
      }
    }
  }
  function answer(text, picked) {
    if (!active) return;
    unlock();
    hit("pop");
    burst();
    seen.add(active.at);
    const focused = panel.contains(document.activeElement) && document.activeElement.matches(":focus-visible");
    active = null;
    const finish = () => {
      panel.hidden = true;
      video.controls = hasControls;
    };
    if (!automatic && !reduced) {
      panel.classList.add("answered");
      picked?.classList.add("picked");
      fading = setTimeout(finish, 650);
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
    starter.hidden = true;
    video.pause();
    video.controls = false;
    // The question window is already clear. Avoid a decoder seek for a few ms of drift.
    if (!copy || video.currentTime - cue.at > .12) video.currentTime = cue.at;
    startTrack();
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
        const topic = projects(cue.at)[i];
        const name = add(option, "b", "");
        if (topic) projectIcon(name, topic);
        add(name, "em", "", topic ? displayName(topic) : "AB"[i]);
        add(option, "span", "", t((month-1) + "월 · " + count.toLocaleString() + "건",
                                 "Month " + (month-1) + " · " + count.toLocaleString()));
        option.onclick = () => {
          [nextA, nextB].forEach((n, index) => {
            const bar = bars.children[index];
            bar.style.setProperty("--amount", 100 * n / Math.max(nextA, nextB) + "%");
            bar.querySelector("span").textContent = t(month + "월 · " + n.toLocaleString() + "건",
              "Month " + month + " · " + n.toLocaleString());
          });
          const winner = displayName(projects(cue.at)[1] || "B");
          answer((i === 1 ? t("맞혔어요! ", "Correct! ") : t("반전이에요! ", "A twist! ")) +
            winner + t(" 1위", " took the lead"), option);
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
    if (waiting() || video.seeking || video.paused || video.ended) return;
    animate();
    if (automatic) {
      frame = requestAnimationFrame(check);
      return;
    }
    const cue = cues.find(c => !seen.has(c.at) && video.currentTime >= c.at && video.currentTime < c.at + 0.55);
    if (cue) return ask(cue);
    // The final artwork is complete before the dissolve begins. No seek on resume.
    if (scene > 0 && scene < captions.length - 1 && scene !== lastResult &&
        video.currentTime % 4 >= 3.28) return setHold(true);
    frame = requestAnimationFrame(check);
  }
  function play() {
    cancelAnimationFrame(frame);
    if (!video.paused) {
      starter.hidden = true;
      if (cinematic) video.setAttribute("aria-label", t("일시정지", "Pause"));
    }
    if (waiting()) video.pause();
    else check();
  }
  function seeked() {
    feedback.hidden = true;
    if (holding) {
      setHold(false);
      if (video.paused) paused();
    }
    paintLabels(video.currentTime);
    paintCaptions(video.currentTime);
    if (active && Math.abs(video.currentTime - active.at) > 0.1) {
      active = null;
      if (video.paused) pauseTrack();
      panel.hidden = true;
      video.controls = hasControls;
    }
    if (video.currentTime < 0.2) {
      seen.clear();
      lastResult = revealed = -1;
      if (track?.src) track.currentTime = 0;
    }
    play();
  }
  function visibility() {
    if (document.hidden) {
      stopMotion();
      pauseTrack();
      video.pause();
    } else if (waiting()) {
      if (holding && !reduced) {
        stopMotion();
        motionFrame = requestAnimationFrame(moveResult);
      }
      startTrack();
    }
  }
  function ended() {
    setHold(false);
    pauseTrack();
    paintCaptions(video.currentTime);
    namesBox.replaceChildren();
    if (automaticIntro) window.parent.postMessage("a2t:wrapped-ended", "*");
    starter.textContent = t("▶  다시 보기", "▶  Replay");
    if (cinematic) video.setAttribute("aria-label", t("다시 보기", "Replay"));
    starter.hidden = false;
  }
  function updateToggle() {
    toggle.title = automatic ? t("참여하며 보기", "Make interactive") : t("쭉 이어 보기", "Play straight through");
    toggle.setAttribute("aria-pressed", String(!automatic));
  }
  toggle.hidden = !cues.length && !hasResults;
  updateToggle();
  toggle.onclick = () => {
    unlock();
    automatic = !automatic;
    updateToggle();
    if (active) answer();
    else if (holding) advance();
    else if (automatic && video.paused) video.play().catch(() => {});
    else play();
  };
  video.addEventListener("play", play);
  video.addEventListener("playing", startTrack);
  video.addEventListener("pause", paused);
  video.addEventListener("waiting", interrupted);
  video.addEventListener("seeking", interrupted);
  video.addEventListener("ratechange", setTrackRate);
  video.addEventListener("ended", ended);
  video.addEventListener("seeked", seeked);
  video.addEventListener("timeupdate", play);
  document.addEventListener("visibilitychange", visibility);
  if (automaticIntro && !document.hidden && !reduced) {
    // A sandboxed frame may have no audio activation, especially on deep links.
    // Start on a user gesture if the browser declines the soundtrack.
    if (track?.src) {
      track.volume = .45;
      track.play().then(() => {
        if (document.hidden) { pauseTrack(); return; }
        unlock();
        video.play().catch(pauseTrack);
      }).catch(() => { starter.hidden = false; });
    } else video.play().catch(() => { starter.hidden = false; });
  }
  return () => {
    stopMotion();
    cancelAnimationFrame(frame);
    clearTimeout(timeout);
    clearTimeout(fading);
    document.removeEventListener("visibilitychange", visibility);
    document.removeEventListener("keydown", shortcut);
    if (cinematic) window.removeEventListener("message", parentCommand);
    video.removeEventListener("click", togglePlayback);
    video.removeEventListener("pause", paused);
    video.removeEventListener("play", play);
    video.removeEventListener("seeked", seeked);
    video.removeEventListener("timeupdate", play);
    video.removeEventListener("pointerdown", unlock);
    video.removeEventListener("keydown", unlock);
    video.removeEventListener("playing", startTrack);
    video.removeEventListener("ratechange", setTrackRate);
    video.removeEventListener("ended", ended);
    for (const event of ["waiting", "seeking"]) video.removeEventListener(event, interrupted);
    pauseTrack();
    tools.remove();
    context?.close();
    video.pause();
  };
}
