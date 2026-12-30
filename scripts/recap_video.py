"""Silent, self-contained Wrapped movies. No external resources or private case access."""
import base64
import hashlib
from html import escape
from io import BytesIO
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading

import recap_print

FPS = 24
W, H = 864, 1080
_BUSY = threading.BoundedSemaphore(1)


def player(period, video, *, cues=(), names=None, music=None, layout=None, track="", captions=(), english=False):
    """Offline playback. Only private activity movies can opt in to interaction."""
    title = escape(period) + (" · Rewind" if layout else " · Wrapped")
    src = base64.b64encode(video).decode("ascii")
    css = script = policy = audio = ""
    controls = "controls "
    if cues or names is not None or captions:
        if layout:
            controls = 'tabindex="0" role="button" '
        assets = Path(__file__).parent / "viewer_ui"
        css = (assets / "story_player.css").read_text(encoding="utf-8")
        code = (assets / "story_player.js").read_text(encoding="utf-8")
        if captions:
            code = (assets / "story_art.js").read_text(encoding="utf-8") + "\n" + code
        if names and any(names):
            # Include only the offline icon factory, never the rest of the viewer.
            board = (assets / "dashboard-kit.js").read_text(encoding="utf-8")
            marks, separator, _ = board.partition("// End of shared project marks.")
            if not separator:
                raise ValueError("Missing project marks in the viewer.")
            code = marks + "\n" + code
        args = json.dumps([cues, english, names or [], captions], separators=(",", ":")).replace("<", r"\u003c")
        code += f'\nplayStories(document.querySelector(".story-stage"),...{args});'
        if music:
            mime, raw = music
            encoded = base64.b64encode(raw).decode("ascii")
            audio = f'<audio loop preload="auto" data-title="{escape(track)}" src="data:{escape(mime)};base64,{encoded}"></audio>'
        digest = base64.b64encode(hashlib.sha256(code.encode("utf-8")).digest()).decode("ascii")
        policy = f"; script-src 'sha256-{digest}'"
        script = f"<script>{code}</script>"
        if captions:
            warning = "This film requires JavaScript." if english else "연말 영상의 자막과 재생에는 자바스크립트가 필요합니다."
            script += f"<noscript>{warning}</noscript>"
    lang = "en" if english else "ko"
    return (f'<!doctype html><html lang="{lang}"><meta charset="utf-8"><title>{title}</title>'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; '
            f'media-src data:; style-src \'unsafe-inline\'{policy}">'
            '<style>*{box-sizing:border-box}body{margin:0;background:#f3f6fc;display:grid;min-height:100vh;'
            'min-height:100dvh;place-items:center;font:600 15px system-ui;color:#13284a}'
            'main{width:min(100%,720px,calc((100dvh - 70px)*.8));padding:0 8px 8px}'
            'header{display:flex;justify-content:space-between;gap:8px;padding:14px 4px;flex-wrap:wrap}'
            'b{color:#315cf4}video{background:#315cf4;width:100%;display:block;aspect-ratio:4/5;'
            'border-radius:20px;box-shadow:0 12px 50px #15224921}'
            f'{css}</style><body class="{escape(layout or "")}"><main>'
            f'<header><b>Agent2Topic</b><span>{title}</span></header>'
            f'<div class="story-stage"><video {controls}playsinline muted preload="auto" aria-label="{title}" '
            f'src="data:video/mp4;base64,{src}"></video>{audio}</div></main>{script}</body></html>').encode("utf-8")


def _ease(t):
    return 1 - (1 - min(1, max(0, t))) ** 3


def _cover(period, font, count):
    from PIL import Image, ImageDraw, ImageFont
    fonts = [ImageFont.truetype(font, s) for s in (34, 106, 41)]
    for i in range(FPS * 3):
        t = i / FPS
        frame = Image.new("RGB", (W, H), recap_print.BLUE)
        draw = ImageDraw.Draw(frame)
        for n in range(10):
            x = 518 + n * 26 - round(94 * _ease(t / 2.8))
            y = -182 + n * 9
            draw.ellipse((x, y, x + 653, y + 653), outline="#819FFF", width=11)
        for j, (text, y, index) in enumerate((("Agent2Topic", 90, 0), (period, 423, 2),
                                               ("Wrapped", 505, 1), (f"{count:02}    /    Selected work", 902, 0))):
            v = _ease((t - .17 * j) / .6)
            draw.text((64, y + int(35 * (1 - v))), text, anchor="lt", font=fonts[index],
                      stroke_width=1 + (index == 1), fill=(49 + int(206 * v), 92 + int(163 * v), 244 + int(11 * v)))
        yield frame


def frames(period, cases, font):
    from PIL import Image, ImageDraw
    for image in _cover(period, font, len(cases)):
        yield image
    previous = image
    for row in cases:
        sheet = recap_print.card(period, row, font)
        with Image.open(BytesIO(sheet)) as card:
            current = card.resize((W, H), Image.Resampling.LANCZOS)
        for i in range(6 * FPS):
            if i < 15:
                shift = round(H * _ease((i + 1) / 15))
                frame = Image.new("RGB", (W, H), "white")
                frame.paste(previous, (0, -shift))
                frame.paste(current, (0, H - shift))
            else:
                frame = current.copy()
                draw = ImageDraw.Draw(frame)
                draw.rounded_rectangle((80, 938, 80 + round(704 * (i - 15) / (6 * FPS - 16)), 943),
                                       radius=2, fill=recap_print.BLUE)
            yield frame
        previous = current


def encode_frames(sequence, *, size=(W, H), fps=FPS, quality=17):
    # Only RGB pixels cross the encoder boundary. The command never contains user prose or file paths.
    ffmpeg = shutil.which("ffmpeg", path=os.pathsep.join(p for p in os.get_exec_path()
                            if os.path.isabs(p) and Path(p).resolve() != Path.cwd().resolve()))
    if not ffmpeg or Path(ffmpeg).resolve().parent == Path.cwd().resolve():
        raise ValueError("Install FFmpeg with libx264 and put it on PATH.")
    if not _BUSY.acquire(blocking=False):
        raise ValueError("A movie is already rendering. Retry after it finishes.")
    try:
        with tempfile.TemporaryDirectory() as tmp:
            command = [ffmpeg, "-v", "error", "-nostdin", "-f", "rawvideo", "-pix_fmt", "rgb24",
                       "-s", f"{size[0]}x{size[1]}", "-r", str(fps), "-i", "pipe:0", "-an", "-sn", "-map_metadata", "-1",
                       "-c:v", "libx264", "-threads", "4", "-pix_fmt", "yuv420p", "-crf", str(quality), "-preset", "veryfast",
                       "-movflags", "+faststart", "wrapped.mp4"]
            with subprocess.Popen(command, cwd=tmp, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                  stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as proc:
                watchdog = threading.Timer(180, proc.kill)
                watchdog.start()
                try:
                    for frame in sequence:
                        proc.stdin.write(frame.tobytes())
                    proc.stdin.close()
                    if proc.wait():
                        raise ValueError("FFmpeg failed to encode the movie.")
                except BrokenPipeError as exc:
                    raise ValueError("Check FFmpeg and libx264 support.") from exc
                finally:
                    watchdog.cancel()
                    if proc.poll() is None:
                        proc.kill()
            return (Path(tmp) / "wrapped.mp4").read_bytes()
    finally:
        _BUSY.release()


def encode(period, cases, font=None):
    try:
        return encode_frames(frames(period, cases, recap_print._font(font)))
    except ImportError as exc:
        raise RuntimeError(recap_print.MISSING) from exc
