"""Local HTTP server for the interactive conversations overview (``dcr serve``).

Uses only the Python standard library (``http.server`` +
``urllib.parse``) — no new dependency (ADR-0010). Exposes:

- ``GET /``                 — HTML page (overview table + Refresh button)
- ``GET /api/conversations`` — JSON: triggers ``Indexer.sync()`` then returns
  the up-to-date conversation list.
- ``GET /api/conversation/<id>/summary`` — JSON: conversation metadata +
  last checkpoint (read-only, no sync). Powers the side drawer (phase 2).

The server binds to ``127.0.0.1`` by default. Non-loopback hosts are refused
unless ``--allow-network`` is passed (security: conversations may contain
project code/secrets).
"""

from __future__ import annotations

import datetime
import html as html_mod
import ipaddress
import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from dcr.html_render import render_conversation_page, render_overview_page
from dcr.indexer import Indexer
from dcr.status import DEFAULT_RUNS_DIR, attach_run_statuses, load_run_statuses


def _is_loopback(host: str) -> bool:
    """Return True if ``host`` is a loopback address (127.0.0.0/8 or ::1).

    Falls back to a string check for ``localhost`` and ``127.*`` if ``host``
    is not a parseable IP literal.
    """
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return host == "localhost" or host.startswith("127.")


def validate_host(host: str, allow_network: bool) -> None:
    """Validate the bind host against the loopback policy (ADR-0010).

    Args:
        host: The bind address requested by the user.
        allow_network: Whether ``--allow-network`` was passed.

    Raises:
        SystemExit: If ``host`` is non-loopback and ``allow_network`` is False.
    """
    if _is_loopback(host):
        return
    if not allow_network:
        print(
            f"Refusing to bind on non-loopback host '{host}'. "
            f"Conversations may contain project code/secrets. "
            f"Pass --allow-network to override (binds on the LAN, no auth).",
            flush=True,
        )
        raise SystemExit(2)
    print(
        f"WARNING: binding on non-loopback host '{host}' — the server is "
        f"reachable from the network with no authentication. "
        f"Conversations may contain project code/secrets.",
        flush=True,
    )


def _sync_and_list(
    db_path: Path | str | None,
    *,
    project: str | None = None,
    kind: str | None = None,
    origin: str | None = None,
    runs_dir: Path | str | None = DEFAULT_RUNS_DIR,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Open an Indexer, sync, and return the conversation list + sync info.

    Returns:
        A ``(conversations, sync_info)`` tuple. ``sync_info`` is the aggregate
        of ``Indexer.sync()`` (new/updated/unchanged/archived/failed).
    """
    idx = Indexer(db_path=db_path)
    try:
        idx.init_schema()
        sync_info = idx.sync()
        convs = idx.list_conversations(limit=500, project=project, kind=kind, origin=origin)
    finally:
        idx.close()
    attach_run_statuses(convs, load_run_statuses(runs_dir))
    # Trim sync_info to JSON-friendly aggregate counts (drop the nested
    # per-source breakdown and error lists from the public API payload).
    trimmed = {
        "new": sync_info.get("new", 0),
        "updated": sync_info.get("updated", 0),
        "unchanged": sync_info.get("unchanged", 0),
        "archived": sync_info.get("archived", 0),
        "failed": sync_info.get("failed", 0),
    }
    return convs, trimmed


# Matches ``/api/conversation/<id>/summary`` — the ``id`` capture is
# validated as an int by the handler (400 on non-integer, e.g. ``abc``).
# A permissive capture (``[^/]+``) is used instead of ``\d+`` so non-integer
# ids reach the handler and get a 400 instead of falling through to 404.
_SUMMARY_PATH_RE = re.compile(r"^/api/conversation/([^/]+)/summary$")
_CONVERSATION_PAGE_RE = re.compile(r"^/conversation/([^/]+)$")


def make_handler(
    db_path: Path | str | None,
    runs_dir: Path | str | None = DEFAULT_RUNS_DIR,
) -> type[BaseHTTPRequestHandler]:
    """Build a ``BaseHTTPRequestHandler`` subclass capturing the server config.

    Args:
        db_path: Path to the SQLite database (forwarded to :class:`Indexer`).

    Returns:
        A handler class suitable for ``ThreadingHTTPServer``.

    Note:
        ``GET /`` syncs + re-renders the page on every request so a browser
        reload (F5) always reflects the latest sources. The Refresh button
        does the same sync via ``/api/conversations`` and updates the table
        without reloading the page. Both share the same lock to prevent
        double-sync under ``ThreadingHTTPServer``.
    """
    api_lock = threading.Lock()

    class _Handler(BaseHTTPRequestHandler):
        # Captured config (class attributes set by the factory closure).
        _db_path = db_path
        _runs_dir = runs_dir
        _api_lock = api_lock

        # Silence default noisy logging to stderr; cmd_serve prints the URL.
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        # --- Helpers ---

        def _send_json(self, status: int, payload: Any) -> None:
            body = json.dumps(payload, ensure_ascii=False, default=str).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _send_html(self, status: int, html: str) -> None:
            body = html.encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _send_text(self, status: int, text: str) -> None:
            body = text.encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        # --- Routing ---

        def do_GET(self) -> None:  # noqa: N802 - stdlib API
            parsed = urlparse(self.path)
            path = parsed.path
            query = parse_qs(parsed.query)
            filters = {
                key: query.get(key, [None])[0] or None
                for key in ("project", "kind", "origin")
            }
            if path == "/":
                self._handle_root()
                return
            if path == "/api/conversations":
                self._handle_api_conversations(filters)
                return
            m = _SUMMARY_PATH_RE.fullmatch(path)
            if m is not None:
                self._handle_api_conversation_summary(m.group(1))
                return
            m = _CONVERSATION_PAGE_RE.fullmatch(path)
            if m is not None:
                self._handle_conversation_page(m.group(1), parsed.query)
                return
            self._send_text(404, "Not Found")

        def _handle_root(self) -> None:
            """Sync + re-render the overview page from the DB.

            A browser reload (F5) triggers a full sync (same as the Refresh
            button) so the page always reflects the latest sources, not just
            the DB state at server startup. The sync runs under the same
            lock as ``/api/conversations`` to prevent double-sync under
            ``ThreadingHTTPServer``.
            """
            try:
                with self._api_lock:
                    convs, _ = _sync_and_list(self._db_path, runs_dir=self._runs_dir)
            except Exception as exc:  # pragma: no cover - defensive
                self._send_html(
                    500,
                    f"<html><body><h1>DCR serve error</h1><pre>{html_mod.escape(str(exc))}</pre></body></html>",
                )
                return
            page = render_overview_page(convs, with_refresh_button=True)
            self._send_html(200, page)

        def _handle_api_conversations(self, filters: dict[str, str | None]) -> None:
            """Sync + list conversations under the concurrency lock."""
            try:
                with self._api_lock:
                    convs, sync_info = _sync_and_list(
                        self._db_path, runs_dir=self._runs_dir, **filters
                    )
            except Exception as exc:  # pragma: no cover - defensive
                self._send_json(500, {"error": str(exc)})
                return
            payload = {
                "conversations": convs,
                "sync_info": sync_info,
                "filters": {k: v for k, v in filters.items() if v},
                "generated_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M"),
            }
            self._send_json(200, payload)

        def _handle_api_conversation_summary(self, raw_id: str) -> None:
            """Return the conversation summary (metadata + last checkpoint).

            Read-only (no sync, no lock needed — the summary is a single
            short read). 400 on non-integer id, 404 if the conversation does
            not exist, otherwise JSON ``{"conversation": ..., "last_checkpoint":
            ... | None}``.
            """
            try:
                db_id = int(raw_id)
            except ValueError:
                self._send_json(400, {"error": f"Invalid conversation id: {raw_id!r}"})
                return
            try:
                idx = Indexer(db_path=self._db_path)
                try:
                    summary = idx.get_conversation_summary(db_id)
                finally:
                    idx.close()
            except Exception as exc:  # pragma: no cover - defensive
                self._send_json(500, {"error": str(exc)})
                return
            if summary is None:
                self._send_json(404, {"error": f"Conversation {db_id} not found"})
                return
            self._send_json(200, summary)

        def _handle_conversation_page(self, raw_id: str, query: str) -> None:
            """Render the full conversation thread as an HTML page.

            ``/conversation/<id>`` shows the main chain by default;
            ``?full=1`` includes lateral branches (``on_main_chain=0``).
            Read-only — no sync (the overview refreshes on ``GET /``).
            """
            try:
                db_id = int(raw_id)
            except ValueError:
                self._send_text(400, f"Invalid conversation id: {raw_id!r}")
                return
            full = "full" in parse_qs(query)
            try:
                idx = Indexer(db_path=self._db_path)
                try:
                    conv = idx.get_conversation_by_db_id(db_id)
                finally:
                    idx.close()
            except Exception as exc:  # pragma: no cover - defensive
                self._send_html(
                    500,
                    f"<html><body><h1>DCR serve error</h1><pre>{html_mod.escape(str(exc))}</pre></body></html>",
                )
                return
            if conv is None:
                self._send_text(404, f"Conversation {db_id} not found")
                return
            if conv.get("cascade_id"):
                st = load_run_statuses(self._runs_dir).get(conv["cascade_id"])
                if st:
                    conv["run_status"] = st["statut"]
                    conv["run_id"] = st["run_id"]
            page = render_conversation_page(conv, full=full)
            self._send_html(200, page)

    return _Handler


def create_server(
    host: str,
    port: int,
    db_path: Path | str | None,
    runs_dir: Path | str | None = DEFAULT_RUNS_DIR,
) -> ThreadingHTTPServer:
    """Create a ``ThreadingHTTPServer`` bound to ``(host, port)``.

    Does NOT call ``serve_forever`` — the caller owns the serve lifecycle
    (used by ``cmd_serve`` and by tests that need to read the effective port
    from ``server.server_address[1]`` before serving in a thread).
    """
    handler = make_handler(db_path=db_path, runs_dir=runs_dir)
    return ThreadingHTTPServer((host, port), handler)


def build_initial_page(
    db_path: Path | str | None, *, skip_sync: bool = False
) -> tuple[str, list[dict[str, Any]]]:
    """Build the initial HTML page served on ``GET /``.

    Performs an initial sync (unless ``skip_sync``) and renders the overview
    with the Refresh button enabled.

    Returns:
        A ``(html, convs)`` tuple — the rendered page and the conversation
        list used to render it (the list is returned for logging/test use).
    """
    idx = Indexer(db_path=db_path)
    try:
        idx.init_schema()
        if not skip_sync:
            idx.sync()
        convs = idx.list_conversations(limit=500)
    finally:
        idx.close()
    page = render_overview_page(convs, with_refresh_button=True)
    return page, convs
