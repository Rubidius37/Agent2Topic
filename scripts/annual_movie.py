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


def _art(draw, center, scale, kind, values, t, primary, accent, ghost):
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

    progress = _ease((t-1.32)/1.2)
    if kind in ("title", "closing", "days", "records"):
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
    elif kind == "streak":
        count = min(values[0], 366)
        def wave(v):
            return -382+764*v, 198*sin(2.5*pi*v + .58*t) * (.6+.4*v)
        curve = [wave(i/140) for i in range(141)]
        for i in range(15):
            stroke([(x, y+12*i-84) for x, y in curve], ghost, 3)
        stroke(curve[:2+int(progress*139)], primary, 11)
        for i in range(count):
            v = i/max(1, count-1)
            circle(*wave(v), max(3, min(19, 370//count)), primary if v <= progress else WHITE)
        spark(*wave(progress), 56, accent, .6*t)
    elif kind == "overtake":
        _, a, b, c, d = values
        for i, (left, right, color) in enumerate(((a,c,primary), (b,d,accent))):
            y = -146 + i*275
            width = 680*(left+(right-left)*progress)/max(a,b,c,d)
            for j in range(7):
                stroke([(-352,y+39+j*10),(350,y+39+j*10)],ghost,2)
                stroke([(-352,y+39+j*10),(-352+width,y+39+j*10)],color,5)
            spark(-352+width,y+69,59,color,t*.7)
            circle(-352+width,y+69,14,WHITE)
    elif kind == "duet":
        for i, color in enumerate((accent,primary)):
            sign = 1-2*i
            x = sign*(210-86*progress)
            for j in range(15):
                ellipse(x, 0, 205+4*j, 315-7*j, sign*(.2+j*.04+.15*sin(t)), color, 4)
            angle = t*2 + pi*i
            circle(x + 248*cos(angle), 233*sin(angle), 26, WHITE)
        spark(0, 0, 92*progress, GOLD, t*.6)
    elif kind == "signature":
        for i in range(80):
            a = i*tau/80 + .17*t
            r = 249+62*cos(a*5+t*2)+53*sin(a*10-t*4)
            stroke([(148*cos(a),148*sin(a)),(r*cos(a),r*sin(a))],
                   primary if i/80 <= values[1]/values[2] else ghost, 11)
            circle((r+19)*cos(a), (r+19)*sin(a), 5, primary)
        spark(0, 0, 110, accent, t*.5)
    elif kind == "crossroads":
        count = min(values[0], 40)
        for j in range(4):
            ellipse(0, 0, 100+j*78, 100+j*78, 0, ghost)
        for i in range(count):
            a = i*tau/count + t*.22
            r = (316+36*sin(2*t+i))*progress
            x, y = r*cos(a), r*sin(a)
            stroke([(0,0),(x,y)],primary,6)
            circle(x, y, 34, primary)
            spark(x, y, 26, WHITE, a)
        spark(0, 0, 85, accent, -.4*t)
    elif kind == "return":
        for j in range(11):
            ellipse(0, 0, 390-j*9, 160-j*4, -.65, ghost, 4)
        for i in range(42):
            angle = t*1.9-i*.055
            x,y = 338*cos(angle), 137*sin(angle)
            circle(.796*x+.605*y, -.605*x+.796*y, 31-.65*i, primary if i else accent)
        spark(0, 0, 55, WHITE, t)
    elif kind == "debut":
        for i in range(50):
            angle = i*2.4+t*.31
            r = (157+5*i)*progress
            spark(r*cos(angle),r*sin(angle),8+i%8*3,(primary,accent,ghost)[i%3],angle)
        spark(0,0,179*progress,accent,.43*t)
        spark(0,0,93*progress,WHITE,.43*t)


_RING = [(cos(i*tau/112), sin(i*tau/112)) for i in range(113)]


def captions(stats):
    """Text for the personal HTML player, in exactly the same order as the film."""
    scenes = chapters(stats)
    year = stats["period"]
    result = []
    for kind, values in scenes:
        chapter, _, ink, primary, accent, _ = PALETTE.get(kind, PALETTE["title"])
        if kind == "title":
            lines = year, "Wrapped", f"{stats['days']:,}일의 기록, {len(scenes)-2}개의 이야기"
        elif kind == "closing":
            lines = year + "년의 기록", "올해도 수고했어요", f"{stats['days']:,}일  ·  기록 {sum(stats['months']):,}건"
        elif kind == "records":
            lines = "한 해 동안 쌓인 기록", f"{values[0]:,}건", "결산에 포함된 기록 기준"
        elif kind == "days":
            lines = "기록을 남긴 날", f"{values[0]:,}일", "같은 날짜의 기록은 한 번만 셌어요"
        else:
            lines = _caption(kind, values)
        question, answer, detail = lines
        caption = dict(kind=kind, chapter=chapter, ink=ink, primary=primary,
                       question=question, answer=answer, detail=detail)
        if kind == "overtake":
            _, a, b, c, d = values
            caption.update(accent=accent, bars=[f"{a:,} → {c:,}", f"{b:,} → {d:,}"])
        result.append(caption)
    return result


def frames(stats, layout):
    # Only the animation is compressed. The browser typesets at the display resolution.
    from PIL import Image, ImageDraw
    wide = layout == "wide"
    width, height = dimensions(layout)
    previous = None
    for kind, values in chapters(stats):
        _, bg, _, fg, secondary, ghost = PALETTE.get(kind, PALETTE["title"])
        bookend = kind in ("title", "closing")
        center = (1396, 555) if wide else (540, 784 if bookend else 875)
        scale = 1.02 if wide else (.78 if bookend else .65)
        for frame in range(RATE * SCENE_SECONDS):
            t = frame / RATE
            image = Image.new("RGB", (width, height), bg)
            if bookend or t > 1.32:
                _art(ImageDraw.Draw(image), center, scale, kind, values, t, fg, secondary, ghost)
            if frame < 14 and previous is not None:
                image = Image.blend(previous, image, _ease(frame/14))
            yield image
        previous = image
