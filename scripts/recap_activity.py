"""Animated private recap. The renderer receives counts only, never project names or entries."""

from functools import lru_cache
from pathlib import Path
import math

from recap_video import W, H, FPS, _ease, encode_frames, player
import recap_print
from wrapped_stories import ACTIVITIES

SCENE_SECONDS = 4
THEMES = {"orbit": "In Orbit", "prism": "Crossfade", "pulse": "Day by Day"}


def theme(stats):
    """Deterministic, local and independent of names, sessions and journal text."""
    counts = stats["projects"]
    if counts and sum(counts) and 10 * max(counts) >= 7 * sum(counts):
        return "orbit"
    if any(kind == "streak" and values[0] >= 14 for kind, values in stats.get("stories", ())):
        return "pulse"
    if len(counts) >= 3 and sum(counts) and 5 * max(counts) < 3 * sum(counts):
        return "prism"
    return "pulse"


def theme_music(stats):
    key = theme(stats)
    music = Path(__file__).parent / "viewer_ui" / (key + ".mp3")
    try:
        return THEMES[key], ("audio/mpeg", music.read_bytes())
    except OSError:
        return "", None


def _numbers(story):
    """Allow only event codes and numbers across the rendering boundary."""
    kind = story["kind"]
    if kind == "overtake":
        return kind, (story["month"], *story["before"], *story["after"])
    if kind == "signature":
        return kind, (ACTIVITIES.index(story["activity"]), story["days"], story["total"])
    fields = {"streak": ("days",), "duet": ("shared", "days"), "return": ("gap",),
              "crossroads": ("count", "occurrences"), "debut": ("days", "count")}
    return kind, tuple(story[key] for key in fields[kind])


def counts(data):
    stats = dict(period=data["period"], months=list(data["month_counts"].values()),
                 first_month=int(next(iter(data["month_counts"]))[-2:]),
                 days=data["active_days"], highlights=data["highlight_count"],
                 projects=sorted(data["project_counts"].values(), reverse=True))
    if data.get("grouped"):
        stats["grouped"] = True
    if data.get("wrapped_stories"):
        stats["stories"] = [_numbers(s) for s in data["wrapped_stories"]]
    return stats


def movie(stats, *, layout=None):
    if not sum(stats["months"]):
        raise ValueError("No activity in this period.")
    try:
        if layout:
            from annual_movie import frames, dimensions, RATE
            return encode_frames(frames(stats, layout), size=dimensions(layout), fps=RATE, quality=15)
        return encode_frames(_frames(**stats))
    except ImportError as exc:
        raise RuntimeError(recap_print.MISSING) from exc


def cues(stats):
    """Hold selected questions after the transition, before the answer appears."""
    events = []
    for i, (kind, numbers) in enumerate(stats.get("stories", ()), 1):
        at = i * SCENE_SECONDS + 0.625
        if kind == "streak":
            events.append(dict(at=at, kind=kind, days=numbers[0]))
        elif kind == "overtake":
            events.append(dict(at=at, kind=kind, values=numbers))
        elif kind == "signature":
            answer = numbers[0]
            options = sorted({answer, (answer + 2) % len(ACTIVITIES), (answer + 4) % len(ACTIVITIES)})
            events.append(dict(at=at, kind=kind, values=options, answer=answer))
    return events


def scene_names(report):
    """Personal HTML only. Do not feed titles, notes or names to the video encoder."""
    # The board derives the icon from the complete topic, before shortening its label.
    labels = report.get("topic_labels", {})
    return [[dict(topic=t, **labels[t]) if t in labels else t for t in story.get("topics", ())[:4]]
            for story in report.get("wrapped_stories", ())]


def interactive(stats, video, *, names=None, music=None, layout=None, track="", english=False):
    text = ()
    if layout:
        from annual_movie import captions
        text = captions(stats, english=english)
    return player(stats["period"], video, cues=cues(stats), names=names, music=music,
                  layout=layout, track=track, captions=text, english=english)


def _caption(kind, values, *, grouped=False):
    a = values[0]
    unit = "그룹" if grouped else "프로젝트"
    if kind == "streak":
        return "얼마나 길게 이어졌을까요?", f"{a}일 연속", f"한 {unit}에 매일 기록을 남긴 최장 기간"
    if kind == "overtake":
        return "다음 달에도 1위였을까요?", f"{a}월", f"{a-1}월과 {a}월의 두 {unit} 후보 수"
    if kind == "duet":
        return f"같은 날 등장한 두 {unit}", f"{values[1]}일 중 {a}일", "기록일이 적은 쪽을 기준으로 센 날"
    if kind == "signature":
        names = ("실험", "측정", "기능 추가", "버그 수정", "의사 결정", "배포", "검토")
        return "가장 자주 등장한 활동은?", names[a], f"기록일 {values[2]}일 중 {values[1]}일에 등장 · 7개 유형 비교"
    if kind == "crossroads":
        noun = "그룹이" if grouped else "프로젝트가"
        return f"하루에 만난 {unit}", f"최대 {a}개", f"이만큼 다양한 {noun} 등장한 날은 {values[1]}일"
    if kind == "return":
        return "다시 등장하기까지", f"{a}일 공백", f"같은 {unit}의 두 기록 사이에 비어 있던 날"
    if kind == "debut":
        return f"뒤늦게 등장한 {unit}", f"{values[1]:,}건", f"올해 처음 기록된 뒤 {a}일에 걸쳐 남긴 기록"
    raise ValueError("Unknown story.")


def _story_art(draw, text, kind, values, reveal, accent, ink, t):
    # A distinct visual motif per fact. Time continues after the number lands.
    gold, coral = "#ffb835", "#ff785c"

    def dot(x, y, radius, fill, outline=None):
        draw.ellipse((x-radius, y-radius, x+radius, y+radius), fill, outline, width=3)

    def star(x, y, r, angle=0, fill=gold):
        draw.polygon([(x + r * scale * math.cos(angle + j * math.pi/4),
                       y + r * scale * math.sin(angle + j * math.pi/4))
                      for j, scale in enumerate([1, .32] * 4)], fill)

    if kind == "overtake":
        _, a, b, c, d = values
        for k, (left, right) in enumerate(((a, c), (b, d))):
            y = 572 + k * 121
            color = accent if not k else coral
            text(54, y, "AB"[k], 37, ink, True)
            text(122, y, f"{left:,} → {right:,}", 37, ink, True)
            x = 90 + 668 * (left + (right - left) * reveal) / max(a, b, c, d)
            draw.line((66, y+74, 793, y+74), "white", 8)
            draw.line((66, y+74, x, y+74), color, 13)
            for j in range(3):
                draw.line((x-54, y+56+j*16, x-16, y+56+j*16), color, 4)
            star(x, y+74, 30, t * 2, color)
            dot(x, y+74, 8, "white")
    elif kind == "streak":
        # A day-by-day chain, wrapped around a travelling wave.
        n = max(1, min(values[0], 366))
        points = [(68 + 726*i/max(1, n-1), 675 + 74*math.sin(10*i/n + t*2)) for i in range(n)]
        if n > 1:
            draw.line(points, "white", 15, joint="curve")
        end = min(n, 1 + int(reveal*n))
        if end > 1:
            draw.line(points[:end], accent, 7, joint="curve")
        for i, (x, y) in enumerate(points):
            dot(x, y, max(2, min(17, 300//n)), accent if i < end else "white")
        star(*points[end-1], 42, t*2, coral)
    elif kind == "duet":
        for k in range(2):
            x = 432 + (1-2*k) * (245 - 124*reveal)
            for j in range(6):
                w, h = 190-j*9, 120-j*6
                draw.ellipse((x-w, 674-h, x+w, 674+h), outline=accent if k else coral, width=3)
            angle = (t*2.2+k*math.pi)
            dot(x+190*math.cos(angle), 674+120*math.sin(angle), 22, "white")
        star(432, 674, 30 + 18*reveal, t)
    elif kind == "signature":
        for i in range(72):
            x = 66+i*10
            level = .55 + .32*math.cos(i*.23 + 4*t) + .13*math.sin(i*.54-t*6)
            h = (16 + 100*level)*reveal
            color = accent if i < 72 * values[1]/max(1, values[2]) else "white"
            draw.rounded_rectangle((x, 670-h, x+7, 670+h), 3, fill=color)
        star(66+710*reveal, 670, 34, -t)
    elif kind == "crossroads":
        for i in range(min(48, values[0])):
            a = i * math.tau / min(48, values[0]) + t*.48
            x, y = 432+321*math.cos(a)*reveal, 670+104*math.sin(a)*reveal
            draw.line((432, 670, x, y), accent, 4)
            dot(x, y, 23, (coral, accent, gold)[i%3], "white")
        star(432, 670, 55, t, ink)
    elif kind == "return":
        for i in range(57):
            v = i / 56
            x, y = 74+700*v, 752-174*math.sin(math.pi*v)
            dot(x, y, 4, accent if v <= reveal else "white")
        for i in range(15, -1, -1):
            v = max(0, reveal-i*.012)
            dot(74+700*v, 752-174*math.sin(math.pi*v), 21-i, gold if i else coral)
        star(774, 750, 16+24*reveal, t, "white")
    elif kind == "debut":
        for i in range(32):
            a = i * 2.4 + t*.35
            x, y = 432 + (170+i*6)*math.cos(a)*reveal, 680+(52+i*2)*math.sin(a)*reveal
            star(x, y, 8+i%6*2, a+t, (gold, accent, coral)[i%3])
        star(432, 672, 109*reveal, t*.55, accent)
        star(432, 672, 56*reveal, t*.55, "white")


def _frames(period, months, first_month, days, highlights, projects, stories=(), grouped=False):
    from PIL import Image, ImageDraw, ImageFont
    font = recap_print._font(None)
    recap_print._checked_font(font, ["개인용 활동 요약"])

    @lru_cache(None)
    def face(size):
        return ImageFont.truetype(font, size)

    def text(x, y, value, size, color, bold=False):
        while face(size).getlength(value) > W - x - 42 and size > 14:
            size -= 1
        draw.text((x, y), value, font=face(size), fill=color, anchor="lt",
                  stroke_width=int(bold) + int(size >= 70))

    active = [(first_month + i, n) for i, n in enumerate(months) if n]
    total = sum(months)
    candidates = sum(projects)
    unit = "그룹" if grouped else "프로젝트"
    scenes = ["title"]
    if stories:
        scenes.extend(["story"] * len(stories))
    else:
        scenes.append("records")
        if candidates:
            scenes.append("share")
        if highlights:
            scenes.append("picks")
        if len(active) > 1:
            scenes.append("change")
    colors = {"title": ("#315cf4", "white", "#D8E4FF"), "records": ("#e5edff", "#172f58", "#244ddd"),
              "share": ("#fff0da", "#422310", "#a9430d"), "picks": ("#e0f6f1", "#183937", "#007956"),
              "change": ("#152959", "#FFFFFF", "#B2C7FF")}
    previous = None
    for j, scene in enumerate(scenes):
        palette = scene
        if scene == "story":
            kind, values = stories[j-1]
            question, result, detail = _caption(kind, values, grouped=grouped)
            palette = ("records", "share", "change", "picks")[(j - 1) % 4]
        for i in range(SCENE_SECONDS * FPS):
            t = i / FPS
            v = _ease((t - .2) / 1.28)
            bg, ink, accent = colors[palette]
            image = Image.new("RGB", (W, H), bg)
            draw = ImageDraw.Draw(image)
            text(54, 123, "Agent2Topic", 28, ink, True)
            text(635, 124, f"비공개   /   {j + 1:02}", 23, ink, True)
            if scene == "title":
                for k in range(13):
                    x = 366 + k * 18 - int(102 * _ease(t / 4))
                    y = 139 + int(math.sin(k * .22 + t) * 28) + k * 5
                    draw.ellipse([x, y, x + 536, y + 318], outline="#91ABFF", width=8)
                text(54, 354, period, 70 if len(period) == 4 else 46, ink, True)
                text(48, 507, "Wrapped", 134, ink, True)
                subtitle = f"내 기록 속 {len(stories)}개의 이야기" if stories else f"기록으로 돌아보는 {len(active)}개월"
                text(58, 724, subtitle, 46, ink, True)
                text(462, 841, "일지 기록 기준", 28, accent)
            elif scene == "story":
                text(54, 186, question, 50, ink, True)
                reveal = _ease((t - 1.35) / .92)
                if reveal > 0:
                    text(48, 314 + int(36 * (1-reveal)), result, 115, accent, True)
                    _story_art(draw, text, kind, values, reveal, accent, ink, t)
                    text(54, 840, detail, 32, ink)
                    text(54, 914, "결산에 포함된 기록 기준", 26, ink)
            elif scene == "records":
                text(56, 176, "일지에 남긴 기록", 45, ink, True)
                text(49, 273, f"{round(v * total):,}건", 120, accent, True)
                text(58, 454, f"기록이 있는 날  {days}일", 34, ink)
                step = 756 // len(active)
                for k, (month, n) in enumerate(active):
                    x = 60 + k * step
                    y = 856 - int(_ease((t - .2 - k * .1) / 1.24) * 240 * n / max(months))
                    draw.rounded_rectangle((x, min(y, 848), x + step * .82, 864), 10,
                                           fill=accent if n == max(months) else "#86A1FB")
                    text(x, y - 42, f"{n:,}", min(29, int((step - 6) / (len(f"{n:,}") * .62))), ink, True)
                    text(x, 890, f"{month}월", min(26, step // 3), ink)
            elif scene == "share":
                text(55, 179, f"후보가 가장 많은 {unit}", 43, ink, True)
                text(45, 310, f"{v * projects[0] / candidates * 100:.1f}%", 145, accent, True)
                text(56, 542, f"전체 후보 {candidates:,}건 중 {projects[0]:,}건", 38, ink, True)
                start = 58
                for k, n in enumerate(projects[:3] + [sum(projects[3:])]):
                    if not n:
                        continue
                    width = int(732 * n / candidates)
                    draw.rounded_rectangle((start, 697, start + int(width * v), 774), 10,
                                           fill=["#bd5319", "#ed8c51", "#fcbd83", "#f9d3b0"][k])
                    start += width + 5
                text(56, 837, f"총 {len(projects)}개 {unit}의 후보 비중", 32, ink)
            elif scene == "picks":
                text(55, 178, "다시 살펴볼 대표 후보", 47, ink, True)
                text(46, 295, f"{round(highlights * v)}건", 140, accent, True)
                for k in range(80):
                    x, y = 64 + (k % 10) * 76, 534 + (k // 10) * 44
                    draw.rounded_rectangle((x, y, x + 57, y + 28), 11, fill=accent if k < v * 80 else "#BDE8DD")
                text(58, 930, "후보는 검토 후 실적으로 확정할 수 있어요.", 27, ink)
            else:
                text(54, 177, "월별 기록의 변화", 52, ink, True)
                for k, (month, n) in enumerate((active[0], active[-1])):
                    y = 330 + 234 * k
                    text(58, y + 53, f"{month}월", 48, accent, True)
                    text(245, y, f"{round(n * _ease((t - .2 - k * .26) / 1.4)):,}건", 113, ink, True)
                text(58, 819, "기록이 있는 첫 달과 마지막 달을 비교했습니다.", 29, accent)
                text(58, 901, period + "    /    WRAPPED", 28, ink, True)
            if i < 12 and previous is not None:
                offset = int(W * _ease(i / 12))
                slide = image.copy()
                slide.paste(previous, (-offset, 0))
                slide.paste(image, (W - offset, 0))
                image = slide
            draw = ImageDraw.Draw(image)
            width = int(750 * (j + t / SCENE_SECONDS) / len(scenes))
            draw.rounded_rectangle((56, 1010, 56 + width, 1016), 3, fill=ink)
            yield image
        previous = image
