"""Tests for Devin Local session kind/origin detection and workspace filters."""

from __future__ import annotations

import json
import urllib.parse
from pathlib import Path

from dcr.devin_local import DevinLocalReader
from dcr.indexer import Indexer
from dcr.search import SearchEngine
from tests.test_devin_local import _build_sessions_db, _sample_session
from tests.test_serve import _start_server


def _read_one(db_path: Path, slug: str = "test-slug"):
    with DevinLocalReader(db_path=db_path) as reader:
        return reader.read_session(slug)


def _db_with_session(tmp_path: Path, session: dict, name: str = "sessions.db") -> Path:
    db_path = tmp_path / name
    _build_sessions_db(db_path, [session])
    return db_path


def test_detection_desktop(tmp_path: Path):
    """A first system node containing the Desktop marker classifies as desktop."""
    session = _sample_session()
    session["nodes"][0]["content"] = "System preamble inside Devin Desktop — rules"
    db_path = _db_with_session(tmp_path, session)

    traj = _read_one(db_path)

    assert traj is not None
    assert traj.session_kind == "desktop"


def test_detection_cli(tmp_path: Path):
    """A user node carrying chisel/client-message-id classifies as cli."""
    session = _sample_session()
    session["nodes"][1]["chat_extensions"] = {"chisel/client-message-id": "msg-123"}
    db_path = _db_with_session(tmp_path, session)

    traj = _read_one(db_path)

    assert traj is not None
    assert traj.session_kind == "cli"


def test_detection_acp_fallback(tmp_path: Path):
    """Without self-tag, Desktop marker, or CLI marker the fallback is acp."""
    session = _sample_session()
    db_path = _db_with_session(tmp_path, session)

    traj = _read_one(db_path)

    assert traj is not None
    assert traj.session_kind == "acp"


def test_self_tag_kind_has_priority(tmp_path: Path):
    """x-dcr-session-kind wins over the Desktop/CLI heuristic markers."""
    session = _sample_session()
    session["nodes"][0]["content"] = "inside Devin Desktop"
    session["nodes"][1]["chat_extensions"] = {"chisel/client-message-id": "msg-123"}
    session["metadata"]["client_meta"] = {"x-dcr-session-kind": "acp"}
    db_path = _db_with_session(tmp_path, session)

    traj = _read_one(db_path)

    assert traj is not None
    assert traj.session_kind == "acp"


def test_session_origin_read_from_client_meta(tmp_path: Path):
    """x-dcr-session-origin is captured from sessions.metadata.client_meta."""
    session = _sample_session()
    session["metadata"]["client_meta"] = {
        "x-dcr-session-kind": "acp",
        "x-dcr-session-origin": "superviseur-worker",
    }
    db_path = _db_with_session(tmp_path, session)

    traj = _read_one(db_path)

    assert traj is not None
    assert traj.session_origin == "superviseur-worker"


def test_workspace_dirs_fallback_to_working_directory(tmp_path: Path):
    """working_directory is the fallback when workspace_dirs is empty."""
    session = _sample_session()
    db_path = _db_with_session(tmp_path, session)

    traj = _read_one(db_path)

    assert traj is not None
    assert traj.workspace_dirs == ["/home/user/project"]


def test_project_filter_matches_any_workspace_dir(tmp_path: Path):
    """The project filter matches exact/path-prefix rules in every workspace dir."""
    first = _sample_session("multi-a")
    first["working_directory"] = "/tmp/worktree-main"
    first["workspace_dirs"] = json.dumps(["/tmp/worktree-main", "/tmp/secondary-lib/sub"])
    second = _sample_session("other-b")
    second["working_directory"] = "/tmp/other"
    second["workspace_dirs"] = json.dumps(["/tmp/other"])
    sessions_db = tmp_path / "sessions.db"
    _build_sessions_db(sessions_db, [first, second])

    idx = Indexer(tmp_path / "dcr.db")
    result = idx._sync_devin_local(sessions_db)

    assert result["failed"] == 0
    assert {c["cascade_id"] for c in idx.list_conversations(project="/tmp/secondary-lib")} == {"multi-a"}
    assert {c["cascade_id"] for c in idx.list_conversations(project="/tmp/other")} == {"other-b"}
    # Prefix matching is path-segment-aware: /tmp/secondary must not match
    # /tmp/secondary-lib/sub as a raw string prefix.
    assert idx.list_conversations(project="/tmp/secondary") == []
    idx.close()

    engine = SearchEngine(db_path=tmp_path / "dcr.db", auto_sync=False)
    results = engine.search("test", project="/tmp/secondary-lib")
    engine.close()
    assert results.total > 0
    assert {r.cascade_id for r in results.results} == {"multi-a"}


def test_kind_and_origin_indexed_and_filterable(tmp_path: Path):
    """session_kind/session_origin are persisted and exposed to list filters."""
    session = _sample_session()
    session["metadata"]["client_meta"] = {
        "x-dcr-session-kind": "cli",
        "x-dcr-session-origin": "superviseur-worker",
    }
    sessions_db = _db_with_session(tmp_path, session)
    idx = Indexer(tmp_path / "dcr.db")
    idx._sync_devin_local(sessions_db)

    conv = idx.list_conversations()[0]
    assert conv["session_kind"] == "cli"
    assert conv["session_origin"] == "superviseur-worker"
    assert len(idx.list_conversations(kind="cli")) == 1
    assert len(idx.list_conversations(kind="desktop")) == 0
    assert len(idx.list_conversations(origin="superviseur-worker")) == 1
    assert len(idx.list_conversations(origin="other-origin")) == 0
    idx.close()


def test_devin_local_rows_with_null_kind_are_reindexed_once(tmp_path: Path):
    """Migration backfill: an unchanged row with NULL session_kind is reindexed."""
    session = _sample_session()
    sessions_db = _db_with_session(tmp_path, session)
    idx = Indexer(tmp_path / "dcr.db")
    idx._sync_devin_local(sessions_db)
    idx.conn.execute("UPDATE conversations SET session_kind = NULL, workspace_dirs = NULL")
    idx.conn.commit()

    result = idx._sync_devin_local(sessions_db)

    assert result["updated"] == 1
    row = idx.conn.execute(
        "SELECT session_kind, workspace_dirs FROM conversations WHERE cascade_id = 'test-slug'"
    ).fetchone()
    assert row[0] == "acp"
    assert json.loads(row[1]) == ["/home/user/project"]
    # The second sync is stable: backfill does not cause perpetual reindexing.
    assert idx._sync_devin_local(sessions_db)["unchanged"] == 1
    idx.close()


def test_schema_has_session_filter_columns(tmp_path: Path):
    """init_schema exposes the new conversation columns."""
    idx = Indexer(tmp_path / "dcr.db")
    idx.init_schema()
    columns = {row[1] for row in idx.conn.execute("PRAGMA table_info(conversations)")}
    idx.close()

    assert {"session_kind", "session_origin", "workspace_dirs"} <= columns


def test_serve_api_filters_kind_project_and_origin(tmp_path: Path, monkeypatch):
    """GET /api/conversations accepts kind/project/origin query filters."""
    session = _sample_session("api-kind")
    session["working_directory"] = "/tmp/main-project"
    session["workspace_dirs"] = json.dumps(["/tmp/main-project", "/tmp/shared-lib/sub"])
    session["metadata"]["client_meta"] = {
        "x-dcr-session-kind": "cli",
        "x-dcr-session-origin": "superviseur-worker",
    }
    sessions_db = _db_with_session(tmp_path, session)
    db_path = tmp_path / "dcr.db"
    idx = Indexer(db_path)
    idx._sync_devin_local(sessions_db)
    idx.close()

    # The test DB has no live source anymore; make handler sync a no-op so the
    # test stays strictly on the temporary archive.
    monkeypatch.setattr(
        Indexer,
        "sync",
        lambda self: {"new": 0, "updated": 0, "unchanged": 0, "archived": 0, "failed": 0, "errors": []},
    )

    with _start_server(db_path) as ctx:
        def get_ids(params: dict[str, str]) -> set[str]:
            query = urllib.parse.urlencode(params)
            payload = json.loads(ctx.get("/api/conversations?" + query).read().decode("utf-8"))
            return {c["cascade_id"] for c in payload["conversations"]}

        assert get_ids({"kind": "cli"}) == {"api-kind"}
        payload = json.loads(ctx.get("/api/conversations?kind=cli").read().decode("utf-8"))
        assert payload["filters"] == {"kind": "cli"}
        assert get_ids({"kind": "desktop"}) == set()
        assert get_ids({"project": "/tmp/shared-lib"}) == {"api-kind"}
        assert get_ids({"project": "/tmp/not-here"}) == set()
        assert get_ids({"origin": "superviseur-worker"}) == {"api-kind"}
        assert get_ids({"origin": "other"}) == set()

        # Server-side filtering is now real: an incompatible kind filter does
        # not merely hide the row in the DOM, it excludes it from the page.
        body = ctx.get("/?kind=desktop").read().decode("utf-8")
        assert "api-kind" not in body
        body = ctx.get("/?kind=cli").read().decode("utf-8")
        assert "api-kind" in body


def test_serve_page_contains_type_project_origin_filters(tmp_path: Path, monkeypatch):
    """The interactive page exposes the three filter controls."""
    session = _sample_session("ui-kind")
    session["workspace_dirs"] = json.dumps(["/tmp/main-project", "/tmp/shared-lib"])
    session["metadata"]["client_meta"] = {
        "x-dcr-session-kind": "acp",
        "x-dcr-session-origin": "superviseur-worker",
    }
    sessions_db = _db_with_session(tmp_path, session)
    db_path = tmp_path / "dcr.db"
    idx = Indexer(db_path)
    idx._sync_devin_local(sessions_db)
    idx.close()
    monkeypatch.setattr(
        Indexer,
        "sync",
        lambda self: {"new": 0, "updated": 0, "unchanged": 0, "archived": 0, "failed": 0, "errors": []},
    )

    with _start_server(db_path) as ctx:
        body = ctx.get("/").read().decode("utf-8")

    assert 'id="filter-type"' in body
    assert 'id="filter-project"' in body
    assert 'id="filter-origin"' in body
    # Options are contextual and archive-derived: this temporary archive only
    # contains one acp conversation, so unrelated static types are absent.
    assert '<option value="acp" selected>acp</option>' not in body  # no filter active
    assert '<option value="acp">acp</option>' in body
    assert '<option value="desktop">desktop</option>' not in body
    assert '<option value="cli">cli</option>' not in body
    assert '<option value="cascade">cascade</option>' not in body
    assert 'superviseur-worker' in body
    assert '/tmp/shared-lib' in body


def test_cli_list_supports_kind_and_origin_filters(tmp_path: Path, capsys):
    """dcr list exposes --kind and --origin on the temporary archive."""
    from dcr.cli import main

    session = _sample_session("cli-filter")
    session["metadata"]["client_meta"] = {
        "x-dcr-session-kind": "cli",
        "x-dcr-session-origin": "superviseur-worker",
    }
    sessions_db = _db_with_session(tmp_path, session)
    db_path = tmp_path / "dcr.db"
    idx = Indexer(db_path)
    idx._sync_devin_local(sessions_db)
    idx.close()

    assert main(["--db", str(db_path), "list", "--no-sync", "--kind", "cli"]) == 0
    assert "Test Conversation" in capsys.readouterr().out
    assert main(["--db", str(db_path), "list", "--no-sync", "--kind", "desktop"]) == 0
    assert "No conversations indexed" in capsys.readouterr().out
    assert main(["--db", str(db_path), "list", "--no-sync", "--origin", "superviseur-worker"]) == 0
    assert "Test Conversation" in capsys.readouterr().out
    assert main(["--db", str(db_path), "list", "--no-sync", "--origin", "other"]) == 0
    assert "No conversations indexed" in capsys.readouterr().out


def test_pack_unpack_preserves_session_filter_fields(tmp_path: Path):
    """dcr pack/unpack transfers kind/origin/workspace_dirs with the conversation."""
    from dcr.pack import pack_conversations, unpack_bundle

    session = _sample_session("packed-kind")
    session["workspace_dirs"] = json.dumps(["/tmp/main-project", "/tmp/shared-lib"])
    session["metadata"]["client_meta"] = {
        "x-dcr-session-kind": "cli",
        "x-dcr-session-origin": "superviseur-worker",
    }
    sessions_db = _db_with_session(tmp_path, session)

    source = Indexer(tmp_path / "source.db")
    source._sync_devin_local(sessions_db)
    bundle = pack_conversations(source)
    source.close()

    target = Indexer(tmp_path / "target.db")
    target.init_schema()
    result = unpack_bundle(target, bundle)
    conv = target.list_conversations()[0]
    target.close()

    assert result["imported"] == 1
    assert conv["session_kind"] == "cli"
    assert conv["session_origin"] == "superviseur-worker"
    assert conv["workspace_dirs"] == ["/tmp/main-project", "/tmp/shared-lib"]


def test_migration_adds_session_filter_columns_to_legacy_db(tmp_path: Path):
    """The additive migration backfills schema columns on a pre-existing DB."""
    db_path = tmp_path / "legacy.db"
    idx = Indexer(db_path)
    idx.init_schema()
    # Simulate a pre-feature database by dropping the additive columns, then
    # run the migration entry point again.
    idx.conn.execute("DROP INDEX IF EXISTS idx_conversations_session_kind")
    idx.conn.execute("DROP INDEX IF EXISTS idx_conversations_session_origin")
    for column in ("session_kind", "session_origin", "workspace_dirs"):
        idx.conn.execute(f"ALTER TABLE conversations DROP COLUMN {column}")
    idx.conn.commit()

    idx.init_schema()
    columns = {row[1] for row in idx.conn.execute("PRAGMA table_info(conversations)")}
    idx.close()

    assert {"session_kind", "session_origin", "workspace_dirs"} <= columns


def test_devin_local_rows_with_null_workspace_dirs_are_reindexed(tmp_path: Path):
    """Backfill also triggers when only workspace_dirs is missing."""
    session = _sample_session()
    sessions_db = _db_with_session(tmp_path, session)
    idx = Indexer(tmp_path / "dcr.db")
    idx._sync_devin_local(sessions_db)
    idx.conn.execute("UPDATE conversations SET workspace_dirs = NULL")
    idx.conn.commit()

    result = idx._sync_devin_local(sessions_db)

    assert result["updated"] == 1
    assert json.loads(
        idx.conn.execute(
            "SELECT workspace_dirs FROM conversations WHERE cascade_id = 'test-slug'"
        ).fetchone()[0]
    ) == ["/home/user/project"]
    idx.close()


def test_empty_workspace_dirs_are_materialized_for_devin_local(tmp_path: Path):
    """An empty workspace list is stored as JSON so backfill does not loop forever."""
    session = _sample_session()
    session["working_directory"] = ""
    sessions_db = _db_with_session(tmp_path, session)
    idx = Indexer(tmp_path / "dcr.db")
    idx._sync_devin_local(sessions_db)

    raw = idx.conn.execute(
        "SELECT workspace_dirs FROM conversations WHERE cascade_id = 'test-slug'"
    ).fetchone()[0]

    assert raw == "[]"
    assert idx._sync_devin_local(sessions_db)["unchanged"] == 1
    idx.close()
