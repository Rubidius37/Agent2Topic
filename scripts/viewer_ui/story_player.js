/* Only the personal player receives names. Labels always use textContent. */
function playStories(stage, cues, english = false, labels = []) {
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
  const projects = (time) => labels[Math.floor(time / 4) - 1] || [];
  const namesBox = add(stage, "div", "story-names");
  const fx = add(stage, "div", "story-fx");
  fx.setAttribute("aria-hidden", "true");
  const sound = add(stage, "button", "story-sound");
  const starter = add(stage, "button", "story-start", t("▶  이야기 시작", "▶  Play story"));
  const chooser = add(stage, "label", "story-music");
  const musicLabel = add(chooser, "span", "");
  chooser.title = t("이 재생에만 사용 · HTML에 저장되지 않음", "For this playback only · Not saved in HTML");
  const file = add(chooser, "input", "");
  file.type = "file";
  file.accept = "audio/*";
  let track = stage.querySelector("audio");
  let enabled = true, context, localUrl, scene = -1, revealed = -1, printed = "";
  const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  function soundLabel() {
    sound.textContent = enabled ? t("소리 켜짐", "Sound on") : t("소리 꺼짐", "Sound off");
    sound.setAttribute("aria-pressed", String(enabled));
    musicLabel.textContent = track?.src ? t("♫  음악 변경", "♫  Music") : t("♫  음악 선택", "♫  Music");
  }
  function unlock() {
    if (!enabled) return;
    try {
      context ??= new (window.AudioContext || window.webkitAudioContext)();
      if (context.state === "suspended") context.resume().catch(() => {});
    } catch { /* The movie and local audio can still play without Web Audio. */ }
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
  function syncTrack() {
    if (!track?.duration || !Number.isFinite(track.duration)) return;
    track.playbackRate = video.playbackRate;
    track.currentTime = video.currentTime % track.duration;
  }
  function pauseTrack() {
    if (track?.src) track.pause();
  }
  function startTrack() {
    if (video.paused || video.ended || video.seeking || !enabled || !track?.src) return;
    track.volume = .32;
    syncTrack();
    track.play().catch(() => {
      if (enabled && !video.paused) musicLabel.textContent = t("♫  음악 재선택", "♫  Choose music");
    });
  }
  file.onchange = () => {
    const selected = file.files[0];
    if (!selected) return;
    pauseTrack();
    if (localUrl) URL.revokeObjectURL(localUrl);
    track ??= add(stage, "audio", "");
    track.loop = true;
    track.src = localUrl = URL.createObjectURL(selected);
    track.onloadedmetadata = syncTrack;
    enabled = true;
    unlock();
    soundLabel();
    startTrack();
    file.value = "";
  };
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
  function paintLabels(time) {
    const tick = time % 4;
    const list = projects(time);
    const race = cues.some(c => c.kind === "overtake" && Math.floor(c.at/4) === Math.floor(time/4));
    const value = tick >= .46 ? list.map((label, i) => (race ? "AB"[i] + "  " : "") + label).join("   ·   ") : "";
    if (printed === value) return;
    printed = value;
    namesBox.replaceChildren();
    namesBox.classList.toggle("many", value.length > 34);
    if (value) add(namesBox, "span", "", value);
  }
  function animate() {
    const time = video.currentTime;
    const index = Math.floor(time / 4);
    paintLabels(time);
    if (scene !== index) {
      if (scene >= 0 && time % 4 < .35) hit("swipe");
      scene = index;
    }
    if (index && revealed !== index && time % 4 >= 1.36) {
      revealed = index;
      if (time % 4 < 1.65) {
        hit("tap");
        burst();
      }
    }
  }
  function answer(text, picked) {
    if (!active) return;
    hit("pop");
    burst();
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
        add(option, "b", "", projects(cue.at)[i] || "AB"[i]);
        add(option, "span", "", t((month-1) + "월 · " + count.toLocaleString() + "건",
                                 "Month " + (month-1) + " · " + count.toLocaleString()));
        option.onclick = () => {
          [nextA, nextB].forEach((n, index) => {
            const bar = bars.children[index];
            bar.style.setProperty("--amount", 100 * n / Math.max(nextA, nextB) + "%");
            bar.querySelector("span").textContent = t(month + "월 · " + n.toLocaleString() + "건",
              "Month " + month + " · " + n.toLocaleString());
          });
          const winner = projects(cue.at)[1] || "B";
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
    if (active || video.seeking || video.paused || video.ended) return;
    animate();
    if (automatic) {
      frame = requestAnimationFrame(check);
      return;
    }
    const cue = cues.find(c => !seen.has(c.at) && video.currentTime >= c.at && video.currentTime < c.at + 0.55);
    if (cue) ask(cue);
    else frame = requestAnimationFrame(check);
  }
  function play() {
    cancelAnimationFrame(frame);
    if (!video.paused) starter.hidden = true;
    if (active) video.pause();
    else check();
  }
  function seeked() {
    syncTrack();
    paintLabels(video.currentTime);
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
  toggle.hidden = !cues.length;
  updateToggle();
  toggle.onclick = () => {
    unlock();
    automatic = !automatic;
    updateToggle();
    if (active) answer();
    else if (automatic && video.paused) video.play().catch(() => {});
    else play();
  };
  video.addEventListener("play", play);
  video.addEventListener("playing", startTrack);
  video.addEventListener("pause", pauseTrack);
  video.addEventListener("waiting", pauseTrack);
  video.addEventListener("seeking", pauseTrack);
  video.addEventListener("ratechange", syncTrack);
  video.addEventListener("ended", pauseTrack);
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
    video.removeEventListener("pointerdown", unlock);
    video.removeEventListener("keydown", unlock);
    video.removeEventListener("playing", startTrack);
    video.removeEventListener("ratechange", syncTrack);
    for (const event of ["pause", "waiting", "seeking", "ended"]) video.removeEventListener(event, pauseTrack);
    pauseTrack();
    if (localUrl) URL.revokeObjectURL(localUrl);
    context?.close();
    video.pause();
  };
}
