"""Tests for dcr.serve — local HTTP server (ADR-0010).

Uses only the stdlib (``urllib.request``, ``http.server``) — zero new
dependency. The server is started on port 0 (ephemeral) in a background
thread; the effective port is read from ``server.server_address[1]``.

``dcr.devin_local.DEFAULT_DEVIN_LOCAL_DB`` is monkeypatched to a non-existent
path (same pattern as ``tests/test_cli.py::test_cli_sync``) so the real
sessions.db is never indexed during tests.
"""

from __future__ import annotations

import json
import threading
import urllib.request
import urllib.error
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from dcr.indexer import Indexer
from dcr.parser import (
    CheckpointInfo,
    RoundInfo,
    StepInfo,
    TrajectoryInfo,
)
from dcr.serve import create_server, make_handler, validate_host


# --- Fixtures ---


@pytest.fixture
def sample_trajectory() -> TrajectoryInfo:
    """Build a sample TrajectoryInfo with searchable content."""
    return TrajectoryInfo(
        trajectory_id="traj-serve-001",
        cascade_id="cascade-serve-001",
        trajectory_type=1,
        source=2,
        project_path="/home/user/projects/serveapp",
        git_branch="main",
        model="glm-5-2",
        steps=[
            StepInfo(
                index=0,
                type=0,
                status=1,
                variant_field=19,
                content_text="How do I parse protobuf in Python?",
            ),
            StepInfo(
                index=1,
                type=0,
                status=1,
                variant_field=20,
                content_text="You can use the protobuf library for wire format parsing.",
            ),
        ],
        checkpoints=[
            CheckpointInfo(
                step_index=1,
                user_intent="Protobuf Parsing Guide\nUser wants to parse protobuf data",
                session_summary="Explained protobuf wire format",
                conversation_title="",
            ),
        ],
        rounds=[
            RoundInfo(
                round_number=1,
                prompt="How do I parse protobuf in Python?",
                start_step=0,
                end_step=1,
            ),
        ],
    )


@pytest.fixture
def serve_db(tmp_path: Path, sample_trajectory: TrajectoryInfo) -> Path:
    """Create a test DB with one indexed conversation."""
    db = tmp_path / "serve.db"
    idx = Indexer(db_path=db)
    idx.init_schema()
    idx.index_trajectory(sample_trajectory, cascade_id="cascade-serve-001")
    idx.close()
    return db


@pytest.fixture(autouse=True)
def isolate_sources(tmp_path: Path, monkeypatch):
    """Isolate sync from real Cascade .pb files and real sessions.db.

    Without this, ``sync()`` picks up the user's real ``~/.codeium/windsurf/
    cascade/*.pb`` (this machine has them) and the test DB gets polluted with
    real conversations. Same pattern as ``tests/test_cli.py::test_cli_sync``.
    """
    import dcr.indexer as indexer_mod

    monkeypatch.setattr(indexer_mod, "DEFAULT_CASCADE_DIR", tmp_path / "no-cascade")
    monkeypatch.setattr("dcr.devin_local.DEFAULT_DEVIN_LOCAL_DB", "/nonexistent/dl.db")


class _ServerCtx:
    """Context manager holding a running ``ThreadingHTTPServer``."""

    def __init__(self, server: ThreadingHTTPServer) -> None:
        self.server = server
        self.port = server.server_address[1]
        self.base = f"http://127.0.0.1:{self.port}"
        self._thread = threading.Thread(
            target=lambda: server.serve_forever(poll_interval=0.01),
            daemon=True,
        )

    def __enter__(self) -> "_ServerCtx":
        self._thread.start()
        # The socket is already bound; connections queue until serve_forever starts.
        return self

    def __exit__(self, *exc: object) -> None:
        self.server.shutdown()
        self.server.server_close()
        self._thread.join(timeout=5)

    def get(self, path: str) -> urllib.response.addinfourl:
        req = urllib.request.Request(self.base + path, method="GET")
        return urllib.request.urlopen(req, timeout=5)


def _start_server(db_path: Path | str) -> _ServerCtx:
    server = create_server(host="127.0.0.1", port=0, db_path=db_path)
    return _ServerCtx(server)


# --- Routing ---


def test_serve_root_serves_html_page(serve_db: Path):
    """GET / re-renders the overview page from the DB (200, text/html)."""
    with _start_server(serve_db) as ctx:
        resp = ctx.get("/")
        assert resp.status == 200
        assert "text/html" in resp.headers.get("Content-Type", "")
        body = resp.read().decode("utf-8")
        # Page is rendered from the DB → contains the indexed conversation.
        assert "Conversations Overview" in body
        assert "cascade-serve-001" in body
        assert "serveapp" in body
        # Refresh button is present (serve mode).
        assert "Refresh" in body


def test_serve_root_does_not_sync_new_source(tmp_path: Path, monkeypatch):
    """GET / is a pure archive read: a new .pb added after startup does not
    appear on browser reload. Only an explicit sync refresh picks it up.
    """
    from tests.test_indexer import _make_trajectory_pb
    import dcr.indexer as indexer_mod

    fake_cascade = tmp_path / "fake-cascade"
    fake_cascade.mkdir()
    monkeypatch.setattr(indexer_mod, "DEFAULT_CASCADE_DIR", fake_cascade)
    monkeypatch.setattr("dcr.devin_local.DEFAULT_DEVIN_LOCAL_DB", "/nonexistent/dl.db")

    # One .pb file at startup.
    (fake_cascade / "serve-root-001.pb").write_bytes(
        _make_trajectory_pb("serve-root-001", prompt="first", title="First Conversation")
    )
    db = tmp_path / "root-sync.db"
    idx = Indexer(db_path=db)
    idx.init_schema()
    idx.sync()
    idx.close()

    with _start_server(db) as ctx:
        # First GET /: 1 conversation.
        body1 = ctx.get("/").read().decode("utf-8")
        assert "serve-root-001" in body1
        assert "serve-root-002" not in body1

        # Add a second .pb file (new source on disk).
        (fake_cascade / "serve-root-002.pb").write_bytes(
            _make_trajectory_pb("serve-root-002", prompt="second", title="Second Conversation")
        )

        # Second GET /: still no sync, so the new source is invisible.
        body2 = ctx.get("/").read().decode("utf-8")
        assert "serve-root-002" not in body2

        # Explicit sync through the API is the Refresh path and picks it up.
        data = json.loads(ctx.get("/api/conversations?sync=1").read().decode("utf-8"))
        assert "serve-root-002" in {c["cascade_id"] for c in data["rows"]}


def test_serve_unknown_path_returns_404(serve_db: Path):
    """GET /unknown returns 404."""
    with _start_server(serve_db) as ctx:
        with pytest.raises(urllib.error.HTTPError) as exc_info:
            ctx.get("/unknown")
        assert exc_info.value.code == 404


# --- /api/conversations ---


def test_serve_api_conversations_returns_json(serve_db: Path, monkeypatch):
    """GET /api/conversations returns valid JSON with conversations list."""
    monkeypatch.setattr("dcr.devin_local.DEFAULT_DEVIN_LOCAL_DB", "/nonexistent/dl.db")
    with _start_server(serve_db) as ctx:
        resp = ctx.get("/api/conversations")
        assert resp.status == 200
        assert "application/json" in resp.headers.get("Content-Type", "")
        data = json.loads(resp.read().decode("utf-8"))
        assert "conversations" in data
        assert "sync_info" in data
        assert "generated_at" in data
        convs = data["conversations"]
        assert isinstance(convs, list)
        assert len(convs) >= 1
        c = convs[0]
        # Same columns as list_conversations
        for key in ("id", "cascade_id", "title", "project_path", "step_count"):
            assert key in c
        assert c["cascade_id"] == "cascade-serve-001"
        assert c["project_path"] == "/home/user/projects/serveapp"


def test_serve_api_conversations_sync_info_counts(serve_db: Path, monkeypatch):
    """sync_info contains the aggregate counts (new/updated/...) as ints."""
    monkeypatch.setattr("dcr.devin_local.DEFAULT_DEVIN_LOCAL_DB", "/nonexistent/dl.db")
    with _start_server(serve_db) as ctx:
        data = json.loads(ctx.get("/api/conversations").read().decode("utf-8"))
        sync_info = data["sync_info"]
        for key in ("new", "updated", "unchanged", "archived", "failed"):
            assert key in sync_info
            assert isinstance(sync_info[key], int)
        # The conversation was indexed directly (no source file on disk), so
        # sync has nothing to scan → all counts are 0. The conversation is
        # still returned by list_conversations (it's already in the DB).
        assert sync_info["new"] == 0
        assert sync_info["failed"] == 0


def test_serve_api_conversations_triggers_sync(tmp_path: Path, monkeypatch):
    """A new .pb file added after startup is picked up by the next refresh.

    Uses a fake Cascade dir (monkeypatched DEFAULT_CASCADE_DIR) with real
    encrypted .pb files so sync() actually has something to scan — this
    exercises the sync path end-to-end (not just list_conversations).
    """
    from tests.test_indexer import _make_trajectory_pb
    import dcr.indexer as indexer_mod

    fake_cascade = tmp_path / "fake-cascade"
    fake_cascade.mkdir()
    monkeypatch.setattr(indexer_mod, "DEFAULT_CASCADE_DIR", fake_cascade)
    monkeypatch.setattr("dcr.devin_local.DEFAULT_DEVIN_LOCAL_DB", "/nonexistent/dl.db")

    # One .pb file at startup.
    (fake_cascade / "serve-001.pb").write_bytes(
        _make_trajectory_pb("serve-001", prompt="first", title="First Conversation")
    )
    db = tmp_path / "sync.db"
    # Pre-sync once so the server starts with 1 conversation already indexed.
    idx = Indexer(db_path=db)
    idx.init_schema()
    idx.sync()
    idx.close()

    with _start_server(db) as ctx:
        # First explicit sync fetch: 1 conversation, reported as unchanged.
        data1 = json.loads(ctx.get("/api/conversations?sync=1").read().decode("utf-8"))
        assert len(data1["rows"]) == 1
        assert data1["sync_info"]["unchanged"] >= 1

        # Add a second .pb file.
        (fake_cascade / "serve-002.pb").write_bytes(
            _make_trajectory_pb("serve-002", prompt="second", title="Second Conversation")
        )

        # Second explicit sync fetch picks up the new conversation.
        data2 = json.loads(ctx.get("/api/conversations?sync=1").read().decode("utf-8"))
        ids = {c["cascade_id"] for c in data2["rows"]}
        assert "serve-002" in ids
        assert data2["sync_info"]["new"] >= 1


def test_serve_api_conversations_handles_error(serve_db: Path, monkeypatch):
    """If sync/list raises, /api/conversations returns 500 + JSON error."""
    monkeypatch.setattr("dcr.devin_local.DEFAULT_DEVIN_LOCAL_DB", "/nonexistent/dl.db")
    # Force the explicit-sync read path to raise by patching Indexer.sync.
    import dcr.serve as serve_mod

    class _BoomIndexer(Indexer):
        def sync(self, *a, **kw):  # noqa: D401
            raise RuntimeError("boom-sync")

    monkeypatch.setattr(serve_mod, "Indexer", _BoomIndexer)
    with _start_server(serve_db) as ctx:
        with pytest.raises(urllib.error.HTTPError) as exc_info:
            ctx.get("/api/conversations?sync=1")
        assert exc_info.value.code == 500
        body = exc_info.value.read().decode("utf-8")
        data = json.loads(body)
        assert "error" in data
        assert "boom-sync" in data["error"]


# --- /api/conversation/<id>/summary (phase 2) ---


def _first_conv_id(ctx: "_ServerCtx") -> int:
    """Return the db id of the first conversation via /api/conversations."""
    data = json.loads(ctx.get("/api/conversations").read().decode("utf-8"))
    convs = data["conversations"]
    assert convs, "expected at least one conversation in the test DB"
    return int(convs[0]["id"])


def test_serve_api_summary_returns_json(serve_db: Path, monkeypatch):
    """GET /api/conversation/<id>/summary returns JSON with conversation +
    last_checkpoint."""
    monkeypatch.setattr("dcr.devin_local.DEFAULT_DEVIN_LOCAL_DB", "/nonexistent/dl.db")
    with _start_server(serve_db) as ctx:
        cid = _first_conv_id(ctx)
        resp = ctx.get(f"/api/conversation/{cid}/summary")
        assert resp.status == 200
        assert "application/json" in resp.headers.get("Content-Type", "")
        data = json.loads(resp.read().decode("utf-8"))
        assert "conversation" in data
        assert "last_checkpoint" in data
        conv = data["conversation"]
        assert conv["id"] == cid
        assert conv["cascade_id"] == "cascade-serve-001"
        cp = data["last_checkpoint"]
        assert cp is not None
        assert cp["user_intent"] == "Protobuf Parsing Guide\nUser wants to parse protobuf data"
        assert cp["session_summary"] == "Explained protobuf wire format"
        # edited_files is always a list in the API payload.
        assert isinstance(cp["edited_files"], list)


def test_serve_api_summary_400_on_non_integer_id(serve_db: Path, monkeypatch):
    """GET /api/conversation/abc/summary returns 400 (non-integer id)."""
    monkeypatch.setattr("dcr.devin_local.DEFAULT_DEVIN_LOCAL_DB", "/nonexistent/dl.db")
    with _start_server(serve_db) as ctx:
        with pytest.raises(urllib.error.HTTPError) as exc_info:
            ctx.get("/api/conversation/abc/summary")
        assert exc_info.value.code == 400
        body = exc_info.value.read().decode("utf-8")
        data = json.loads(body)
        assert "error" in data


def test_serve_api_summary_404_on_unknown_id(serve_db: Path, monkeypatch):
    """GET /api/conversation/99999/summary returns 404 (unknown id)."""
    monkeypatch.setattr("dcr.devin_local.DEFAULT_DEVIN_LOCAL_DB", "/nonexistent/dl.db")
    with _start_server(serve_db) as ctx:
        with pytest.raises(urllib.error.HTTPError) as exc_info:
            ctx.get("/api/conversation/99999/summary")
        assert exc_info.value.code == 404
        body = exc_info.value.read().decode("utf-8")
        data = json.loads(body)
        assert "error" in data


def test_serve_api_summary_edited_files_is_list(tmp_path: Path, monkeypatch):
    """edited_files is returned as a JSON list (not a '\\n'-joined string)."""
    monkeypatch.setattr("dcr.devin_local.DEFAULT_DEVIN_LOCAL_DB", "/nonexistent/dl.db")
    import dcr.indexer as indexer_mod

    monkeypatch.setattr(indexer_mod, "DEFAULT_CASCADE_DIR", tmp_path / "no-cascade")

    traj = TrajectoryInfo(
        trajectory_id="traj-edited",
        cascade_id="cascade-edited",
        trajectory_type=1,
        source=2,
        project_path="/home/user/projects/edited",
        git_branch="main",
        model="glm-5-2",
        steps=[StepInfo(index=0, type=0, status=1, variant_field=19, content_text="x")],
        checkpoints=[
            CheckpointInfo(
                step_index=0,
                checkpoint_index=0,
                user_intent="intent",
                session_summary="summary",
                code_change_summary="changes",
                memory_summary="memory",
                edited_files=["src/a.py", "src/b.py", "  ", ""],
            ),
        ],
        rounds=[],
    )
    db = tmp_path / "edited.db"
    idx = Indexer(db_path=db)
    idx.init_schema()
    cid = idx.index_trajectory(traj, cascade_id="cascade-edited")
    idx.close()

    with _start_server(db) as ctx:
        resp = ctx.get(f"/api/conversation/{cid}/summary")
        assert resp.status == 200
        data = json.loads(resp.read().decode("utf-8"))
        cp = data["last_checkpoint"]
        assert cp["edited_files"] == ["src/a.py", "src/b.py"]


def test_serve_api_summary_no_checkpoint(tmp_path: Path, monkeypatch):
    """A conversation with no checkpoint returns last_checkpoint=None."""
    monkeypatch.setattr("dcr.devin_local.DEFAULT_DEVIN_LOCAL_DB", "/nonexistent/dl.db")
    import dcr.indexer as indexer_mod

    monkeypatch.setattr(indexer_mod, "DEFAULT_CASCADE_DIR", tmp_path / "no-cascade")

    traj = TrajectoryInfo(
        trajectory_id="traj-nocp",
        cascade_id="cascade-nocp",
        trajectory_type=1,
        source=2,
        steps=[StepInfo(index=0, type=0, status=1, variant_field=19, content_text="x")],
        checkpoints=[],
        rounds=[],
    )
    db = tmp_path / "nocp.db"
    idx = Indexer(db_path=db)
    idx.init_schema()
    cid = idx.index_trajectory(traj, cascade_id="cascade-nocp")
    idx.close()

    with _start_server(db) as ctx:
        resp = ctx.get(f"/api/conversation/{cid}/summary")
        assert resp.status == 200
        data = json.loads(resp.read().decode("utf-8"))
        assert data["last_checkpoint"] is None
        assert data["conversation"]["cascade_id"] == "cascade-nocp"


def test_serve_root_has_drawer_markup(serve_db: Path, monkeypatch):
    """GET / includes the side drawer markup (overlay + aside + close button)
    in serve mode (phase 2)."""
    monkeypatch.setattr("dcr.devin_local.DEFAULT_DEVIN_LOCAL_DB", "/nonexistent/dl.db")
    with _start_server(serve_db) as ctx:
        body = ctx.get("/").read().decode("utf-8")
        assert 'id="drawer-overlay"' in body
        assert 'id="drawer"' in body
        assert 'id="drawer-close"' in body
        assert 'id="drawer-content"' in body
        # Rows carry data-id for the click handler.
        assert "data-id=" in body


# --- Host validation ---


def test_validate_host_refuses_non_loopback_without_flag(capsys: pytest.CaptureFixture[str]):
    """validate_host refuses 0.0.0.0 without --allow-network."""
    with pytest.raises(SystemExit) as exc_info:
        validate_host("0.0.0.0", allow_network=False)
    assert exc_info.value.code == 2
    out = capsys.readouterr().out
    assert "Refusing" in out
    assert "0.0.0.0" in out


def test_validate_host_allows_loopback_without_flag(capsys: pytest.CaptureFixture[str]):
    """validate_host accepts 127.0.0.1 without --allow-network (no output)."""
    validate_host("127.0.0.1", allow_network=False)
    assert capsys.readouterr().out == ""


def test_validate_host_allows_loopback_ipv6():
    """validate_host accepts ::1 as loopback."""
    validate_host("::1", allow_network=False)  # should not raise


def test_validate_host_warns_with_allow_network(capsys: pytest.CaptureFixture[str]):
    """validate_host allows non-loopback with --allow-network + warning."""
    validate_host("0.0.0.0", allow_network=True)  # should not raise
    out = capsys.readouterr().out
    assert "WARNING" in out


# --- make_handler ---


def test_make_handler_returns_handler_class(serve_db: Path):
    """make_handler returns a BaseHTTPRequestHandler subclass."""
    from http.server import BaseHTTPRequestHandler

    handler = make_handler(db_path=serve_db)
    assert issubclass(handler, BaseHTTPRequestHandler)


# --- Smoke test (cmd_serve path via create_server) ---


def test_serve_smoke_cmd_serve(serve_db: Path, monkeypatch):
    """Smoke: a server built like cmd_serve does serves / and /api/conversations.

    Exercises the real ``build_initial_page`` + ``create_server`` path used by
    ``cmd_serve`` (without the blocking ``serve_forever`` in the main thread).
    The effective port is read from ``server.server_address[1]`` rather than
    parsed from stdout (more reliable from a background thread).
    """
    monkeypatch.setattr("dcr.devin_local.DEFAULT_DEVIN_LOCAL_DB", "/nonexistent/dl.db")
    from dcr.serve import build_initial_page

    # build_initial_page still does the startup sync + count (used by cmd_serve
    # for the startup message). The page it returns is NOT served by the
    # server anymore — GET / re-renders from the DB on every request.
    _, initial_data = build_initial_page(serve_db, skip_sync=True)
    assert initial_data["total"] == 1
    assert len(initial_data["rows"]) == 1

    server = create_server(host="127.0.0.1", port=0, db_path=serve_db)
    with _ServerCtx(server) as ctx:
        # GET / re-renders the page from the DB.
        root_resp = ctx.get("/")
        assert root_resp.status == 200
        root_body = root_resp.read().decode("utf-8")
        assert "Refresh" in root_body  # refresh button present (serve mode)
        assert "cascade-serve-001" in root_body  # conversation from the DB

        # GET /api/conversations returns 200 + valid JSON.
        api_resp = ctx.get("/api/conversations")
        assert api_resp.status == 200
        data = json.loads(api_resp.read().decode("utf-8"))
        assert len(data["conversations"]) == 1
        assert data["conversations"][0]["cascade_id"] == "cascade-serve-001"


# --- Conversation page (/conversation/<id>) + run status ---


def test_conversation_page_renders_thread(serve_db: Path):
    """GET /conversation/<id> renders the step thread as HTML."""
    with _start_server(serve_db) as ctx:
        resp = ctx.get("/conversation/1")
        assert resp.status == 200
        body = resp.read().decode("utf-8")
        assert "protobuf" in body.lower()
        assert 'class="msg' in body
        assert "chaîne principale" in body or "arbre complet" in body


def test_conversation_page_full_flag(serve_db: Path):
    """?full=1 renders the same page (branch toggle link present)."""
    with _start_server(serve_db) as ctx:
        resp = ctx.get("/conversation/1?full=1")
        assert resp.status == 200


def test_conversation_page_404_unknown(serve_db: Path):
    with _start_server(serve_db) as ctx:
        with pytest.raises(urllib.error.HTTPError) as exc_info:
            ctx.get("/conversation/9999")
        assert exc_info.value.code == 404


def test_conversation_page_400_non_integer(serve_db: Path):
    with _start_server(serve_db) as ctx:
        with pytest.raises(urllib.error.HTTPError) as exc_info:
            ctx.get("/conversation/abc")
        assert exc_info.value.code == 400


def test_api_conversations_includes_run_status(serve_db: Path, tmp_path: Path):
    """run.json statuses are joined onto /api/conversations rows."""
    runs_dir = tmp_path / "runs"
    run_dir = runs_dir / "2026-01-01-000000-test"
    run_dir.mkdir(parents=True)
    (run_dir / "run.json").write_text(json.dumps({
        "id": "2026-01-01-000000-test",
        "session_id": "cascade-serve-001",
        "statut": "en-cours",
        "pid": None,  # dead pid → interrompu
        "tours": 1,
    }), encoding="utf-8")

    server = create_server(host="127.0.0.1", port=0, db_path=serve_db, runs_dir=runs_dir)
    with _ServerCtx(server) as ctx:
        data = json.loads(ctx.get("/api/conversations").read().decode("utf-8"))
        conv = data["conversations"][0]
        assert conv["run_status"] == "interrompu"
        assert conv["run_id"] == "2026-01-01-000000-test"


def test_overview_shows_statut_column(serve_db: Path):
    """GET / includes the Statut column header."""
    with _start_server(serve_db) as ctx:
        body = ctx.get("/").read().decode("utf-8")
        assert '<th data-sortable="1">Statut</th>' in body
