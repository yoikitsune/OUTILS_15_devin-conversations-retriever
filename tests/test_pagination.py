"""Tests for server-side paginated access to the conversation archive."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from dcr.indexer import Indexer


def _insert_conversation(
    idx: Indexer,
    cascade_id: str,
    *,
    created_at: float,
    project_path: str | None = "/tmp/project-a",
    session_kind: str | None = None,
    session_origin: str | None = None,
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
            json.dumps(workspace_dirs or []),
            imported,
        ),
    )
    idx.conn.commit()


@pytest.fixture
def paged_db(tmp_path: Path) -> Indexer:
    idx = Indexer(tmp_path / "dcr.db")
    idx.init_schema()
    yield idx
    idx.close()


def test_list_conversations_page_total_and_filtered_total(paged_db: Indexer):
    """Rows are paginated while total is the filtered archive count."""
    for i in range(7):
        _insert_conversation(
            paged_db,
            f"c{i}",
            created_at=1000 + i,
            project_path="/tmp/project-a",
            session_kind="cli",
            session_origin="worker",
        )
    _insert_conversation(
        paged_db,
        "other",
        created_at=2000,
        project_path="/tmp/project-b",
        session_kind="desktop",
        session_origin="user",
    )

    page = paged_db.list_conversations_page(limit=3, offset=2)

    assert page["total"] == 8
    assert len(page["rows"]) == 3
    filtered = paged_db.list_conversations_page(
        limit=10, offset=0, project="/tmp/project-a", kind="cli", origin="worker"
    )
    assert filtered["total"] == 7
    assert {row["cascade_id"] for row in filtered["rows"]} == {f"c{i}" for i in range(7)}


def test_list_conversations_page_offset_limit_no_loss_no_duplicates(paged_db: Indexer):
    """Walking pages covers every row exactly once."""
    for i in range(11):
        _insert_conversation(paged_db, f"c{i:02d}", created_at=1000 + i)

    seen: list[str] = []
    for offset in (0, 4, 8):
        seen.extend(
            row["cascade_id"]
            for row in paged_db.list_conversations_page(limit=4, offset=offset)["rows"]
        )

    assert len(seen) == 11
    assert len(set(seen)) == 11
    assert set(seen) == {f"c{i:02d}" for i in range(11)}


def test_list_conversations_page_boundary_on_created_at_duplicates(paged_db: Indexer):
    """The id tie-breaker makes page boundaries stable on duplicate created_at."""
    # Four rows share the same timestamp; a page boundary cuts through that tie.
    for i in range(4):
        _insert_conversation(paged_db, f"tie-{i}", created_at=1234.0)
    _insert_conversation(paged_db, "newer", created_at=2000.0)
    _insert_conversation(paged_db, "older", created_at=1000.0)

    first = paged_db.list_conversations_page(limit=3, offset=0)["rows"]
    second = paged_db.list_conversations_page(limit=3, offset=3)["rows"]

    first_ids = [row["cascade_id"] for row in first]
    second_ids = [row["cascade_id"] for row in second]
    assert not set(first_ids) & set(second_ids)
    assert first_ids + second_ids == ["newer", "tie-3", "tie-2", "tie-1", "tie-0", "older"]


def test_list_conversations_page_project_filter_is_segment_aware(paged_db: Indexer):
    """Multi-workspace filtering remains exact/path-segment aware."""
    _insert_conversation(
        paged_db,
        "multi",
        created_at=1,
        project_path="/tmp/worktree-main",
        workspace_dirs=["/tmp/worktree-main", "/tmp/secondary-lib/sub"],
    )
    _insert_conversation(paged_db, "other", created_at=2, project_path="/tmp/other")

    assert [
        row["cascade_id"]
        for row in paged_db.list_conversations_page(project="/tmp/secondary-lib")["rows"]
    ] == ["multi"]
    assert paged_db.list_conversations_page(project="/tmp/secondary")["rows"] == []


def test_list_filter_options_are_contextual(paged_db: Indexer):
    """Each option list honors the other active filters, not the current page."""
    _insert_conversation(
        paged_db,
        "a",
        created_at=1,
        project_path="/tmp/project-a",
        session_kind="cli",
        session_origin="worker",
        workspace_dirs=["/tmp/project-a", "/tmp/shared-lib"],
    )
    _insert_conversation(
        paged_db,
        "b",
        created_at=2,
        project_path="/tmp/project-b",
        session_kind="desktop",
        session_origin="user",
    )

    options = paged_db.list_filter_options(kind="cli")

    assert options["kind"] == ["cli", "desktop"]
    assert options["project"] == ["/tmp/project-a", "/tmp/shared-lib"]
    assert options["origin"] == ["worker"]

    options = paged_db.list_filter_options(project="/tmp/project-a", origin="worker")
    assert options["kind"] == ["cli"]


def test_imported_conversations_are_in_rows_total_and_options(paged_db: Indexer):
    """Rows imported through dcr unpack remain first-class archive entries."""
    _insert_conversation(
        paged_db,
        "imported-one",
        created_at=1,
        project_path="/tmp/imported-project",
        session_kind="acp",
        session_origin="transferred",
        imported=1,
    )

    page = paged_db.list_conversations_page()
    options = paged_db.list_filter_options()

    assert page["total"] == 1
    assert page["rows"][0]["cascade_id"] == "imported-one"
    assert page["rows"][0]["imported"] == 1
    assert options["project"] == ["/tmp/imported-project"]
    assert options["kind"] == ["acp"]
    assert options["origin"] == ["transferred"]


def test_list_conversations_page_rejects_invalid_bounds(paged_db: Indexer):
    """The primitive validates positive limit and non-negative offset."""
    with pytest.raises(ValueError):
        paged_db.list_conversations_page(limit=0)
    with pytest.raises(ValueError):
        paged_db.list_conversations_page(limit=-1)
    with pytest.raises(ValueError):
        paged_db.list_conversations_page(offset=-1)
