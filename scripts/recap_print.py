"""Offline renderers. Inputs contain only approved text, never journal entries."""

from io import BytesIO
from pathlib import Path
import os
import threading

from recap_export import comparison_lines

MISSING = "Install agent2topic[export] for PDF and PNG output."
BLUE, NAVY, MUTED = "#315CF4", "#13284A", "#445D7D"
_FONT_LOCK = threading.RLock()


def _font(custom):
    if custom:
        choices = [Path(custom)]
    else:
        choices = [Path(os.getenv("WINDIR", "C:/Windows")) / "Fonts/malgun.ttf",
                   Path("/usr/share/fonts/truetype/nanum/NanumGothic.ttf"),
                   Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
                   Path("/System/Library/Fonts/Supplemental/Arial.ttf")]
    for font in choices:
        if font.suffix.lower() == ".ttf" and font.is_file():
            return str(font.resolve())
    raise ValueError("Supply an embeddable TrueType font with --font.")


def _lines(text, width, measure):
    """Wrap unspaced Korean as well as long identifiers, without truncation."""
    line = ""
    for char in text:
        if line and measure(line + char) > width:
            cut = line.rfind(" ")
            if cut > len(line) * .58:
                yield line[:cut]
                line = line[cut + 1:]
            else:
                yield line
                line = ""
        line = (line + char).lstrip()
    if line:
        yield line


def _checked_font(path, texts):
    import hashlib
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    family = "Recap" + hashlib.sha256(path.encode()).hexdigest()[:16]
    with _FONT_LOCK:
        try:
            if family not in pdfmetrics.getRegisteredFontNames():
                pdfmetrics.registerFont(TTFont(family, path))
            chars = pdfmetrics.getFont(family).face.charToGlyph
        except Exception as exc:
            raise ValueError("Choose a readable, embeddable TrueType font.") from exc
        if any(not chars.get(ord(c)) for text in texts for c in text if not c.isspace()):
            raise ValueError("Font lacks required glyphs. Choose a font with --font.")
    return family, chars


def document(period, cases, font=None):
    # ReportLab maintains a shared font registry. Serialize dynamic font use.
    with _FONT_LOCK:
        try:
            from reportlab.pdfgen.canvas import Canvas
            from reportlab.lib.pagesizes import A4
            from reportlab.lib.colors import HexColor
            from reportlab.pdfbase import pdfmetrics
            from pypdf import PdfReader, PdfWriter
        except ImportError as exc:
            raise RuntimeError(MISSING) from exc
        family, chars = _checked_font(_font(font), [])
        raw = BytesIO()
        page = Canvas(raw, pagesize=A4, invariant=1, pageCompression=1)
        width, height = A4

        def measure(text, size):
            return pdfmetrics.stringWidth(text, family, size)

        def line(x, top, text, size, color=NAVY):
            if any(not chars.get(ord(c)) for c in text if not c.isspace()):
                raise ValueError("Font lacks required glyphs. Choose a font with --font.")
            page.setFont(family, size)
            page.setFillColor(HexColor(color))
            page.drawString(x, height - top, text)

        def box(x, top, w, h, radius, color):
            page.setFillColor(HexColor(color))
            page.roundRect(x, height - top - h, w, h, radius, fill=1, stroke=0)

        for index, row in enumerate(cases, 1):
            box(44, 44, 7, 17, 3, BLUE)
            line(60, 57, "Agent2Topic     /     PORTFOLIO", 11, BLUE)
            line(452, 57, period, 12)
            line(44, 106, f"CASE    {index:02}", 12, MUTED)
            y = 144
            for part in _lines(row["title"], 498, lambda s: measure(s, 24)):
                line(44, y, part, 24)
                y += 32
            y += 6
            if m := row.get("comparison"):
                value, *notes = comparison_lines(m)
                rows = [s for n in notes for s in _lines(n, 458, lambda s: measure(s, 10))]
                box(44, y, width - 88, 97 + len(rows) * 15, 13, "#EDF2FF")
                line(62, y + 26, m["metric"], 12, BLUE)
                line(62, y + 63, value, min(25, 450 / measure(value, 1)), BLUE)
                for j, text in enumerate(rows):
                    line(62, y + 85 + j * 15, text, 10, MUTED)
                y += 112 + len(rows) * 15
            for key, title in (("role", "내 역할"), ("result", "결과"), ("evidence", "검증 근거")):
                line(44, y + 21, title, 11, BLUE)
                y += 45
                for text in _lines(row[key], 500, lambda s: measure(s, 13)):
                    line(44, y, text, 13)
                    y += 20
                y += 8
            if y > 790:
                raise ValueError("Shorten the approved text to fit one A4 page.")
            box(44, 783, width - 88, 1, 0, "#DCE4F2")
            line(44, 804, "Selected work", 10, MUTED)
            line(478, 804, f"{index:02}   /   {len(cases):02}", 10, MUTED)
            page.showPage()
        page.save()
        reader = PdfReader(BytesIO(raw.getvalue()))
        writer = PdfWriter()
        for source in reader.pages:
            if "/Annots" in source:
                raise ValueError("Unexpected PDF annotations.")
            writer.add_page(source)
        writer.metadata = None
        final = BytesIO()
        writer.write(final)
        return final.getvalue()


def card(period, row, font=None):
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError as exc:
        raise RuntimeError(MISSING) from exc
    path = _font(font)
    texts = [row["title"], row["role"], row["result"]]
    if comparison := row.get("comparison"):
        texts.extend([comparison["metric"], *comparison_lines(comparison)])
    try:
        _checked_font(path, texts)
    except ImportError as exc:
        raise RuntimeError(MISSING) from exc
    canvas = Image.new("RGB", (1080, 1350), "#EEF3FF")
    draw = ImageDraw.Draw(canvas)
    draw.rounded_rectangle((40, 40, 1040, 1310), radius=68, fill="white")
    draw.rounded_rectangle((70, 70, 1010, 645), radius=48, fill=BLUE)
    for i in range(6):
        x = 630 + i * 39
        draw.arc((x, 73, x + 158, 212), 100, 275, width=15, fill="#7192FF")

    def write(x, y, text, width, height, size, ink, stroke=0):
        for scale in range(size, 17, -1):
            face = ImageFont.truetype(path, scale)
            lines = list(_lines(text, width, face.getlength))
            step = int(scale * 1.42)
            if step * len(lines) <= height:
                for i, line in enumerate(lines):
                    draw.text((x, y + step * i), line, font=face, anchor="lt", fill=ink, stroke_width=stroke)
                return
        raise ValueError("Shorten the approved text to fit the card.")

    write(119, 126, period + "   /   WRAPPED", 500, 70, 34, "white", 1)
    write(119, 243, row["title"], 836, 154, 59, "white", 1)
    m = row.get("comparison")
    if m:
        value, *notes = comparison_lines(m)
        write(119, 416, m["metric"], 840, 65, 32, "#E1E9FF")
        write(119, 500, value, 836, 120, 82, "white", 1)
        write(100, 704, "    ·    ".join(notes), 876, 184, 31, MUTED)
        write(100, 915, row["result"], 876, 236, 40, NAVY, 1)
    else:
        write(119, 417, row["role"], 836, 188, 39, "#E1E9FF")
        write(100, 730, row["result"], 876, 403, 56, NAVY, 1)
    draw.line((100, 1173, 980, 1173), fill="#DBE4F4", width=3)
    write(100, 1214, "Agent2Topic", 880, 68, 35, BLUE, 1)
    output = BytesIO()
    canvas.save(output, format="PNG")
    return output.getvalue()
