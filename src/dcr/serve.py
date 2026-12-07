"""Local HTTP server for the interactive conversations overview (``dcr serve``).

Uses only the Python standard library (``http.server`` +
``urllib.parse``) — no new dependency (ADR-0010). Exposes:

- ``GET /``                 — HTML page (overview table + Refresh button),
  read-only: no sync. Honors ``page``, ``project``, ``kind`` and ``origin``.
- ``GET /api/conversations`` — JSON paginated archive read. No sync by
  default; ``sync=1`` performs an explicit sync (Refresh button).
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

DEFAULT_PAGE_LIMIT = 100
MAX_PAGE_LIMIT = 200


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


def _trim_sync_info(sync_info: dict[str, Any]) -> dict[str, int]:
    """Trim an ``Indexer.sync()`` result to JSON-friendly aggregate counts."""
    return {
        "new": sync_info.get("new", 0),
        "updated": sync_info.get("updated", 0),
        "unchanged": sync_info.get("unchanged", 0),
        "archived": sync_info.get("archived", 0),
        "failed": sync_info.get("failed", 0),
    }


def _empty_sync_info() -> dict[str, int]:
    """Return a zeroed sync payload for reads that deliberately do not sync."""
    return {"new": 0, "updated": 0, "unchanged": 0, "archived": 0, "failed": 0}


def _read_conversations_page(
    db_path: Path | str | None,
    *,
    limit: int,
    offset: int,
    project: str | None = None,
    kind: str | None = None,
    origin: str | None = None,
    runs_dir: Path | str | None = DEFAULT_RUNS_DIR,
) -> dict[str, Any]:
    """Read one page plus contextual filter options, without syncing."""
    # No init_schema here: cmd_serve/build_initial_page initializes the DB at
    # startup, and navigation reads should stay reads (no opportunistic DDL).
    idx = Indexer(db_path=db_path)
    try:
        data = idx.list_conversations_page(
            limit=limit, offset=offset, project=project, kind=kind, origin=origin
        )
        data["options"] = idx.list_filter_options(project=project, kind=kind, origin=origin)
    finally:
        idx.close()
    attach_run_statuses(data["rows"], load_run_statuses(runs_dir))
    return data


def _sync_and_read_page(
    db_path: Path | str | None,
    *,
    limit: int,
    offset: int,
    project: str | None = None,
    kind: str | None = None,
    origin: str | None = None,
    runs_dir: Path | str | None = DEFAULT_RUNS_DIR,
    recent: int | None = None,
) -> tuple[dict[str, Any], dict[str, int]]:
    """Perform one explicit sync, then read the requested page/options."""
    idx = Indexer(db_path=db_path)
    try:
        idx.init_schema()
        sync_info = idx.sync(recent=recent)
        data = idx.list_conversations_page(
            limit=limit, offset=offset, project=project, kind=kind, origin=origin
        )
        data["options"] = idx.list_filter_options(project=project, kind=kind, origin=origin)
    finally:
        idx.close()
    attach_run_statuses(data["rows"], load_run_statuses(runs_dir))
    return data, _trim_sync_info(sync_info)


def _parse_int_query(
    query: dict[str, list[str]], name: str, default: int | None
) -> int | None:
    """Parse one integer query parameter, raising ValueError when malformed."""
    raw = query.get(name, [None])[0]
    if raw is None or raw == "":
        return default
    try:
        return int(raw, 10)
    except ValueError as exc:
        raise ValueError(f"{name} must be an integer") from exc


def _parse_listing_query(query: dict[str, list[str]]) -> dict[str, Any]:
    """Validate pagination/filter query parameters for ``/`` and the API.

    ``limit`` must be a positive integer; values above ``MAX_PAGE_LIMIT`` are
    explicitly clamped to that documented maximum. ``offset`` is zero-based and
    non-negative. ``page`` is one-based UI state and is converted to an offset.
    Supplying both ``page`` and ``offset`` is ambiguous and rejected.
    """
    limit = _parse_int_query(query, "limit", DEFAULT_PAGE_LIMIT)
    assert limit is not None  # default is always set
    if limit <= 0:
        raise ValueError("limit must be a positive integer")
    if limit > MAX_PAGE_LIMIT:
        limit = MAX_PAGE_LIMIT

    page = _parse_int_query(query, "page", None)
    offset = _parse_int_query(query, "offset", None)
    if page is not None and offset is not None:
        raise ValueError("page and offset are mutually exclusive")
    if page is not None:
        if page < 1:
            raise ValueError("page must be a positive integer")
        offset = (page - 1) * limit
    elif offset is None:
        page = 1
        offset = 0
    if offset is None or offset < 0:
        raise ValueError("offset must be a non-negative integer")
    if page is None:
        page = offset // limit + 1

    filters = {
        key: query.get(key, [None])[0] or None
        for key in ("project", "kind", "origin")
    }
    return {
        "limit": limit,
        "offset": offset,
        "page": page,
        "filters": filters,
    }


def _parse_sync_flag(query: dict[str, list[str]]) -> bool:
    """Parse the explicit ``sync`` flag; the secure default is no sync."""
    raw = query.get("sync", ["0"])[0]
    if raw in ("1", "true", "yes"):
        return True
    if raw in ("0", "false", "no", ""):
        return False
    raise ValueError("sync must be 0 or 1")


# Matches ``/api/conversation/<id>/summary`` — the ``id`` capture is
# validated as an int by the handler (400 on non-integer, e.g. ``abc``).
# A permissive capture (``[^/]+``) is used instead of ``\d+`` so non-integer
# ids reach the handler and get a 400 instead of falling through to 404.
_SUMMARY_PATH_RE = re.compile(r"^/api/conversation/([^/]+)/summary$")
_CONVERSATION_PAGE_RE = re.compile(r"^/conversation/([^/]+)$")


def make_handler(
    db_path: Path | str | None,
    runs_dir: Path | str | None = DEFAULT_RUNS_DIR,
    recent: int | None = None,
) -> type[BaseHTTPRequestHandler]:
    """Build a ``BaseHTTPRequestHandler`` subclass capturing the server config.

    Args:
        db_path: Path to the SQLite database (forwarded to :class:`Indexer`).

    Returns:
        A handler class suitable for ``ThreadingHTTPServer``.

    Note:
        ``GET /`` is a pure read: browser reloads and pagination/filter
        navigation never sync. The Refresh button explicitly calls
        ``/api/conversations?sync=1``; only those explicit syncs share the
        lock that prevents concurrent syncs under ``ThreadingHTTPServer``.
    """
    api_lock = threading.Lock()

    class _Handler(BaseHTTPRequestHandler):
        # Captured config (class attributes set by the factory closure).
        _db_path = db_path
        _runs_dir = runs_dir
        _api_lock = api_lock
        _recent = recent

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
            if path == "/":
                self._handle_root(query)
                return
            if path == "/api/conversations":
                self._handle_api_conversations(query)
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

        def _handle_root(self, query: dict[str, list[str]]) -> None:
            """Render the requested overview page without any sync.

            Browser reloads and pagination/filter navigation are pure archive
            reads. The only interactive sync path is the Refresh button, which
            calls ``/api/conversations?sync=1`` explicitly.
            """
            try:
                state = _parse_listing_query(query)
            except ValueError as exc:
                self._send_text(400, str(exc))
                return
            try:
                data = _read_conversations_page(
                    self._db_path,
                    limit=state["limit"],
                    offset=state["offset"],
                    runs_dir=self._runs_dir,
                    **state["filters"],
                )
            except Exception as exc:  # pragma: no cover - defensive
                self._send_html(
                    500,
                    f"<html><body><h1>DCR serve error</h1><pre>{html_mod.escape(str(exc))}</pre></body></html>",
                )
                return
            page_html = render_overview_page(
                data["rows"],
                with_refresh_button=True,
                total=data["total"],
                limit=state["limit"],
                offset=state["offset"],
                page=state["page"],
                filters=state["filters"],
                options=data["options"],
            )
            self._send_html(200, page_html)

        def _handle_api_conversations(self, query: dict[str, list[str]]) -> None:
            """Return a paginated archive slice; sync only when ``sync=1``."""
            try:
                state = _parse_listing_query(query)
                do_sync = _parse_sync_flag(query)
            except ValueError as exc:
                self._send_json(400, {"error": str(exc)})
                return
            try:
                if do_sync:
                    # Sync is serialized because ThreadingHTTPServer may serve
                    # concurrent Refresh clicks. Plain navigation reads do not
                    # need the lock and never trigger a sync.
                    with self._api_lock:
                        data, sync_info = _sync_and_read_page(
                            self._db_path,
                            limit=state["limit"],
                            offset=state["offset"],
                            runs_dir=self._runs_dir,
                            recent=self._recent,
                            **state["filters"],
                        )
                else:
                    data = _read_conversations_page(
                        self._db_path,
                        limit=state["limit"],
                        offset=state["offset"],
                        runs_dir=self._runs_dir,
                        **state["filters"],
                    )
                    sync_info = _empty_sync_info()
            except Exception as exc:  # pragma: no cover - defensive
                self._send_json(500, {"error": str(exc)})
                return
            rows = data["rows"]
            payload = {
                "rows": rows,
                # Backward-compatible alias for consumers of the pre-pagination
                # API. New consumers should use ``rows``.
                "conversations": rows,
                "total": data["total"],
                "limit": state["limit"],
                "offset": state["offset"],
                "page": state["page"],
                "filters": {k: v for k, v in state["filters"].items() if v},
                "options": data["options"],
                "sync_info": sync_info,
                "sync_performed": do_sync,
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
            Read-only — no sync (only the Refresh button syncs explicitly).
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
    recent: int | None = None,
) -> ThreadingHTTPServer:
    """Create a ``ThreadingHTTPServer`` bound to ``(host, port)``.

    Does NOT call ``serve_forever`` — the caller owns the serve lifecycle
    (used by ``cmd_serve`` and by tests that need to read the effective port
    from ``server.server_address[1]`` before serving in a thread).
    """
    handler = make_handler(db_path=db_path, runs_dir=runs_dir, recent=recent)
    return ThreadingHTTPServer((host, port), handler)


def build_initial_page(
    db_path: Path | str | None,
    *,
    skip_sync: bool = False,
    recent: int | None = None,
) -> tuple[str, dict[str, Any]]:
    """Perform the startup sync contract and render the first overview page.

    ``cmd_serve`` performs one sync at startup unless ``--no-sync`` was passed.
    After that, neither ``GET /`` nor pagination/filter navigation syncs; the
    Refresh button is the sole explicit interactive sync.

    Returns:
        A ``(html, data)`` tuple where ``data`` is the first-page payload
        (``rows``, ``total`` and contextual ``options``).
    """
    idx = Indexer(db_path=db_path)
    try:
        idx.init_schema()
        if not skip_sync:
            idx.sync(recent=recent)
        data = idx.list_conversations_page(limit=DEFAULT_PAGE_LIMIT, offset=0)
        data["options"] = idx.list_filter_options()
    finally:
        idx.close()
    page = render_overview_page(
        data["rows"],
        with_refresh_button=True,
        total=data["total"],
        limit=DEFAULT_PAGE_LIMIT,
        offset=0,
        page=1,
        filters={"project": None, "kind": None, "origin": None},
        options=data["options"],
    )
    return page, data
