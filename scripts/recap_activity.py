"""Animated private recap. The renderer receives counts only, never project names or entries."""

from functools import lru_cache
import math

from recap_video import W, H, FPS, _ease, encode_frames
import recap_print


def counts(data):
    return dict(period=data["period"], months=list(data["month_counts"].values()),
                first_month=int(next(iter(data["month_counts"]))[-2:]),
                days=data["active_days"], highlights=data["highlight_count"],
                projects=sorted(data["project_counts"].values(), reverse=True))


def movie(stats):
    if not sum(stats["months"]):
        raise ValueError("No activity in this period.")
    try:
        return encode_frames(_frames(**stats))
    except ImportError as exc:
        raise RuntimeError(recap_print.MISSING) from exc


def _frames(period, months, first_month, days, highlights, projects):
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
    scenes = ["title", "records"]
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
        for i in range(4 * FPS):
            t = i / FPS
            v = _ease((t - .2) / 1.28)
            bg, ink, accent = colors[scene]
            image = Image.new("RGB", (W, H), bg)
            draw = ImageDraw.Draw(image)
            text(54, 58, "Agent2Topic", 32, ink, True)
            text(635, 62, f"비공개   /   {j + 1:02}", 23, ink, True)
            if scene == "title":
                for k in range(13):
                    x = 366 + k * 18 - int(102 * _ease(t / 4))
                    y = 139 + int(math.sin(k * .22 + t) * 28) + k * 5
                    draw.ellipse([x, y, x + 536, y + 318], outline="#91ABFF", width=8)
                text(54, 354, period, 70 if len(period) == 4 else 46, ink, True)
                text(48, 507, "Wrapped", 134, ink, True)
                text(58, 724, f"기록으로 돌아보는 {len(active)}개월", 46, ink, True)
                text(58, 840, "개인용 활동 요약   ·   일지 기록 기준", 28, accent)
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
                text(55, 179, "후보가 가장 많은 프로젝트", 43, ink, True)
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
                text(56, 837, f"총 {len(projects)}개 프로젝트의 후보 비중", 32, ink)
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
            draw.rounded_rectangle((56, 1010, 56 + int(750 * (j + t / 4) / len(scenes)), 1016), 3, fill=ink)
            yield image
        previous = image
