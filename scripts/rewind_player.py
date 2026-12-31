"""Render a self-contained, private Rewind from the edition's display fields only."""

from base64 import b64encode
from hashlib import sha256
import json
import re


def render_player(result, assets, *, product, language, music=None, track="", auto_language=False, sessions=False):
    period = result["period"]
    if language not in ("ko", "en") or not re.fullmatch("[0-9]{4}", period):
        raise ValueError("Invalid edition")
    if product not in ("Log2Topic", "Agent2Topic"):
        raise ValueError("Invalid product")

    def read(name):
        return (assets / name).read_text(encoding="utf-8")

    marks, separator, _ = read("dashboard-kit.js").partition("// End of shared project marks.")
    if not separator:
        raise ValueError("Missing project marks")
    data = {key: result[key] for key in (
        "period", "active_days", "topic_count", "record_count", "calendar_days", "leaders", "book_pages",
        "grouped", "topic_labels"
    ) if key in result}
    data["stories"] = [{k: story[k] for k in ("kind", "topics", "evidence")}
                       for story in result["stories"]]
    data.update(product=product, track=track, auto_language=auto_language)
    if sessions:
        data["sessions"] = True
    payload = json.dumps(data, ensure_ascii=True, separators=(",", ":")).replace("<", r"\u003c")
    script = marks + "\n" + read("offline.js") + "\nplayRewind(" + payload + ");"
    digest = b64encode(sha256(script.encode("utf-8")).digest()).decode("ascii")
    audio = ""
    if music:
        encoded = b64encode(music).decode("ascii")
        audio = f'<audio loop preload="auto" src="data:audio/mpeg;base64,{encoded}"></audio>'
    return (f'<!doctype html><html lang="{language}"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">'
            '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; '
            f'script-src \'sha256-{digest}\'; style-src \'unsafe-inline\'; media-src data:; '
            'img-src data:; base-uri \'none\'; form-action \'none\'">'
            f'<title>{product} · {"Agent Rewind" if product == "Agent2Topic" else "Rewind"} {period}</title><style>{read("rewind-player.css")}</style>'
            f'</head><body>{read("rewind-player.html")}{audio}<script>{script}</script></body></html>'
            ).encode("utf-8")
