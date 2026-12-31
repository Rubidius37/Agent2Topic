"""Read-only local web viewer for browsing Workspace folder trees and rendered Markdown."""

import argparse
from hashlib import sha256
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
import os
import posixpath
import re
from pathlib import Path
import sys
import threading
import time
import urllib.parse
import webbrowser
import visibility
import dashboard_groups
import dashboard_scope
import career_cases
import recap
import rewind_edition
import hierarchical_classifier as hc

from atomic_io import filesystem_path
from document_utils import normalize_rel_path, source_date_key
from hierarchical_classifier import count_daily_markdown_files, load_metadata
from review_ops import (
    DASHBOARD_CLOSE_GRACE_SECONDS,
    DASHBOARD_SESSION_ID_RE,
    DashboardLifecycle,
    clean_source_preview,
    locate_source_unit,
    ReviewError,
    is_allowed_local_host,
    is_local_origin,
    ui_language_settings,
    run_production_classifier,
)
from workspace_paths import resolve_workspace_dir, resolve_workspace_state_dir


SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_VAULT_DIR = resolve_workspace_dir(SCRIPT_DIR)
STATIC_DIR = os.path.join(SCRIPT_DIR, "viewer_ui")
MAX_REQUEST_BYTES = 16 * 1024

ALLOWED_ASSET_EXTENSIONS = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".svg": "image/svg+xml",
    ".bmp": "image/bmp",
    ".ico": "image/x-icon",
}


def resolve_safe_workspace_path(vault_dir, rel_path):
    cleaned = normalize_rel_path(str(rel_path or "")).lstrip("/")
    if not cleaned or cleaned.startswith(".."):
        raise ReviewError("Invalid workspace path.", HTTPStatus.BAD_REQUEST)
    parts = [p for p in cleaned.split("/") if p and p != "."]
    if any(p == ".." for p in parts):
        raise ReviewError("Path traversal is not allowed.", HTTPStatus.FORBIDDEN)
    vault_real = os.path.realpath(vault_dir)
    target_real = os.path.realpath(os.path.join(vault_real, *parts))
    try:
        inside = os.path.commonpath([target_real, vault_real]) == vault_real
    except ValueError:
        inside = False
    if not inside:
        raise ReviewError("Path is outside the workspace.", HTTPStatus.FORBIDDEN)
    normalized = normalize_rel_path(os.path.relpath(target_real, vault_real))
    return target_real, normalized


def _build_dir_tree(vault_real, current_dir, sort_descending=False, allowed=None):
    if os.path.realpath(current_dir) != os.path.abspath(current_dir):
        return [], 0
    entries = []
    if not os.path.isdir(filesystem_path(current_dir)):
        return entries, 0

    try:
        names = os.listdir(filesystem_path(current_dir))
    except OSError:
        return entries, 0

    subdirs = []
    files = []
    for name in names:
        if name.startswith("."):
            continue
        full = os.path.join(current_dir, name)
        if os.path.realpath(full) != os.path.abspath(full):
            continue
        if os.path.isdir(filesystem_path(full)):
            subdirs.append((name, full))
        elif os.path.isfile(filesystem_path(full)) and name.casefold().endswith(".md"):
            files.append((name, full))

    subdirs.sort(key=lambda item: item[0].casefold(), reverse=sort_descending)
    if sort_descending:
        files.sort(
            key=lambda item: (
                source_date_key(item[0]),
                item[0].casefold(),
            ),
            reverse=True,
        )
    else:
        files.sort(
            key=lambda item: (
                0 if item[0].startswith(("[종합 리뷰]", "[Summary Review]")) else 1,
                item[0].casefold(),
            )
        )

    total_files = 0
    for name, full in subdirs:
        children, count = _build_dir_tree(vault_real, full, sort_descending=sort_descending, allowed=allowed)
        if count > 0:
            rel = normalize_rel_path(os.path.relpath(full, vault_real))
            entries.append(
                {
                    "type": "folder",
                    "name": name,
                    "path": rel,
                    "count": count,
                    "children": children,
                }
            )
            total_files += count

    for name, full in files:
        rel = normalize_rel_path(os.path.relpath(full, vault_real))
        if allowed is not None and rel not in allowed:
            continue
        entries.append(
            {
                "type": "file",
                "name": name,
                "path": rel,
                "date": source_date_key(rel) if rel.startswith("Daily_Logs/") else None,
            }
        )
        total_files += 1

    return entries, total_files


def _first_file_in_nodes(nodes):
    for node in nodes:
        if node.get("type") == "file":
            return node.get("path")
        if node.get("type") == "folder":
            found = _first_file_in_nodes(node.get("children", ()))
            if found:
                return found
    return None


def _review_entries(metadata, sections):
    """Keep one row per flagged entry, including those with missing documents."""
    pending = [
        (sid, entry)
        for sid, entry in metadata.get("entries", {}).items()
        if isinstance(entry, dict) and entry.get("needs_review")
    ]
    if not pending:
        return []

    # Only offer links from the actual file tree, never arbitrary metadata paths.
    def file_paths(nodes):
        for node in nodes:
            if node["type"] == "file":
                yield node["path"]
            else:
                yield from file_paths(node["children"])

    available = set(file_paths(sections))
    rows = []
    for sid, entry in pending:
        generated = entry.get("generated_paths", [])
        if not isinstance(generated, list):
            generated = []
        paths = (normalize_rel_path(path) for path in generated if isinstance(path, str))
        source = normalize_rel_path(str(entry.get("source_path") or ""))
        # A subject document isolates the entry. Prefer it over a multi-entry log.
        target = next((p for p in paths if p.startswith("Subject/") and p in available), None)
        if not target and source.startswith("Daily_Logs/") and source in available:
            target = source
        rows.append({
            "source_id": sid,
            "title": str(entry.get("source_heading") or sid),
            "date": source_date_key(source),
            "path": target,
        })
    return sorted(rows, key=lambda row: row["date"], reverse=True)


def _access(vault_dir, metadata=None, *, details=False):
    try:
        return visibility.current(vault_dir, metadata, details=details)
    except RuntimeError as exc:
        raise ReviewError("Privacy settings require a refresh.", HTTPStatus.FORBIDDEN) from exc


def _home_row(state, sid, entry):
    # Reading a document and including it in a career recap are separate choices.
    if not dashboard_scope.visible(state, sid, entry):
        return None
    title = entry.get("source_heading") or ""
    category = dashboard_groups.category(entry)
    return dict(source_id=sid, title=title, date=entry.get("date") or "", category=category)


def read_workspace_source(vault_dir, sid):
    """Read just one unchanged indexed unit, never a surrounding daily file."""
    try:
        index = Path(resolve_workspace_state_dir(SCRIPT_DIR, vault_dir)) / "organizer_metadata.json"
        metadata = load_metadata(str(index))
        state = _access(vault_dir, metadata)
        version = state.revision + state.choices_version + state.cases_version
        entry = metadata["entries"][sid]
        if not _home_row(state, sid, entry):
            raise ValueError()
        path = entry["source_path"]
        _, normalized = resolve_safe_workspace_path(vault_dir, path)
        if normalized != path or not path.startswith("Daily_Logs/") or not path.endswith(".md"):
            raise ValueError()
        tree = hc.parse_rules_from_markdown(Path(vault_dir) / "Classification_Rules.md")
        if tree.errors:
            raise ValueError()
        *_, unit = locate_source_unit(vault_dir, tree, sid, entry, parse_cache={"visibility": state})
        if (hc.source_unit_fingerprint(unit) != entry["source_fingerprint"]
                or list(unit.heading_path) != entry.get("source_heading_path")
                or visibility.revision(vault_dir) != version):
            raise ValueError()
        return dict(visibility=version, path=path, content=clean_source_preview(unit.content))
    except (KeyError, ValueError, RuntimeError, ReviewError, OSError):
        raise ReviewError("Source unavailable. Check the index.", HTTPStatus.NOT_FOUND) from None


def _local_cli(vault):
    """Quote the active directory for the local shell. Never interpolate it in JS."""
    if not vault.isprintable() or any(c in vault for c in "‘’‚‛"):
        return {}
    windows = os.name == "nt"
    quoted = vault.replace("'", "''" if windows else "'\"'\"'")
    return dict(cli=f"a2t --vault-dir '{quoted}'", shell="powershell" if windows else "sh")


def _indexed(metadata, rules):
    try:
        recap.validate_index(metadata)
        return metadata.get("rules_digest") == sha256(Path(rules).read_bytes()).hexdigest()
    except (OSError, ValueError):
        return False


def build_workspace_tree(vault_dir, metadata_path=None, *, local=False):
    vault_real = os.path.realpath(vault_dir)
    if metadata_path is None:
        state_dir = resolve_workspace_state_dir(SCRIPT_DIR, vault_real)
        metadata_path = os.path.join(state_dir, "organizer_metadata.json")

    metadata = load_metadata(metadata_path) if os.path.isfile(metadata_path) else {}
    state = _access(vault_real, metadata, details=True)
    allowed = visibility.allowed_files(metadata) if state.restricted or metadata.get("preserved") else None
    sections = []
    section_specs = (
        ("Topic_Reviews", "Topic Reviews", "주제별 리뷰", False),
        ("Subject", "Subject Documents", "주제별 상세 문서", False),
        ("Daily_Logs", "Daily Logs", "날짜별 원본 일지", True),
    )

    default_file = None
    for folder_name, label_en, label_ko, desc in section_specs:
        folder_path = os.path.join(vault_real, folder_name)
        children, count = _build_dir_tree(vault_real, folder_path, sort_descending=desc, allowed=allowed)
        if default_file is None and children:
            default_file = _first_file_in_nodes(children)
        sections.append(
            {
                "id": folder_name,
                "type": "section",
                "name": folder_name,
                "label_en": label_en,
                "label_ko": label_ko,
                "path": folder_name,
                "count": count,
                "children": children,
            }
        )

    rules_file = os.path.join(vault_real, "Classification_Rules.md")
    has_rules = os.path.isfile(filesystem_path(rules_file))
    if has_rules and not state.restricted:
        if default_file is None:
            default_file = "Classification_Rules.md"
        sections.append(
            {
                "id": "Classification_Rules",
                "type": "section",
                "name": "Classification_Rules.md",
                "label_en": "Classification Rules",
                "label_ko": "분류 규칙",
                "path": "Classification_Rules.md",
                "count": 1,
                "children": [
                    {
                        "type": "file",
                        "name": "Classification_Rules.md",
                        "path": "Classification_Rules.md",
                        "date": None,
                    }
                ],
            }
        )

    stats = metadata.get("stats", {}) if isinstance(metadata, dict) else {}
    entries = metadata.get("entries", {})
    indexed = has_rules and _indexed(metadata, rules_file)
    try:
        replaced = recap.replacements_for(entries) if indexed else {}
    except ValueError:
        indexed, replaced = False, {}
    rows = []
    for sid, entry in entries.items():
        row = _home_row(state, sid, entry)
        if row:
            row["eligible"], row["can_include"] = (
                dashboard_scope.flags(state, sid, entry) if indexed and sid not in replaced else (False, False))
            rows.append(row)

    onboarding = dict(initialized=has_rules, protected=bool(state.config), local=local,
                      has_logs=any(s["count"] for s in sections if s["id"] == "Daily_Logs"),
                      indexed=indexed,
                      in_scope=any(row["eligible"] for row in rows))
    if local:
        from import_history import fixed_mode
        onboarding["import_mode"] = fixed_mode(Path(vault_real), state)
        onboarding.update(_local_cli(vault_real))
        if indexed:
            onboarding["scope_revision"] = dashboard_scope.revision(entries)

    return {
        "status": "ok",
        **ui_language_settings(),
        "visibility": state.revision + state.choices_version + state.cases_version,
        "default_file": default_file,
        "stats": stats,
        "onboarding": onboarding,
        "review_entries": _review_entries(metadata, sections),
        "home": rows,
        "grouping": dashboard_groups.preferences(vault_real, rows),
        "sections": sections,
    }


def read_workspace_markdown(vault_dir, rel_path):
    target_real, normalized = resolve_safe_workspace_path(vault_dir, rel_path)
    if not normalized.casefold().endswith(".md"):
        raise ReviewError("Only Markdown (.md) files can be viewed.", HTTPStatus.BAD_REQUEST)
    if not normalized.startswith(("Daily_Logs/", "Topic_Reviews/", "Subject/")) and normalized != "Classification_Rules.md":
        raise ReviewError("Private workspace file.", HTTPStatus.FORBIDDEN)
    state = _access(vault_dir)
    check_index = state.restricted or (state.revision and normalized.startswith(("Subject/", "Topic_Reviews/")))
    if check_index:
        index = os.path.join(resolve_workspace_state_dir(SCRIPT_DIR, vault_dir), "organizer_metadata.json")
        metadata = load_metadata(index)
        state = _access(vault_dir, metadata)
        if normalized not in visibility.allowed_files(metadata):
            raise ReviewError("Unavailable document.", HTTPStatus.FORBIDDEN)
    if not os.path.isfile(filesystem_path(target_real)):
        raise ReviewError(f"File not found: {normalized}", HTTPStatus.NOT_FOUND)

    data = Path(target_real).read_bytes()
    content = data.decode("utf-8")
    if check_index:
        if normalized.startswith("Daily_Logs/"):
            try:
                content = visibility.visible_daily(vault_dir, metadata, state, Path(target_real), content)
            except (ValueError, RuntimeError) as exc:
                raise ReviewError("Cannot safely separate sources.", HTTPStatus.FORBIDDEN) from exc
        elif not visibility.verified_document(metadata, normalized, data):
            raise ReviewError("Unverified generated document.", HTTPStatus.FORBIDDEN)

    stat = os.stat(filesystem_path(target_real))
    return {
        "status": "ok",
        "path": normalized,
        "name": posixpath.basename(normalized),
        "directory": posixpath.dirname(normalized),
        "size": len(content.encode("utf-8")),
        "mtime": int(stat.st_mtime),
        "content": content,
    }


class WorkspaceViewerHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    vault_dir = DEFAULT_VAULT_DIR
    static_dir = STATIC_DIR

    def end_headers(self):
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        super().end_headers()

    def dashboard_enabled(self):
        return getattr(self.server, "dashboard_actions", False) and self.is_local_dashboard()

    def dashboard_post(self, path):
        """Local, explicit actions only. Never accept command lines or user-supplied vault paths."""
        try:
            if (not self.dashboard_enabled() or self.headers.get("Origin") != "http://" + self.headers.get("Host", "")
                    or self.headers.get("X-A2T-Dashboard") != "onboarding"):
                raise ReviewError("Local dashboard required.", HTTPStatus.FORBIDDEN)
            if path.startswith("/agent-rewind/"):
                import rewind_preview
                from datetime import date

                with self.server.preview_lock:
                    if self.server.preview is None:
                        self.server.preview = rewind_preview.Preview(None, self.vault_dir, str(date.today().year))
                return rewind_preview.respond_preview(self, self.server.preview, path.removeprefix("/agent-rewind"))
            index = os.path.join(resolve_workspace_state_dir(SCRIPT_DIR, self.vault_dir), "organizer_metadata.json")
            if path.startswith("/api/storage/"):
                import workspace_storage
                result = workspace_storage.dashboard(self.server, self.vault_dir, path.removeprefix("/api/storage/"),
                                                     self.read_json_payload(1024))
            elif path in {"/api/history/preview", "/api/history/apply"}:
                from import_history import dashboard
                result = dashboard(self.server, self.vault_dir, path, self.read_json_payload(2048))
            elif path == "/api/first-record":
                from dashboard_start import first_record
                result = first_record(self.vault_dir, index, self.read_json_payload(32 * 1024))
            else:
                result = dashboard_scope.update(self.vault_dir, index, self.read_json_payload(160 * 1024))
            self.send_json(result)
        except ReviewError as exc:
            self.close_connection = True
            self.send_error_json(ReviewError("Request declined.", exc.status))
        except (ValueError, RuntimeError, OSError, RecursionError):
            self.close_connection = True
            self.send_error_json(ReviewError("Check your selection and reload.", HTTPStatus.CONFLICT))

    def log_message(self, format_string, *args):
        print(f"[Viewer] {format_string % args}")

    def send_json(self, value, status=HTTPStatus.OK):
        payload = json.dumps(value, ensure_ascii=False).encode("utf-8")
        self.send_response(int(status))
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(payload)

    def send_error_json(self, error):
        self.send_json(
            {"status": "error", "message": error.message, **error.details},
            error.status,
        )

    def send_static(self, filename, content_type):
        path = os.path.join(self.static_dir, filename)
        try:
            with open(path, "rb") as file_obj:
                payload = file_obj.read()
        except OSError:
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(payload)

    def send_workspace_asset(self, rel_path):
        target_real, normalized = resolve_safe_workspace_path(self.vault_dir, rel_path)
        state = _access(self.vault_dir)
        if (state.restricted or not normalized.startswith("attachments/")
                or visibility.digest(normalized.casefold()) in state.restricted_assets):
            raise ReviewError("Unavailable attachment.", HTTPStatus.FORBIDDEN)
        ext = os.path.splitext(normalized)[1].casefold()
        content_type = ALLOWED_ASSET_EXTENSIONS.get(ext) or mimetypes.guess_type(normalized)[0]
        if ext not in ALLOWED_ASSET_EXTENSIONS:
            raise ReviewError("Unsupported workspace asset type.", HTTPStatus.FORBIDDEN)
        if not os.path.isfile(filesystem_path(target_real)):
            raise ReviewError(f"Asset not found: {normalized}", HTTPStatus.NOT_FOUND)
        with open(filesystem_path(target_real), "rb") as file_obj:
            payload = file_obj.read()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        if ext == ".svg":
            self.send_header(
                "Content-Security-Policy",
                "default-src 'none'; style-src 'unsafe-inline'; img-src data:",
            )
        self.end_headers()
        self.wfile.write(payload)

    def read_json_payload(self, limit=MAX_REQUEST_BYTES):
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0 or length > limit:
            raise ReviewError("Invalid request size.", HTTPStatus.REQUEST_ENTITY_TOO_LARGE)
        if "application/json" not in self.headers.get("Content-Type", ""):
            raise ReviewError("Only JSON requests are allowed.", HTTPStatus.UNSUPPORTED_MEDIA_TYPE)
        payload = json.loads(self.rfile.read(length).decode("utf-8"))
        if not isinstance(payload, dict):
            raise ReviewError("Invalid request body.")
        return payload

    def validate_session_id(self, session_id):
        if not isinstance(session_id, str) or not DASHBOARD_SESSION_ID_RE.fullmatch(session_id):
            raise ReviewError("Invalid session ID.")
        return session_id

    def serve_session_watch(self, session_id):
        connection_id = f"{session_id}:{id(self)}"
        self.server.dashboard_lifecycle.open(connection_id)
        try:
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "keep-alive")
            self.end_headers()
            # Reconnect a transiently disconnected tab before the shutdown grace expires.
            self.wfile.write(b"retry: 750\n\n")
            while True:
                self.wfile.write(b": viewer-connected\n\n")
                self.wfile.flush()
                time.sleep(1.0)
        except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError, OSError):
            pass
        finally:
            self.server.dashboard_lifecycle.close(connection_id)
            self.close_connection = True

    def validate_request_security(self):
        if not is_allowed_local_host(self.headers.get("Host")):
            raise ReviewError("Forbidden Host header (DNS rebinding protection).", HTTPStatus.FORBIDDEN)
        if not is_local_origin(self.headers.get("Origin")):
            raise ReviewError("Forbidden request origin.", HTTPStatus.FORBIDDEN)
        sec_fetch_site = self.headers.get("Sec-Fetch-Site", "").strip().casefold()
        if sec_fetch_site == "cross-site":
            raise ReviewError("Cross-site requests are forbidden.", HTTPStatus.FORBIDDEN)

    def is_local_dashboard(self):
        """Local actions and CLI hints require a direct request to the bound viewer."""
        loopback = {"127.0.0.1", "::1"}
        if self.client_address[0] not in loopback or self.server.server_address[0] not in loopback:
            return False
        if any(h.lower().startswith(("forwarded", "x-forwarded-", "x-real-ip", "via"))
               for h in self.headers):
            return False
        host = self.headers.get("Host", "")
        port = self.server.server_port
        return (host in {f"127.0.0.1:{port}", f"localhost:{port}", f"[::1]:{port}"}
                and self.headers.get("Origin", "http://" + host) == "http://" + host
                and self.headers.get("Sec-Fetch-Site", "none") in {"none", "same-origin"})

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        try:
            self.validate_request_security()
            if path in {"/", "/index.html", "/recap", "/documents"}:
                self.send_static("index.html", "text/html; charset=utf-8")
            elif path == "/agent-rewind" and self.dashboard_enabled():
                self.send_static("instant.html", "text/html; charset=utf-8")
            elif path in {"/instant.css", "/instant.js"} and self.dashboard_enabled():
                self.send_static(path[1:], "text/css" if path.endswith(".css") else "text/javascript")
            elif path in {"/viewer.css", "/recap.css", "/wrapped.css", "/dashboard.css", "/letterbox.css", "/groups.css", "/welcome.css", "/storage.css"}:
                self.send_static(path[1:], "text/css; charset=utf-8")
            elif path in {"/viewer.js", "/recap.js", "/wrapped.js", "/dashboard.js", "/dashboard-kit.js", "/groups.js", "/welcome.js", "/storage.js"}:
                self.send_static(path[1:], "text/javascript; charset=utf-8")
            elif path == "/a2t.svg":
                self.send_static("a2t.svg", "image/svg+xml")
            elif path == "/api/tree":
                state_dir = resolve_workspace_state_dir(SCRIPT_DIR, self.vault_dir)
                meta_path = os.path.join(state_dir, "organizer_metadata.json")
                tree = build_workspace_tree(self.vault_dir, meta_path, local=self.is_local_dashboard())
                tree["onboarding"]["actions"] = self.dashboard_enabled()
                self.send_json(tree)
            elif path == "/api/version":
                # Never accept a repository URL, command or installation request via HTTP.
                version = getattr(self.server, "app_version", None)
                if version:
                    from a2t_upgrade import version_info
                    info = version_info(version, automatic=True)
                    self.send_json({"latest": info["latest_version"] if info.get("update_available") else None,
                                    "managed": bool(info["upgrade_commands"])})
                else:
                    self.send_json({"latest": None})
            elif path == "/api/visibility":
                self.send_json({"visibility": visibility.revision(self.vault_dir)})
            elif path == "/api/rewind/edition":
                query = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
                if query.keys() != {"year"} or len(query["year"]) != 1:
                    raise ReviewError("Select a year.", HTTPStatus.BAD_REQUEST)
                try:
                    state = rewind_edition.state(self.vault_dir, query["year"][0])
                except ValueError:
                    raise ReviewError("Invalid year.", HTTPStatus.BAD_REQUEST) from None
                if state["status"] == "ready":
                    # A calendar window alone is not an invitation. Use the same private
                    # snapshot as the annual view and return only the public calendar.
                    index = os.path.join(resolve_workspace_state_dir(SCRIPT_DIR, self.vault_dir),
                                         "organizer_metadata.json")
                    try:
                        state = career_cases.show(self.vault_dir, index, state["year"], viewer=True)["edition"]
                    except (OSError, RuntimeError, ValueError):
                        state["status"] = "empty"
                self.send_json(state)
            elif path == "/api/recap":
                query = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
                periods = query.get("period", [])
                if len(periods) != 1:
                    raise ReviewError("Select one month, quarter or year.", HTTPStatus.BAD_REQUEST)
                index = os.path.join(resolve_workspace_state_dir(SCRIPT_DIR, self.vault_dir),
                                     "organizer_metadata.json")
                try:
                    report = career_cases.show(self.vault_dir, index, periods[0], all_rows=True, viewer=True)
                except (ValueError, OSError, RuntimeError):
                    raise ReviewError("Recap unavailable. Check the period and index.",
                                      HTTPStatus.CONFLICT) from None
                self.send_json(report)
            elif path == "/api/source":
                ids = urllib.parse.parse_qs(parsed.query, keep_blank_values=True).get("id", [])
                if len(ids) != 1 or not re.fullmatch(r"[0-9a-f]{8,64}", ids[0]):
                    raise ReviewError("Select one source.", HTTPStatus.BAD_REQUEST)
                self.send_json(read_workspace_source(self.vault_dir, ids[0]))
            elif path == "/api/file":
                qs = urllib.parse.parse_qs(parsed.query)
                raw_target = qs.get("path", [""])[0]
                self.send_json(read_workspace_markdown(self.vault_dir, raw_target))
            elif path.startswith("/workspace/"):
                rel_asset = urllib.parse.unquote(path[len("/workspace/"):])
                self.send_workspace_asset(rel_asset)
            elif path == "/api/session/watch":
                if not is_local_origin(self.headers.get("Origin")):
                    raise ReviewError("Forbidden request origin.", HTTPStatus.FORBIDDEN)
                values = urllib.parse.parse_qs(parsed.query).get("session_id", [])
                session_id = self.validate_session_id(values[0] if len(values) == 1 else None)
                self.serve_session_watch(session_id)
            else:
                self.send_error(HTTPStatus.NOT_FOUND)
        except ReviewError as exc:
            self.send_error_json(exc)
        except Exception as exc:
            self.send_error_json(
                ReviewError(f"Server error: {exc}", HTTPStatus.INTERNAL_SERVER_ERROR)
            )

    def save_groups(self):
        try:
            if self.headers.get("X-A2T-Dashboard") != "groups":
                raise ReviewError("Invalid dashboard request.", HTTPStatus.FORBIDDEN)
            body = self.read_json_payload(512 * 1024)
            index = os.path.join(resolve_workspace_state_dir(SCRIPT_DIR, self.vault_dir), "organizer_metadata.json")
            metadata = load_metadata(index) if os.path.isfile(index) else {}
            state = _access(self.vault_dir, metadata)
            rows = [row for sid, entry in metadata.get("entries", {}).items()
                    if (row := _home_row(state, sid, entry))]
            version = state.revision + state.choices_version + state.cases_version
            self.send_json(dashboard_groups.save(self.vault_dir, body, rows, version))
        except ReviewError as exc:
            self.send_error_json(exc)
        except (ValueError, RuntimeError, OSError, RecursionError):
            self.send_error_json(ReviewError("Could not save dashboard groups.", HTTPStatus.BAD_REQUEST))

    def open_edition(self):
        # A custom same-origin request is required. No URL, timer or GET opens an edition.
        if self.headers.get("X-A2T-Rewind") != "open":
            return self.send_error_json(ReviewError("Invalid Rewind request.", HTTPStatus.FORBIDDEN))
        try:
            body = self.read_json_payload()
            if body.keys() != {"year"}:
                raise ReviewError("Select a year.", HTTPStatus.BAD_REQUEST)
            year = body["year"]
            state = rewind_edition.state(self.vault_dir, year)
            if state["status"] == "locked":
                raise ReviewError("Rewind is sealed.", HTTPStatus.FORBIDDEN)
            if state["status"] == "unavailable":
                raise ValueError()
            index = os.path.join(resolve_workspace_state_dir(SCRIPT_DIR, self.vault_dir),
                                 "organizer_metadata.json")
            report = career_cases.show(self.vault_dir, index, year, viewer=True, opening=True)
            if not report.get("rewind_counts", {}).get("active_days"):
                return self.send_json({"status": "empty"})
            rewind_edition.remember(self.vault_dir, year, report["visibility"])
            self.send_json({"status": "opened", "year": year})
        except ReviewError as error:
            self.send_error_json(error)
        except (ValueError, RuntimeError, OSError):
            self.send_error_json(ReviewError("Rewind unavailable.", HTTPStatus.CONFLICT))

    def send_activity(self):
        # The encoder gets counts only. Project names require a separate private HTML request.
        import recap_activity
        try:
            payload = self.read_json_payload()
            period = payload.get("period")
            revision = payload.get("visibility")
            if not isinstance(period, str) or type(revision) is not int:
                raise ValueError()
            index = os.path.join(resolve_workspace_state_dir(SCRIPT_DIR, self.vault_dir),
                                 "organizer_metadata.json")
            interactive = payload.get("interactive") is True
            personal = interactive and payload.get("personal") is True and len(period) == 4
            studio = personal and payload.get("presentation") == "rewind"
            layout = None
            if personal:
                layout = "portrait" if payload.get("layout") == "portrait" else "wide"
            def read():
                report = career_cases.show(self.vault_dir, index, period, viewer=True)
                if report["visibility"] != revision:
                    raise ValueError()
                if len(period) == 4:
                    if report["edition"]["status"] != "opened":
                        raise ReviewError("Open Rewind before playing.", HTTPStatus.FORBIDDEN)
                    report = dict(report["rewind_counts"], wrapped_stories=report["wrapped_stories"])
                stats = recap_activity.counts(report)
                if studio:
                    if not stats["days"]:
                        raise ValueError()
                    return stats, rewind_edition.personal_edition(report)
                return stats, recap_activity.scene_names(report) if personal else None
            stats, names = read()
            # Keep at most one anonymous encoding in memory for this viewer.
            # Re-read the allowed labels and soundtrack even on a cache hit.
            key = (revision, layout, stats)
            cached = getattr(self.server, "annual_film", None)
            if studio:
                # The responsive private edition is drawn in the browser.
                # Keep the MP4 / anonymous renderer separate and counts-only.
                movie = None
            elif personal and cached and cached[0] == key:
                movie = cached[1]
            else:
                movie = recap_activity.movie(stats, layout=layout)
                if personal:
                    self.server.annual_film = key, movie
            music = None
            track = ""
            if interactive:
                settings = ui_language_settings()
                language = payload.get("language", settings["language"])
                auto = payload.get("auto_language", "language" not in payload and settings["language_auto"])
                if language not in ("en", "ko") or type(auto) is not bool:
                    raise ValueError()
                if personal and payload.get("music") is True:
                    track, music = recap_activity.theme_music(stats)
                if studio:
                    from rewind_player import render_player
                    movie = render_player(names, Path(SCRIPT_DIR) / "viewer_ui", product="Agent2Topic",
                                          language=language, auto_language=auto, track=track,
                                          music=music[1] if music else None)
                else:
                    movie = recap_activity.interactive(stats, movie, names=names, music=music,
                                                       layout=layout, track=track, english=language == "en")
            if read() != (stats, names):
                raise ValueError()
        except ReviewError as exc:
            return self.send_error_json(exc)
        except (ValueError, RuntimeError, OSError):
            return self.send_error_json(ReviewError("Check activity, font and video support.", HTTPStatus.CONFLICT))
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8" if interactive else "video/mp4")
        self.send_header("X-Wrapped-Music", "1" if music else "0")
        self.send_header("Content-Length", str(len(movie)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(movie)

    def send_publication(self):
        try:
            data = self.read_json_payload()
            label, fmt, pos = data.get("period"), data.get("format"), data.get("index", 0)
            types = {"html": "text/html; charset=utf-8", "pdf": "application/pdf", "png": "image/png",
                     "movie": "text/html; charset=utf-8", "mp4": "video/mp4"}
            if (not isinstance(label, str) or not isinstance(fmt, str)
                    or fmt not in {*types, "preview"} or type(pos) is not int):
                raise ValueError()
            index = os.path.join(resolve_workspace_state_dir(SCRIPT_DIR, self.vault_dir),
                                 "organizer_metadata.json")
            value = career_cases.publication(self.vault_dir, index, label, fmt, data.get("confirm"), pos)
        except ReviewError as exc:
            return self.send_error_json(exc)
        except (ValueError, RuntimeError, OSError):
            return self.send_error_json(ReviewError("Check approvals, evidence and export support.",
                                                    HTTPStatus.CONFLICT))
        if fmt == "preview":
            return self.send_json(value)
        name = f"wrapped-{pos + 1:02}" if fmt == "png" else "wrapped" if fmt in ("mp4", "movie") else "portfolio"
        ext = "html" if fmt == "movie" else fmt
        self.send_response(200)
        self.send_header("Content-Type", types[fmt])
        self.send_header("Content-Disposition", f'attachment; filename="{name}.{ext}"')
        self.send_header("Content-Length", str(len(value)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(value)

    def do_POST(self):
        path = urllib.parse.urlparse(self.path).path
        try:
            self.validate_request_security()
        except ReviewError as exc:
            self.send_error_json(exc)
            return
        if path in {"/api/history/preview", "/api/history/apply",
                    "/api/storage/show", "/api/storage/sources", "/api/storage/preview",
                    "/api/storage/apply", "/api/storage/disable",
                    "/api/first-record", "/api/recap/scope", "/agent-rewind/options",
                    "/agent-rewind/catalog", "/agent-rewind/play"}:
            return self.dashboard_post(path)
        if path == "/api/groups":
            return self.save_groups()
        if path == "/api/rewind/open":
            return self.open_edition()
        if path == "/api/recap/export":
            return self.send_publication()
        if path == "/api/recap/activity":
            return self.send_activity()
        if path not in {"/api/session/open", "/api/session/close"}:
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        try:
            payload = self.read_json_payload()
            session_id = self.validate_session_id(payload.get("session_id"))
            if path == "/api/session/open":
                self.server.dashboard_lifecycle.open(session_id)
                self.send_json({"status": "success"})
                return
            closed = self.server.dashboard_lifecycle.close(session_id)
            self.send_json({"status": "success", "closed": closed})
        except ReviewError as exc:
            self.send_error_json(exc)
        except (UnicodeDecodeError, json.JSONDecodeError):
            self.send_error_json(ReviewError("Malformed JSON request."))


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description="Open the read-only Workspace Markdown viewer.")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--vault-dir", default=None)
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--no-update-check", action="store_true")
    parser.add_argument("--dashboard", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--year", type=int, choices=range(1, 10000), help=argparse.SUPPRESS)
    parser.add_argument("--refresh", action="store_true", help="Run classifier update before starting viewer.")
    parser.add_argument("--no-refresh", action="store_true", help=argparse.SUPPRESS)
    return parser.parse_args(argv)


def main(argv=None, *, version=None):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except AttributeError:
        pass

    args = parse_args(argv)
    if not 0 <= args.port <= 65535:
        print("Error: port must be between 0 and 65535.")
        return 2

    vault_dir = os.path.abspath(args.vault_dir) if args.vault_dir else DEFAULT_VAULT_DIR
    daily_dir = os.path.join(vault_dir, "Daily_Logs")
    if args.refresh and not args.no_refresh and count_daily_markdown_files(daily_dir) > 0:
        print("Refreshing local Subject/ and Topic_Reviews/ before opening viewer...")
        initial = run_production_classifier(vault_dir)
        if not initial["ok"]:
            print(initial["output"])

    class BoundViewerHandler(WorkspaceViewerHandler):
        pass

    BoundViewerHandler.vault_dir = vault_dir

    address = ("127.0.0.1", args.port)
    try:
        server = ThreadingHTTPServer(address, BoundViewerHandler)
    except OSError as exc:
        print(f"Error: Could not start viewer on http://127.0.0.1:{args.port}: {exc}")
        return 1

    lifecycle = DashboardLifecycle(close_delay=DASHBOARD_CLOSE_GRACE_SECONDS)
    lifecycle.attach(server)
    server.dashboard_lifecycle = lifecycle
    server.dashboard_actions = args.dashboard
    server.preview = None
    server.preview_lock = threading.Lock()
    server.history_lock = threading.Lock()
    server.history_plan = None
    server.storage_lock = threading.Lock()
    server.storage_preview = None
    server.app_version = None if args.no_update_check else version

    url = f"http://127.0.0.1:{server.server_port}"
    if args.year:
        url += f"/recap?period={args.year:04d}"
    print(f"Workspace {'dashboard' if args.dashboard else 'read-only viewer'}: {url}", flush=True)
    print("Close all viewer browser tabs to stop automatically.")
    print("Press Ctrl+C to stop manually.")
    if not args.no_browser:
        try:
            webbrowser.open(url)
        except Exception as exc:
            print(f"Warning: Could not open browser automatically: {exc}")
    try:
        with server:
            server.serve_forever()
    except KeyboardInterrupt:
        print("\nViewer stopped.")
    finally:
        lifecycle.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
