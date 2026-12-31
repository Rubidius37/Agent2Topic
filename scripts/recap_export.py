"""Local, opt-in publication. Only the explicit public projection reaches renderers."""

import argparse
from collections import Counter
from html import escape
from pathlib import Path
import re
import tempfile
import unicodedata

from atomic_io import atomic_write_json, load_json_state
from collection_content import safe_reply
import visibility as vis

PUBLIC = {"title": ("public_title", 50), "role": ("public_role", 100),
          "result": ("public_copy", 160), "evidence": ("public_evidence", 100)}
COMPARISON = {"metric": 36, "before": 16, "after": 16, "unit": 12,
              "baseline": 56, "conditions": 70, "sample_size": 24, "exclusions": 48}
FORBIDDEN = re.compile(
    r"[/\\<>@#]|(?:https?|file|data|mailto|javascript):|www\.|(?:[\w-]+\.)+[a-z]{2,}\b|"
    r"\b[0-9a-f]{8,}\b|source[\s_-]*id|(?:daily_logs|topic_reviews|organizer_metadata)", re.I)


def parser(actions):
    for name, help_text in (("approve", "Preview or approve one confirmed public version."),
                            ("revoke", "Remove a public approval without changing the private case."),
                            ("export", "Preview approved text or write a new offline portfolio directory.")):
        p = actions.add_parser(name, help=help_text)
        p.add_argument("--period", dest="month", required=True, help="Credit month, quarter or year.")
        p.add_argument("--json", action="store_true", default=argparse.SUPPRESS)
        if name != "export":
            p.add_argument("--id", required=True, help="Case ID.")
            p.add_argument("--revision", type=int, required=True, help="Case version to approve or revoke.")
        if name != "revoke":
            p.add_argument("--confirm", help="Token from the matching preview. Review every field first.")
        if name == "approve":
            p.add_argument("--include-metric", action="store_true", help="Also approve the exact comparison.")
        if name == "export":
            p.add_argument("--format", choices=("html", "pdf", "cards", "movie", "mp4", "all"), default="html",
                           help="movie embeds MP4 in a standalone, responsive HTML player.")
            p.add_argument("--output", help="New directory outside the vault. Requires --confirm.")
            p.add_argument("--font", help="Local TrueType font for PDF and PNG text.")


def _text(value, limit, ids, field="public text"):
    # The field is a constant from the public allowlist. Never echo the rejected value.
    if not value.strip():
        raise ValueError(f"Missing {field}. Supply this field in 'recap review --stdin' (max {limit} characters).")
    if len(value) > limit:
        raise ValueError(f"Shorten {field} to {limit} characters or fewer.")
    plain = unicodedata.normalize("NFKC", value)
    if (not safe_reply(value) or FORBIDDEN.search(plain)
            or any(unicodedata.category(c).startswith("C") for c in plain)
            or any(sid in plain.lower() for sid in ids)):
        raise ValueError(f"Check {field} for private identifiers, links, paths or unsafe characters.")
    return value.strip()


def _project(case, include_metric, ids):
    fields = case["fields"]
    result = {name: _text(fields.get(key, ""), limit, ids, key) for name, (key, limit) in PUBLIC.items()}
    if include_metric:
        comparison = {key: _text(fields.get(key, ""), limit, ids, key)
                      for key, limit in COMPARISON.items()
                      if key not in ("sample_size", "exclusions") or fields.get(key)}
        for key in ("before", "after"):
            if not re.fullmatch(r"[+-]?[0-9]+(?:\.[0-9]+)?", comparison[key]):
                raise ValueError(f"Use a decimal number for {key}. Supply the shared unit separately.")
        result["comparison"] = comparison
    return result


def _eligible(batch, period):
    catalog, excluded = batch.catalog()
    owners = Counter(ref for sid, c in catalog.items() if sid not in excluded for ref in c["sources"])
    for sid, case in sorted(catalog.items()):
        credit = case["fields"].get("credit_period")
        if (sid in excluded or case["review_state"] != "confirmed" or credit not in period.months
                or credit > batch.through[:7] or any(owners[ref] != 1 for ref in case["sources"])):
            continue
        yield sid, case


def _token(batch, case, public):
    return vis.digest(["approval-v1", batch.policy, case["case_id"], case["revision"],
                       case["fields"], case["sources"], public])


def _approval(private, batch, sid):
    if not re.fullmatch("[a-f0-9]{8,64}", sid):
        raise ValueError("Invalid case ID.")
    return private(batch.vault, "approvals", sid + ".json")


def _read(path):
    approval = load_json_state(path, None)
    if approval is None and not path.exists():
        return {}
    if (not isinstance(approval, dict) or set(approval) != {"approved_revision", "token", "metric", "credit"}
            or type(approval["approved_revision"]) is not int or type(approval["metric"]) is not bool
            or not isinstance(approval["credit"], str) or not isinstance(approval["token"], str)):
        raise ValueError("Check the private approval file.")
    return approval


def authorize(batch, period, args, private):
    path = _approval(private, batch, args.id)
    previous = _read(path)
    if args.recap_action == "revoke":
        if previous.get("approved_revision") != args.revision or previous["credit"] not in period.months:
            raise ValueError("No matching approval to revoke.")
        path.unlink()
        return dict(status="ok", revoked=True)
    case = dict(_eligible(batch, period)).get(args.id)
    if not case:
        raise ValueError("Choose a confirmed case with current evidence and a credit_period (YYYY-MM) "
                         "in the selected period. Review it with 'recap show --id'.")
    if case["revision"] != args.revision:
        raise ValueError("Case revision changed. Check the latest revision with 'recap show --id'.")
    if batch.inspect_case(case):
        raise ValueError("Evidence changed. Check the original and review the case again before approval.")
    public = _project(case, args.include_metric, batch.entries)
    token = _token(batch, case, public)
    batch.check()
    if args.confirm is None:
        return dict(status="ok", preview=public, confirm=token, approved=previous.get("token") == token)
    if args.confirm != token or _read(path) != previous:
        raise ValueError("Approval preview changed. Review again.")
    private(batch.vault, "approvals", path.name, create=True)
    batch.check()
    atomic_write_json(path, dict(approved_revision=args.revision, token=token, metric=args.include_metric,
                                 credit=case["fields"]["credit_period"]))
    return dict(status="ok", approved_revision=args.revision)


def preview(batch, period, private):
    rows, tokens = [], []
    for sid, case in _eligible(batch, period):
        approval = _read(_approval(private, batch, sid))
        if approval.get("approved_revision") != case["revision"]:
            continue
        try:
            public = _project(case, approval["metric"], batch.entries)
        except ValueError:
            continue
        token = _token(batch, case, public)
        if (token != approval["token"] or approval["credit"] != case["fields"]["credit_period"]
                or batch.inspect_case(case)):
            continue
        rows.append(public)
        tokens.append(token)
    batch.check()
    return dict(period=period.label, cases=rows,
                confirm=vis.digest(["export-v1", period.label, tokens]) if rows else None)


def check_preview(view, token):
    if not view["cases"]:
        raise ValueError("No approved, current cases in this period. Confirm, assign credit and approve first.")
    if token != view["confirm"]:
        raise ValueError("Public preview changed. Review again before exporting.")


def comparison_lines(m):
    return (f'{m["before"]} → {m["after"]} {m["unit"]}',
            "기준 · " + m["baseline"], "조건 · " + m["conditions"],
            *(label + m[k] for k, label in (("sample_size", "표본 · "), ("exclusions", "제외 · ")) if m.get(k)))


def html_document(period, rows):
    """An offline file with no embedded state, external resources, script or raw markup."""
    contents, sections = [], []
    for i, row in enumerate(rows, 1):
        title = escape(row["title"])
        contents.append(f'<a href="#case-{i}">{i:02}　{title}</a>')
        comparison = ""
        if m := row.get("comparison"):
            value, *notes = comparison_lines(m)
            comparison = (f'<figure><figcaption>{escape(m["metric"])}</figcaption>'
                          f'<strong>{escape(value)}</strong>'
                          + "".join(f'<div>{escape(line)}</div>' for line in notes) + '</figure>')
        details = "".join(f'<li><b>{label}</b><ul><li>{escape(row[key])}</li></ul></li>'
                          for key, label in (("role", "내 역할"), ("result", "결과"), ("evidence", "검증 근거")))
        sections.append(f'<article id="case-{i}"><h2><small>{i:02}</small>{title}</h2>'
                        f'{comparison}<ul>{details}</ul></article>')
    css = """
*{box-sizing:border-box}body{margin:auto;max-width:1100px;padding:5vw;color:#142340;background:#f6f8fc;
font:16px/1.6 "Malgun Gothic",sans-serif;overflow-wrap:anywhere;word-break:keep-all}
header,small,b,figcaption{font-weight:700;color:#315cf4}h1,h2{line-height:1.32;letter-spacing:-.04em}
h1{font-size:clamp(28px,4vw,44px);margin:10px 0 30px}h2{font-size:23px;margin:0 0 20px}
small{margin-right:16px}article,details{background:white;border-radius:18px;border:1px solid #dae2f2}
article{padding:clamp(16px,3vw,34px);margin-bottom:20px;scroll-margin:20px}ul{padding:0;list-style:none}
li+li{margin-top:16px}ul ul{margin:4px 0}figure{margin:0;padding:18px;background:#ecf1ff;border-radius:14px}
strong{display:block;font-size:clamp(22px,3vw,32px);margin:4px 0}figure div,details{font-size:14px}
main{display:grid;grid-template-columns:minmax(0,1fr) 240px;gap:24px;align-items:start}
nav{grid-column:2;grid-row:1;position:sticky;top:18px;max-height:90vh;overflow:auto}
details{padding:16px}summary{cursor:pointer;font-weight:bold}a{display:block;padding-top:12px;color:#24459f}
@media(max-width:760px){main{display:block}nav{position:static;margin-bottom:12px;max-height:none}}
@media print{@page{size:A4;margin:18mm}body{padding:0;background:white}nav{display:none}main{display:block}
article{break-inside:avoid}h1{font-size:25px}h2{font-size:20px}strong{font-size:24px}}"""
    return (f'<!doctype html><html lang="ko"><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'">'
            f'<title>{period} Portfolio</title><style>{css}</style><body>'
            f'<header>Agent2Topic　/　{period}</header><h1>성과 포트폴리오</h1>'
            f'<main><nav><details open><summary>목차</summary>{"".join(contents)}</details></nav>'
            f'<div>{"".join(sections)}</div></main></body></html>').encode("utf-8")


def render(view, fmt, font=None, index=0):
    period, cases = view["period"], view["cases"]
    if fmt == "html":
        return html_document(period, cases)
    import recap_print
    if fmt == "pdf":
        return recap_print.document(period, cases, font)
    if fmt == "png" and 0 <= index < len(cases):
        return recap_print.card(period, cases[index], font)
    if fmt in ("movie", "mp4"):
        import recap_video
        video = recap_video.encode(period, cases, font)
        return recap_video.player(period, video) if fmt == "movie" else video
    raise ValueError("Unknown export.")


def write_bundle(view, args, publish, vault):
    check_preview(view, args.confirm)
    target = Path(args.output).absolute()
    if (target.exists() or target.is_symlink() or not target.parent.is_dir()
            or target.resolve().is_relative_to(vault.resolve())):
        raise ValueError("Choose a new directory outside the vault under an existing directory.")
    names = []
    with tempfile.TemporaryDirectory(dir=target.parent) as folder:
        staging = Path(folder)
        def save(name, fmt, index=0):
            (staging / name).write_bytes(render(view, fmt, args.font, index))
            names.append(name)
        for fmt in ("html", "pdf"):
            if args.format in (fmt, "all"):
                save(f"portfolio.{fmt}", fmt)
        if args.format in ("cards", "all"):
            for i in range(len(view["cases"])):
                save(f"wrapped-{i + 1:02}.png", "png", i)
        if args.format in ("movie", "mp4", "all"):
            import recap_video
            video = render(view, "mp4", args.font)
            if args.format != "movie":
                (staging / "wrapped.mp4").write_bytes(video)
                names.append("wrapped.mp4")
            if args.format != "mp4":
                (staging / "wrapped.html").write_bytes(recap_video.player(view["period"], video))
                names.append("wrapped.html")
        publish(staging, target)
    return dict(status="ok", files=names)


def execute(vault, metadata_path, period, args, monthly, private):
    from process_lock import VaultProcessLock
    import recording_queue as queue

    if args.recap_action != "export":
        with VaultProcessLock(vault, "recap-" + args.recap_action), queue.transaction(vault) as db:
            batch = monthly(vault, metadata_path, db)
            result = authorize(batch, period, args, private)
            if not result.get("preview"):
                vis.put(db, "cases_version", batch.access.cases_version + 1)
            return result
    # Do not hold the writer lock through a potentially long video encode.
    with queue._database(vault) as db:
        if db is not None:
            db.execute("BEGIN")
        batch = monthly(vault, metadata_path, db)
        view = preview(batch, period, private)
    if not view["cases"]:
        check_preview(view, None)
    if not args.output and args.confirm is None:
        return dict(status="ok", **view)
    if not args.output or not args.confirm:
        raise ValueError("Specify a new --output directory and --confirm with its preview token.")

    def publish(staging, target):
        with VaultProcessLock(vault, "recap-export"), queue.transaction(vault) as db:
            batch.check()
            current = monthly(vault, metadata_path, db)
            check_preview(preview(current, period, private), args.confirm)
            if target.exists() or target.is_symlink() or target.resolve().is_relative_to(batch.vault):
                raise ValueError("Output path has changed.")
            staging.rename(target)
    return write_bundle(view, args, publish, batch.vault)
