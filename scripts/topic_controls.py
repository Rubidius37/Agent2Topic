"""Local-only management of recap eligibility, visibility and confirmed erasure."""

from collections import defaultdict
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import re
import sys

import collection_policy as policy
import hierarchical_classifier as hc
import privacy_cleanup as cleanup
from process_lock import ProcessLockUnavailable, VaultProcessLock
import recording_queue as queue
import visibility as vis


DESTRUCTIVE = ("delete", "delete-block", "detach")
ACTIONS = ("inspect", "exclude", "include", "block", "unblock", *DESTRUCTIVE)


def parser(sub):
    p = sub.add_parser("privacy", help="Manage topics, sessions, recap inclusion and confirmed deletion locally.")
    p.add_argument("action", choices=("list", *ACTIONS, "resume"), nargs="?")
    group = p.add_mutually_exclusive_group()
    group.add_argument("--topic", help="Topic path including all descendants.")
    group.add_argument("--session-ref", help="Opaque reference from privacy list.")
    group.add_argument("--current-session", action="store_true")
    group.add_argument("--id", help="Source ID for recap inclusion, exclusion or deletion.")
    p.add_argument("--confirm", help="Apply the exact deletion preview identified by this token.")
    p.add_argument("--json", action="store_true")


def refresh(vault):
    """Called only by a lock owner. No new copies of the original logs."""
    vault = Path(vault).resolve()
    state = cleanup.state_dir(vault)
    cleanup.invalidate_private(vault)
    preview = hc.load_metadata(str(state / hc.DEFAULT_METADATA_FILE))
    preserved = cleanup.preserved_documents(vault, preview, hc.DEFAULT_OUTPUT_DIR, hc.DEFAULT_REVIEW_DIR)
    for root, marker in ((hc.DEFAULT_OUTPUT_DIR, hc.AUTO_GENERATED_SUBJECT),
                         (hc.DEFAULT_REVIEW_DIR, hc.AUTO_GENERATED_REVIEW)):
        hc.cleanup_generated_root(str(vault), root, preserved, marker, strict=True)
    if preserved:
        hc.atomic_write_json(str(state / hc.DEFAULT_METADATA_FILE), {"preserved": sorted(preserved)})
    else:
        (state / hc.DEFAULT_METADATA_FILE).unlink(missing_ok=True)
    if not (vault / "Daily_Logs").is_dir() and not (state / "organizer_metadata.json").exists():
        return
    list(cleanup.files(vault / "Daily_Logs"))
    with redirect_stdout(io.StringIO()):
        result = hc._main_unlocked([
            "--vault-dir", str(vault), "--production", "--output-dir", "Subject",
            "--review-dir", "Topic_Reviews", "--metadata-file", "organizer_metadata.json",
            "--no-persist-source-ids",
        ], privacy_cleanup=True)
    if result:
        raise RuntimeError("Privacy policy saved. Check the workspace before refreshing the index.")


def refresh_if_idle(vault):
    try:
        with VaultProcessLock(vault, "privacy-refresh"):
            refresh(vault)
    except ProcessLockUnavailable:
        # A stale visibility stamp prevents reads until the next successful update.
        pass


def scope(args):
    if args.topic:
        return "topic", policy.topic(args.topic)[-1]
    if args.current_session:
        sessions = policy._sessions()
        if len(sessions) != 1:
            raise ValueError("Use a single session reference from privacy list.")
        return "session", sessions[0]
    if args.session_ref and policy._ids([args.session_ref]):
        return "session", args.session_ref
    if args.id and re.fullmatch("[a-f0-9]{8,64}", args.id):
        return "source", args.id
    raise ValueError("Choose --topic, --session-ref, --current-session or --id.")


def overview(inv):
    state = inv.state
    sessions = set(policy._sessions()) | set(state.config.get("sessions", []))
    sessions.update(ref for kind, ref in state.choices if kind == "session")
    topics = set(inv.tree.nodes)
    groups = defaultdict(list)
    for record in inv.records.values():
        if record.session:
            sessions.add(record.session)
            groups["session", record.session].append(record)
        keys = set()
        for p in record.categories:
            topics.update(tuple(p[:i]) for i in range(1, len(p) + 1))
            keys.update(vis.prefixes(p))
        for key in keys:
            groups["topic", key].append(record)

    def item(kind, label, refs):
        ref = refs[-1]
        members = groups[kind, ref]
        blocked = state.config.get(kind + "s", ())
        choices = [state.choices.get((kind, prefix)) for prefix in refs]
        return dict(kind=kind, value=label, count=len(members), blocked=bool(set(refs).intersection(blocked)),
                    direct_block=ref in blocked, choice=choices[-1], inherited_exclusion="exclude" in choices[:-1],
                    visible=sum(not r.hidden(state) for r in members),
                    recap=sum(r.eligible(state) for r in members))

    rows = [item("session", s, [s]) for s in sorted(sessions)]
    for p in sorted(topics):
        if p:
            rows.append(item("topic", "/".join(p), vis.topic_keys(p)))
    return dict(status="ok", current_sessions=policy._sessions(), protected=bool(state.config),
                unknown_sessions=sum(not r.session for r in inv.records.values()),
                unidentified=inv.unidentified, scopes=rows)


def _menu(args, listing):
    print("Inspect · Exclude from recap · Include · Block · Unblock · Delete · Delete and block · Detach")
    for i, row in enumerate(listing["scopes"], 1):
        print(i, row["kind"], row["value"], "blocked" if row["blocked"] else "",
              "excluded by parent" if row["inherited_exclusion"] else row["choice"] or "",
              f"visible {row['visible']}/{row['count']}, recap {row['recap']}")
    choice = input("Scope number (Enter to exit)> ").strip()
    if not choice:
        return False
    if not choice.isdigit() or not 1 <= int(choice) <= len(listing["scopes"]):
        raise ValueError("Invalid scope number.")
    row = listing["scopes"][int(choice) - 1]
    setattr(args, "topic" if row["kind"] == "topic" else "session_ref", row["value"])
    args.action = input(" / ".join(ACTIONS) + "> ").strip()
    if args.action not in ACTIONS:
        raise ValueError("Invalid action.")
    return True


def execute(vault, args):
    vault = Path(vault).resolve()
    if args.action in ("resume", "list", None) and (
            args.topic or args.session_ref or args.current_session or args.id or args.confirm):
        raise ValueError("Choose an action for the selected scope.")
    if args.action == "resume":
        with VaultProcessLock(vault, "privacy-resume"):
            return cleanup.finish(vault, refresh)
    with queue._database(vault) as db:
        if vis.get(db, "job"):
            raise RuntimeError("Cleanup pending. Run 'a2t privacy resume'.")
        inv = cleanup.Inventory(vault, db)
    interactive = not args.action and not args.json and sys.stdin.isatty()
    if not args.action or args.action == "list":
        listing = overview(inv)
        if not interactive or not _menu(args, listing):
            return listing
    kind, ref = scope(args)
    action = args.action
    if args.confirm and action not in DESTRUCTIVE:
        raise ValueError("--confirm is only for a deletion or detachment preview.")
    if kind == "source" and action in ("block", "unblock", "delete-block"):
        raise ValueError("Block a session or topic.")
    if action == "detach" and kind != "topic":
        raise ValueError("Only a topic can be detached.")
    if action == "inspect":
        return dict(status="ok", records=[
            dict(id=r.sid, topics=["/".join(p) for p in r.categories], session_ref=r.session,
                 hidden=r.hidden(inv.state),
                 choice=inv.state.choices.get(("source", r.sid)),
                 recap=r.eligible(inv.state))
            for r in inv.records.values() if r.matches(kind, ref)])
    if action in DESTRUCTIVE and not args.confirm:
        job, token = cleanup.plan(inv, action, kind, ref)
        preview = dict(status="preview", action=action, **job["impacts"], confirm=token)
        if not interactive:
            return preview
        print(json.dumps(preview, ensure_ascii=False, indent=2))
        args.confirm = input("Type the preview token to apply, Enter to cancel> ").strip()
        if not args.confirm:
            return dict(status="cancelled")

    with VaultProcessLock(vault, "privacy-" + action):
        with queue.transaction(vault) as db:
            if vis.get(db, "job"):
                raise RuntimeError("Cleanup pending. Run 'a2t privacy resume'.")
            if action in DESTRUCTIVE:
                inv = cleanup.Inventory(vault, db)
                job, token = cleanup.plan(inv, action, kind, ref)
                if token != args.confirm:
                    raise ValueError("Scope, content or policy changed. Preview again.")
                if not (job["edits"] or job["pending"] or action == "delete-block"):
                    raise ValueError("No matching records.")
                cleanup.begin(db, inv, job, args.topic)
            elif action in ("block", "unblock"):
                policy.configure(vault, action + "-" + kind, path=args.topic, db=db,
                                 session_ref=ref if kind == "session" else None)
            else:
                if kind == "source" and ref not in inv.records:
                    raise ValueError("Unknown source.")
                vis.initialize(db)
                db.execute("INSERT OR REPLACE INTO privacy_rules VALUES (?,?,?)", (kind, ref, action))
                vis.put(db, "choices_version", vis.get(db, "choices_version", 0) + 1)
        if action in DESTRUCTIVE:
            return cleanup.finish(vault, refresh)
        if action in ("block", "unblock"):
            refresh(vault)
        else:
            cleanup.invalidate_private(vault)
    return dict(status="ok", action=action, scope=kind)
