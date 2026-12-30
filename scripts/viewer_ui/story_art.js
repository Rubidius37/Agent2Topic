/* The story clock controls the reveal. Motion continues at the final value until advance. */
function createStoryArt(copy, pins, wide) {
  const canvas = document.createElement("canvas");
  canvas.className = "story-art";
  canvas.setAttribute("aria-hidden", "true");
  copy.parentElement.insertBefore(canvas, copy);
  const ctx = canvas.getContext("2d");
  const {sin, cos, PI, min, max} = Math, tau = 2 * PI;
  const white = "#fff";
  const size = wide ? 940 : 610;
  const scale = wide ? 1.02 : .65;
  const [width, height, cx, cy] = wide ? [1920, 1080, 1396, 555] : [1080, 1440, 540, 875];
  canvas.width = canvas.height = size;
  canvas.style.width = 100 * size / width + "%";
  canvas.style.left = 100 * (cx - size / 2) / width + "%";
  canvas.style.top = 100 * (cy - size / 2) / height + "%";

  function stroke(color, line) {
    ctx.strokeStyle = color;
    ctx.lineWidth = line;
    ctx.stroke();
  }
  function fill(color) {
    ctx.fillStyle = color;
    ctx.fill();
  }
  function dot(x, y, r, color) {
    ctx.beginPath();
    ctx.arc(x, y, r, 0, tau);
    fill(color);
  }
  function spark(x, y, r, color, a) {
    ctx.beginPath();
    for (let i = 0; i < 8; i++) {
      const angle = a + i * PI / 4;
      const radius = i % 2 ? r * .28 : r;
      ctx.lineTo(x + radius * cos(angle), y + radius * sin(angle));
    }
    ctx.closePath();
    fill(color);
  }
  function ring(x, y, rx, ry, angle, color, line = 4) {
    ctx.beginPath();
    ctx.ellipse(x, y, rx, ry, angle, 0, tau);
    stroke(color, line);
  }
  function segment(x, y, u, v, color, line) {
    ctx.beginPath();
    ctx.moveTo(x, y);
    ctx.lineTo(u, v);
    stroke(color, line);
  }
  function draw(cue, tick, t, opacity) {
    if (!cue.values || tick <= 1.22 || opacity <= 0) {
      canvas.hidden = true;
      return;
    }
    canvas.hidden = false;
    canvas.style.opacity = opacity;
    const {kind, values, primary, accent, ghost} = cue;
    const progress = 1 - Math.pow(1 - min(1, max(0, (tick - 1.32) / 1.2)), 3);
    const zoom = scale * (.89 + .11 * min(1, (tick - 1.22) / .45));
    ctx.resetTransform();
    ctx.clearRect(0, 0, size, size);
    ctx.translate(size / 2, size / 2);
    ctx.scale(zoom, zoom);
    ctx.lineJoin = "round";
    ctx.lineCap = "round";

    function pin(i, x, y) {
      const node = pins.children[i];
      if (!node) return;
      const enter = min(1, max(0, (tick - 2.06 - i * .08) / .38));
      node.style.left = 100 * (cx + zoom * x) / width + "%";
      node.style.top = 100 * (cy + zoom * y) / height + "%";
      node.style.opacity = enter * opacity;
      node.style.transform = "translate(-50%, -50%) scale(" + (.7 + .3 * enter) + ")";
    }
    if (kind === "streak") {
      const count = min(366, values[0]);
      const wave = v => 198 * sin(2.5 * PI * v + .58 * t) * (.6 + .4 * v);
      function curve(offset, end, color, line) {
        ctx.beginPath();
        for (let i = 0; i <= 140; i++) {
          const v = end * i / 140;
          ctx.lineTo(-382 + 764 * v, wave(v) + offset);
        }
        stroke(color, line);
      }
      for (let i = -7; i <= 7; i++) curve(i * 12, 1, ghost, 3);
      curve(0, progress, primary, 11);
      for (let i = 0; i < count; i++) {
        const v = i / max(1, count - 1);
        dot(-382 + 764 * v, wave(v), max(3, min(19, 370 / count)), v <= progress ? primary : white);
      }
      const x = -382 + 764 * progress, y = wave(progress);
      spark(x, y, 56, accent, .6 * t);
      pin(0, x, y);
    } else if (kind === "overtake") {
      const [, a, b, c, d] = values;
      for (const [i, left, right, color] of [[0,a,c,primary], [1,b,d,accent]]) {
        const y = -77 + i * 275;
        const length = 680 * (left + (right - left) * progress) / max(a,b,c,d);
        for (let j = -3; j <= 3; j++) {
          segment(-352, y + j*10, 350, y + j*10, ghost, 2);
          segment(-352, y + j*10, -352 + length, y + j*10, color, 5);
        }
        // Never vary bar lengths after the reveal. Let light travel along the bar.
        const pulse = (t * .48 + i * .5) % 1;
        ctx.globalAlpha = .85 * sin(PI * pulse);
        dot(-352 + length * pulse, y, 10, white);
        ctx.globalAlpha = 1;
        spark(-352 + length, y, 59, color, t * .7);
        dot(-352 + length, y, 14, white);
      }
    } else if (kind === "duet") {
      for (let i = 0; i < 2; i++) {
        const sign = 2*i - 1, color = i ? accent : primary;
        const x = sign * (210 - 86 * progress + 14 * sin(.85 * t));
        const y = sign * 28 * cos(.85 * t);
        for (let j = 0; j < 15; j++) {
          ring(x, y, 205 + 4*j, 315 - 7*j, sign * (.2 + .04*j + .15 * sin(t)), color);
        }
        const a = t * 2 + PI * (1 - i);
        dot(x + 248 * cos(a), y + 233 * sin(a), 26, white);
        pin(i, x, y);
      }
      spark(0, 0, 92 * progress, "#ffd458", t * .6);
    } else if (kind === "signature") {
      for (let i = 0; i < 80; i++) {
        const a = i * tau / 80 + .17 * t;
        const r = 249 + 62*cos(5*a + 2*t) + 53*sin(10*a - 4*t);
        segment(148*cos(a), 148*sin(a), r*cos(a), r*sin(a), i / 80 <= values[1] / values[2] ? primary : ghost, 11);
        dot((r+19)*cos(a), (r+19)*sin(a), 5, primary);
      }
      spark(0, 0, 110, accent, t * .5);
    } else if (kind === "crossroads") {
      const count = min(40, values[0]);
      for (let j = 0; j < 4; j++) ring(0, 0, 100 + j*78, 100 + j*78, 0, ghost, 3);
      function point(i) {
        const a = i * tau / count + t * .22;
        const r = (316 + 36 * sin(2*t + i)) * progress;
        return [r*cos(a), r*sin(a)];
      }
      for (let i = 0; i < count; i++) {
        const [x, y] = point(i);
        segment(0, 0, x, y, primary, 6);
        dot(x, y, 34, primary);
        spark(x, y, 26, white, i * tau / count + t * .22);
      }
      for (let i = 0; i < pins.children.length; i++) {
        pin(i, ...point(Math.floor(i * count / pins.children.length)));
      }
      spark(0, 0, 85, accent, -.4 * t);
    } else if (kind === "return") {
      for (let i = 0; i < 11; i++) ring(0, 0, 390-i*9, 160-i*4, -.65, ghost);
      for (let i = 0; i < 42; i++) {
        const a = t*1.9 - i*.055, x = 338*cos(a), y = 137*sin(a);
        dot(.796*x + .605*y, -.605*x + .796*y, 31 - .65*i, i ? primary : accent);
      }
      spark(0, 0, 55, white, t);
      pin(0, 14*cos(t), 12*sin(t));
    } else if (kind === "debut") {
      for (let i = 0; i < 50; i++) {
        const a = i*2.4 + t*.31, r = (157 + 5*i)*progress;
        spark(r*cos(a), r*sin(a), 8 + i%8*3, [primary,accent,ghost][i%3], a);
      }
      spark(0, 0, 179*progress, accent, .43*t);
      spark(0, 0, 93*progress, white, .43*t);
      pin(0, 12*sin(t), 10*cos(t));
    } else {
      for (let i = 0; i < 30; i++) {
        const a = i * PI / 30 + t*.38;
        ring(0, 0, 290 + 114*sin(3*a + t*.38), 168 + 29*cos(4*a - t*.38), a,
             i%5 ? ghost : primary, i%5 ? 4 : 7);
      }
      spark(0, 0, 105, primary, t * .45);
    }
  }
  canvas.hidden = true;
  return draw;
}
