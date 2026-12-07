"""Tests for server-side pagination/filtering in dcr serve."""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
from pathlib import Path

import pytest

from dcr.indexer import Indexer
from dcr.serve import MAX_PAGE_LIMIT, build_initial_page
from tests.test_serve import _start_server


@pytest.fixture(autouse=True)
def isolate_sources(tmp_path: Path, monkeypatch):
    """Keep every sync/read strictly on temporary test sources."""
    import dcr.indexer as indexer_mod

    monkeypatch.setattr(indexer_mod, "DEFAULT_CASCADE_DIR", tmp_path / "no-cascade")
    monkeypatch.setattr("dcr.devin_local.DEFAULT_DEVIN_LOCAL_DB", "/nonexistent/dl.db")


def _insert_conversation(
    idx: Indexer,
    cascade_id: str,
    *,
    created_at: float,
    project_path: str = "/tmp/project-a",
    session_kind: str = "cli",
    session_origin: str = "worker",
    source_type: str = "devin_local",
    workspace_dirs: list[str] | None = None,
    imported: int = 0,
) -> None:
    idx.conn.execute(
        """INSERT INTO conversations (
               cascade_id, title, created_at, updated_at,
               project_path, source_type, session_kind, session_origin,
               workspace_dirs, imported, step_count, round_count, checkpoint_count
           ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, 1, 0)""",
        (
            cascade_id,
            f"Conversation {cascade_id}",
            created_at,
            created_at,
            project_path,
            source_type,
            session_kind,
            session_origin,
            json.dumps(workspace_dirs or [project_path]),
            imported,
        ),
    )
    idx.conn.commit()


@pytest.fixture
def pagination_db(tmp_path: Path) -> Path:
    db = tmp_path / "dcr.db"
    idx = Indexer(db)
    idx.init_schema()
    for i in range(5):
        _insert_conversation(idx, f"c{i}", created_at=1000 + i)
    idx.close()
    return db


def _get_json(ctx, path: str) -> dict:
    return json.loads(ctx.get(path).read().decode("utf-8"))


def test_api_returns_paginated_rows_total_and_filter_echo(pagination_db: Path):
    """API pages are deterministic and total is the filtered archive count."""
    with _start_server(pagination_db) as ctx:
        first = _get_json(ctx, "/api/conversations?limit=2&offset=0")
        second = _get_json(ctx, "/api/conversations?limit=2&offset=2")
        third = _get_json(ctx, "/api/conversations?limit=2&offset=4")

    assert first["total"] == 5
    assert first["limit"] == 2
    assert first["offset"] == 0
    assert first["page"] == 1
    assert first["filters"] == {}
    ids = [row["cascade_id"] for row in first["rows"] + second["rows"] + third["rows"]]
    assert ids == ["c4", "c3", "c2", "c1", "c0"]
    assert len(set(ids)) == 5
    # Backward-compatible alias remains available during the API transition.
    assert first["conversations"] == first["rows"]


def test_api_page_and_filtered_total(pagination_db: Path):
    """The one-based page parameter is converted to an offset."""
    with _start_server(pagination_db) as ctx:
        data = _get_json(ctx, "/api/conversations?limit=2&page=2&kind=cli")

    assert data["offset"] == 2
    assert data["page"] == 2
    assert data["total"] == 5
    assert data["filters"] == {"kind": "cli"}
    assert [row["cascade_id"] for row in data["rows"]] == ["c2", "c1"]


def test_api_invalid_bounds_return_400_and_large_limit_clamps(pagination_db: Path):
    """Malformed bounds are strict; values above the documented maximum clamp."""
    invalid = [
        "limit=0",
        "limit=-1",
        "limit=abc",
        "offset=-1",
        "offset=abc",
        "page=0",
        "page=abc",
        "page=1&offset=0",
        "sync=maybe",
    ]
    with _start_server(pagination_db) as ctx:
        for query in invalid:
            with pytest.raises(urllib.error.HTTPError) as exc_info:
                ctx.get("/api/conversations?" + query)
            assert exc_info.value.code == 400, query

        clamped = _get_json(ctx, f"/api/conversations?limit={MAX_PAGE_LIMIT + 50}")
        assert clamped["limit"] == MAX_PAGE_LIMIT


def test_api_options_are_contextual(tmp_path: Path):
    """Options of each select are computed with the other filters active."""
    db = tmp_path / "dcr.db"
    idx = Indexer(db)
    idx.init_schema()
    _insert_conversation(
        idx,
        "cli-row",
        created_at=1,
        project_path="/tmp/project-a",
        session_kind="cli",
        session_origin="worker",
        workspace_dirs=["/tmp/project-a", "/tmp/shared-lib"],
    )
    _insert_conversation(
        idx,
        "desktop-row",
        created_at=2,
        project_path="/tmp/project-b",
        session_kind="desktop",
        session_origin="user",
        workspace_dirs=["/tmp/project-b"],
    )
    idx.close()

    with _start_server(db) as ctx:
        data = _get_json(ctx, "/api/conversations?kind=cli")

    assert data["options"]["project"] == ["/tmp/project-a", "/tmp/shared-lib"]
    assert data["options"]["origin"] == ["worker"]
    # Kind options ignore only the kind filter itself, so the alternative kind
    # remains selectable.
    assert data["options"]["kind"] == ["cli", "desktop"]


def test_imported_conversation_is_present_in_api_rows_total_and_options(tmp_path: Path):
    """Imported archive rows are not excluded by server-side listing/options."""
    db = tmp_path / "dcr.db"
    idx = Indexer(db)
    idx.init_schema()
    _insert_conversation(
        idx,
        "imported-row",
        created_at=1,
        project_path="/tmp/imported",
        session_kind="acp",
        session_origin="transferred",
        imported=1,
    )
    idx.close()

    with _start_server(db) as ctx:
        data = _get_json(ctx, "/api/conversations")

    assert data["total"] == 1
    assert data["rows"][0]["cascade_id"] == "imported-row"
    assert data["rows"][0]["imported"] == 1
    assert data["options"]["project"] == ["/tmp/imported"]
    assert data["options"]["kind"] == ["acp"]
    assert data["options"]["origin"] == ["transferred"]


def test_root_honors_url_page_and_filters_without_sync(pagination_db: Path):
    """A shared/reloaded URL renders the requested filtered page directly."""
    with _start_server(pagination_db) as ctx:
        page2 = ctx.get("/?page=2&limit=2").read().decode("utf-8")
        filtered = ctx.get("/?kind=desktop").read().decode("utf-8")

    assert "Page 2 / 3" in page2
    assert "c2" in page2
    assert "c1" in page2
    assert "c4" not in page2
    assert "c0" not in filtered
    assert "Aucune conversation pour ces filtres" in filtered


def test_sync_contract_startup_navigation_and_refresh(pagination_db: Path, monkeypatch):
    """Startup syncs once; navigation syncs zero times; Refresh syncs once."""
    calls = 0

    def counted_sync(self, recent=None):
        nonlocal calls
        calls += 1
        return {"new": 0, "updated": 0, "unchanged": 0, "archived": 0, "failed": 0, "errors": []}

    monkeypatch.setattr(Indexer, "sync", counted_sync)

    _, initial = build_initial_page(pagination_db, skip_sync=False)
    assert initial["total"] == 5
    assert calls == 1

    with _start_server(pagination_db) as ctx:
        ctx.get("/").read()
        ctx.get("/?page=2&limit=2").read()
        _get_json(ctx, "/api/conversations?limit=2&page=2")
        _get_json(ctx, "/api/conversations?kind=cli")
        assert calls == 1  # no double startup sync and no navigation sync

        data = _get_json(ctx, "/api/conversations?sync=1")
        assert calls == 2
        assert data["sync_performed"] is True

    skipped_calls = calls
    build_initial_page(pagination_db, skip_sync=True)
    assert calls == skipped_calls  # --no-sync startup really skips the sync
