"""Private annual film. Only counts and fixed story codes enter the pixel renderer."""
from math import cos, sin, pi, tau

from recap_activity import SCENE_SECONDS, _caption
from recap_video import _ease

RATE = 30
BLUE, WHITE, LIME, GOLD = "#315CF4", "#FFFFFF", "#CEFC76", "#FFD458"
INK = "#142650"
# Chapter label, background, type, primary ink, accent, ghost lines
PALETTE = {
    "title": ("YEAR IN REVIEW", BLUE, WHITE, LIME, GOLD, "#7692FF"),
    "streak": ("ON A ROLL", "#E7EFFF", INK, "#2352DD", "#FF7755", "#ABC1FC"),
    "overtake": ("A NEW LEADER", "#FFF0DC", "#502B22", "#C4431B", BLUE, "#FFB995"),
    "duet": ("IN TANDEM", "#152657", WHITE, "#BECFFF", "#FF8B69", "#516AB3"),
    "signature": ("YOUR SIGNATURE", "#D6F7EA", "#113F3C", "#00705B", "#FF7446", "#8FD6BC"),
    "crossroads": ("CROSSROADS", "#F3E8FF", "#371D63", "#6B35D0", "#FF7A54", "#C9A4FF"),
    "return": ("THE COMEBACK", "#17285B", WHITE, LIME, "#FFBC68", "#4D669C"),
    "debut": ("NEW ARRIVAL", "#FFF3C6", "#502B22", "#AE411C", BLUE, "#FFBB70"),
    "closing": ("A YEAR TO REMEMBER", BLUE, WHITE, LIME, GOLD, "#698CFF"),
}


def dimensions(layout):
    return {"wide": (1920, 1080), "portrait": (1080, 1440)}[layout]


def chapters(stats):
    stories = stats.get("stories") or [("records", (sum(stats["months"]),)),
                                      ("days", (stats["days"],))]
    return [("title", ()), *stories, ("closing", ())]


def _bookend(draw, center, scale, kind, t, primary, accent, ghost):
    """Geometry in a 900-pixel square. Each scene has its own path and motion."""
    cx, cy = center
    def pt(x, y):
        return cx + scale*x, cy + scale*y

    def stroke(points, color, weight=4):
        draw.line([pt(x, y) for x, y in points], fill=color,
                  width=max(1, round(weight*scale)), joint="curve")

    def circle(x, y, r, fill):
        draw.ellipse([pt(x-r, y-r), pt(x+r, y+r)], fill)

    def spark(x, y, r, color, angle=0):
        draw.polygon([pt(x+r*f*cos(angle+i*pi/4), y+r*f*sin(angle+i*pi/4))
                      for i, f in enumerate((1, .28)*4)], fill=color)

    def ellipse(x, y, rx, ry, angle, color, width=3):
        c, s = cos(angle), sin(angle)
        stroke([(x + rx*a*c - ry*b*s, y + rx*a*s + ry*b*c) for a, b in _RING], color, width)

    # Woven loops open out from the centre, then gather on the closing mark.
    end = kind == "closing"
    phase = t*.38 if not end else 1.1*_ease(t/2.9)
    for i in range(30):
        angle = i*pi/30 + phase
        r = 290 + 114*sin(3*angle + phase)
        ellipse(0, 0, r, 168+29*cos(4*angle-phase), angle,
                primary if i%5 == 0 else ghost, 7 if i%5 == 0 else 4)
    for i, color in enumerate((primary, WHITE, accent)):
        a = phase+i*tau/3
        spark(384*cos(a), 370*sin(a), 44 if not i else 26, color, -.2)
    circle(0, 0, 132, BLUE)
    for points in (((-86, 56), (-9, -76), (30, -76), (-47, 56)),
                   ((-17, 56), (38, -38), (86, 56), (47, 56), (35, 30), (23, 56))):
        draw.polygon([pt(*point) for point in points], fill=WHITE)


_RING = [(cos(i*tau/112), sin(i*tau/112)) for i in range(113)]


def _english(kind, values, year, stats, length):
    unit = "group" if stats.get("grouped") else "project"
    if kind == "title":
        return year, "Rewind", f"Through Dec 20 · {stats['days']:,} active days · {length} stories"
    if kind == "closing":
        return year + " in review", "That’s a wrap", f"{stats['days']:,} days · {sum(stats['months']):,} records"
    a = values[0]
    if kind == "streak":
        return "How long did the streak last?", f"{a} days", f"Most consecutive days on the same {unit}"
    if kind == "overtake":
        return "Who took the lead?", f"Month {a}", f"Candidates in months {a-1} and {a}"
    if kind == "duet":
        return f"Two {unit}s in tandem", f"{a} of {values[1]} days", f"Shared days for the less frequent {unit}"
    if kind == "signature":
        names = ("Experiment", "Measurement", "Feature", "Bug fix", "Decision", "Release", "Review")
        return "Your most frequent activity?", names[a], f"{values[1]} of {values[2]} active days"
    if kind == "crossroads":
        return f"{unit.title()}s in a single day", f"{a} {unit}s", f"Days with this many {unit}s · {values[1]}"
    if kind == "return":
        return "A comeback after…", f"{a} days", f"Days between records on the same {unit}"
    if kind == "debut":
        return "A late arrival", f"{values[1]:,} records", f"Recorded on {a} days since its first appearance this year"
    if kind == "records":
        return "Your year in notes", f"{a:,} records", "Records included in Rewind"
    return "Active days", f"{a:,} days", "Each date counted once"


def captions(stats, *, english=False):
    """Text for the personal HTML player, in exactly the same order as the film."""
    scenes = chapters(stats)
    year = stats["period"]
    result = []
    for kind, values in scenes:
        chapter, _, ink, primary, accent, ghost = PALETTE.get(kind, PALETTE["title"])
        if english:
            lines = _english(kind, values, year, stats, len(scenes) - 2)
        elif kind == "title":
            lines = year, "Rewind", f"12월 20일까지 · {stats['days']:,}일의 기록 · {len(scenes)-2}개의 이야기"
        elif kind == "closing":
            lines = year + "년의 기록", "올해도 수고했어요", f"{stats['days']:,}일  ·  기록 {sum(stats['months']):,}건"
        elif kind == "records":
            lines = "한 해 동안 쌓인 기록", f"{values[0]:,}건", "결산에 포함된 기록 기준"
        elif kind == "days":
            lines = "기록을 남긴 날", f"{values[0]:,}일", "같은 날짜의 기록은 한 번만 셌어요"
        else:
            lines = _caption(kind, values, grouped=stats.get("grouped", False))
        question, answer, detail = lines
        caption = dict(kind=kind, chapter=chapter, ink=ink, primary=primary,
                       question=question, answer=answer, detail=detail)
        if kind not in ("title", "closing"):
            # Only aggregate numbers enter the drawing layer. Project labels stay separate.
            caption.update(values=values, accent=accent, ghost=ghost)
        if kind == "overtake":
            _, a, b, c, d = values
            caption.update(bars=[f"{a:,} → {c:,}", f"{b:,} → {d:,}"])
        result.append(caption)
    return result


def _smooth(value):
    x = max(0.0, min(1.0, value))
    return x*x*(3 - 2*x)


def _picture(scene, layout, t):
    from PIL import Image, ImageDraw
    kind, _ = scene
    _, bg, _, fg, secondary, ghost = PALETTE.get(kind, PALETTE["title"])
    image = Image.new("RGB", dimensions(layout), bg)
    # The browser animates results on its own clock while the film waits for a click.
    if kind in ("title", "closing"):
        wide = layout == "wide"
        _bookend(ImageDraw.Draw(image), (1396, 555) if wide else (540, 784),
                 1.02 if wide else .78, kind, t, fg, secondary, ghost)
    return image


def frames(stats, layout):
    """Keep cuts and the opening and closing animations on the film timeline."""
    from PIL import Image
    scenes = chapters(stats)
    half = 11  # Frames on either side of a cut at 30 fps.
    length = SCENE_SECONDS * RATE
    for i, scene in enumerate(scenes):
        for frame in range(length):
            current = _picture(scene, layout, frame / RATE)
            if i and frame < half:
                outgoing = _picture(scenes[i-1], layout, (length + frame) / RATE)
                current = Image.blend(outgoing, current, _smooth((frame + half) / (2 * half)))
            elif i + 1 < len(scenes) and frame > length - half:
                incoming = _picture(scenes[i+1], layout, (frame - length) / RATE)
                current = Image.blend(current, incoming, _smooth((frame - length + half) / (2 * half)))
            yield current
