"""Local, short-lived Codex Rewind. No journal, publication, or workspace edit endpoints."""

from datetime import date
from http.server import ThreadingHTTPServer
import os
from pathlib import Path
import re
import secrets
import threading
from urllib.parse import urlsplit
import webbrowser

from atomic_io import atomic_write_json, load_json_state
import codex_rewind
from collection_content import MODES
import recap_activity
import rewind_edition
import rewind_player
import visibility
from review_ops import DashboardLifecycle, ReviewError, ui_language_settings
from workspace_paths import (VAULT_ENV_VAR, LEGACY_VAULT_ENV_VAR, find_workspace_from_cwd,
                             resolve_active_workspace_dir)
from workspace_viewer import WorkspaceViewerHandler


ASSETS = Path(__file__).parent / "viewer_ui"
STATIC = {"/": ("instant.html", "text/html; charset=utf-8"),
          "/instant.css": ("instant.css", "text/css"),
          "/instant.js": ("instant.js", "text/javascript"),
          "/dashboard-kit.js": ("dashboard-kit.js", "text/javascript"),
          "/a2t.svg": ("a2t.svg", "image/svg+xml")}


def checked_year(year):
    if not isinstance(year, str) or not re.fullmatch("[0-9]{4}", year) or year == "0000":
        raise ValueError("Use a four-digit calendar year.")
    return year


def state_folder():
    base = os.getenv("LOCALAPPDATA" if os.name == "nt" else "XDG_STATE_HOME")
    return (Path(base) if base else Path.home() / ".local/state") / "agent2topic" / "codex-rewind"


class Preview:
    def __init__(self, home, vault, year, archived=False, storage=None, mode=None):
        self.home, self.vault, self.year = home, vault, checked_year(year)
        self.archived = archived
        self.storage = storage or state_folder()
        self.lock = threading.Lock()
        protected = self.vault_mode()
        if mode is not None and (mode not in MODES or protected not in (None, mode)):
            raise ValueError("Collection mode must match the protected workspace.")
        self.mode = mode or protected
        self.profiles = {}
        self.sessions = None
        self.screened = {}
        self.had_exclusions = False
        self.keys = {}
        self.temporary = {}

    def vault_mode(self):
        if self.vault:
            return visibility.current(self.vault).config.get("mode")
        return None

    def profile(self, mode):
        if mode not in MODES or self.mode not in (None, mode):
            raise ReviewError("Choose an available collection mode.", 409)
        if self.mode:
            return self
        with self.lock:
            if mode not in self.profiles:
                self.profiles[mode] = Preview(self.home, self.vault, self.year, self.archived,
                                              self.storage, mode)
            return self.profiles[mode]

    def options(self):
        return dict(**ui_language_settings(), mode=self.mode, archived=self.archived)

    def receipt(self, year):
        # Keep the original Work receipt path for existing offline editions.
        root = self.storage / "personal" if self.mode == "personal" else self.storage
        return root / (checked_year(year) + ".json")

    def state(self, year):
        path = self.receipt(year)
        if path.is_symlink() or path.parent.is_symlink():
            raise ValueError("Invalid receipt.")
        dates = rewind_edition.opening_dates(load_json_state(path, {}))
        if year in self.temporary:
            dates[year] = self.temporary[year]
        return rewind_edition.calendar_state(year, date.today(), dates)

    def groups(self, year):
        access = visibility.current(self.vault, details=True) if self.vault else None
        if not self.mode or (access and access.config.get("mode", self.mode) != self.mode):
            raise ReviewError("Mode unavailable", 409)
        restriction = codex_rewind.restriction(access)
        if restriction:
            self.counts = {restriction: True}
            self.screened.clear()
            return [], {}
        if self.sessions is None:
            self.sessions, self.totals = codex_rewind.scan(self.home, self.archived)
        permitted = codex_rewind.allowed(self.sessions, access)
        excluded = set()
        if access:
            excluded.update(access.config.get("topics", ()))
            excluded.update(ref for (kind, ref), choice in access.choices.items()
                            if kind == "topic" and choice == "exclude")
        if excluded or self.had_exclusions:
            # Topic keywords may change while this preview is open.
            self.screened.clear()
        self.had_exclusions = bool(excluded)
        pending = [s for s in permitted if s not in self.screened]
        accepted = set(codex_rewind.screen(pending, self.vault, self.mode, excluded_topics=excluded))
        self.screened.update((s, s in accepted) for s in pending)
        rows = [s for s in permitted if self.screened[s]]
        self.counts = dict(self.totals, screened_out=len(permitted) - len(rows))
        groups = {}
        for name, group in codex_rewind.projects(rows, year):
            identity = (year, group[0].folder, tuple(s.refs for s in group))
            if identity not in self.keys:
                self.keys[identity] = secrets.token_hex(10)
            groups[self.keys[identity]] = name, group
        return rows, groups

    def catalog(self, year):
        with self.lock:
            checked_year(year)
            if not self.mode:
                raise ReviewError("Choose a collection mode first.", 409)
            state = self.state(year)
            rows, groups = self.groups(year)
            projects = [dict(key=key, name=name, dates=[s.day for s in group])
                        for key, (name, group) in groups.items()]
            years = sorted({s.day[:4] for s in rows} | {self.year, year}, reverse=True)
            return dict(**self.options(), year=year, years=years, projects=projects,
                        edition=state, counts=self.counts, temporary=year in self.temporary)

    def play(self, payload):
        if set(payload) != {"year", "projects", "mode", "language", "auto_language"}:
            raise ValueError
        if not self.mode or self.mode != payload["mode"]:
            raise ReviewError("Mode mismatch", 409)
        year = checked_year(payload["year"])
        language = payload["language"]
        keys = payload["projects"]
        if (not isinstance(keys, list) or not keys or not all(isinstance(k, str) for k in keys)
                or len(keys) != len(set(keys)) or language not in ("ko", "en")
                or type(payload["auto_language"]) is not bool):
            raise ValueError
        with self.lock:
            if self.state(year)["status"] == "locked":
                raise ReviewError("locked", 403)
            _, groups = self.groups(year)
            if not set(keys) <= groups.keys():
                raise ReviewError("stale", 409)
            picked = []
            prefix = "프로젝트" if language == "ko" else "Project"
            used = {name for name, _ in groups.values() if name}
            selection = set(keys)
            for i, (key, (name, group)) in enumerate(groups.items(), 1):
                if key not in selection:
                    continue
                if not name:
                    name = f"{prefix} {i:02}"
                    while name in used:
                        name += "·"
                used.add(name)
                picked.append((name, group))
            stats, data = codex_rewind.edition(year, picked)
            track, music = recap_activity.theme_music(recap_activity.counts(stats))
            movie = rewind_player.render_player(data, ASSETS, product="Agent2Topic", language=language,
                                                 music=music[1] if music else None, track=track,
                                                 auto_language=payload["auto_language"], codex=True)
            # A change in permissions while rendering invalidates all affected selections.
            if groups != self.groups(year)[1]:
                raise ReviewError("stale", 409)
            state = self.state(year)
            if state["status"] == "locked":
                raise ReviewError("locked", 403)
            if state["status"] == "ready":
                try:
                    path = self.receipt(year)
                    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                    atomic_write_json(path, {year: state["today"]})
                except OSError:
                    # The opening window was checked. A read-only device can still play and export.
                    self.temporary[year] = state["today"]
            return movie


class PreviewHandler(WorkspaceViewerHandler):
    """Reuse local session lifecycle and request validation, never route to the journal."""

    def log_message(self, *_):
        pass

    def end_headers(self):
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy",
                         "default-src 'none'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
                         "img-src 'self' data:; media-src data:; connect-src 'self'; frame-src blob:; base-uri 'none'; "
                         "frame-ancestors 'none'; form-action 'none'")
        super().end_headers()

    def check(self):
        self.validate_request_security()
        host = f"127.0.0.1:{self.server.server_port}"
        if self.headers.get("Host") != host or self.headers.get("Origin", "http://" + host) != "http://" + host:
            raise ReviewError("Forbidden", 403)

    def do_GET(self):
        try:
            self.check()
            path = urlsplit(self.path).path
            if path in STATIC:
                return self.send_static(*STATIC[path])
            if path == "/watch":
                return self.serve_session_watch("instant")
            self.send_error(404)
        except (ReviewError, ValueError):
            self.send_error(403)

    def do_POST(self):
        try:
            self.check()
            if self.headers.get("X-A2T-Rewind") != "codex":
                raise ReviewError("Forbidden", 403)
            payload = self.read_json_payload()
            app = self.server.preview
            if self.path == "/options" and not payload:
                return self.send_json(app.options())
            if self.path not in ("/play", "/catalog"):
                raise ReviewError("Unknown request", 404)
            app = app.profile(payload.get("mode"))
            if self.path == "/catalog":
                if set(payload) - {"year", "mode"}:
                    raise ValueError
                return self.send_json(app.catalog(payload.get("year", app.year)))
            movie = app.play(payload)
            self.send_response(200)
            if payload["year"] in app.temporary:
                self.send_header("X-A2T-Rewind-Receipt", "temporary")
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(movie)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(movie)
        except ReviewError as exc:
            self.close_connection = True
            self.send_error_json(exc)
        except (ValueError, RuntimeError, OSError, RecursionError):
            self.send_error_json(ReviewError("unavailable", 400))


def main(args):
    if not 0 <= args.port <= 65535:
        raise ValueError("Use a port from 0 to 65535.")
    vault = None
    if args.vault_dir is not None or any(os.environ.get(k, "").strip() for k in (VAULT_ENV_VAR, LEGACY_VAULT_ENV_VAR)):
        vault = resolve_active_workspace_dir(ASSETS.parent, explicit_vault_dir=args.vault_dir)
        if not Path(vault).is_dir():
            raise ValueError("Check the configured workspace.")
    else:
        vault = find_workspace_from_cwd(os.getcwd())
    home = Path(args.codex_home or os.environ.get("CODEX_HOME") or Path.home() / ".codex").expanduser()
    app = Preview(home.resolve(), vault, args.year or str(date.today().year), args.include_archived, mode=args.mode)
    with ThreadingHTTPServer(("127.0.0.1", args.port), PreviewHandler) as server:
        server.preview = app
        lifecycle = server.dashboard_lifecycle = DashboardLifecycle()
        lifecycle.attach(server)
        url = f"http://127.0.0.1:{server.server_port}/"
        print(f"Agent2Topic · Codex Rewind {url}", flush=True)
        print("Close all Rewind tabs or press Ctrl+C to stop.", flush=True)
        if not args.no_browser:
            try:
                webbrowser.open(url)
            except (OSError, webbrowser.Error):
                print("Open the local link above.")
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            lifecycle.stop()
    return 0
