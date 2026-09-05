"""Tests for dcr.pack module (ADR-0012 — pack/unpack transfer)."""

from __future__ import annotations

import gzip
import sqlite3
from pathlib import Path

import pytest

from dcr.indexer import Indexer
from dcr.parser import (
    CheckpointInfo,
    RoundInfo,
    StepInfo,
    TrajectoryInfo,
)
from dcr.pack import (
    BUNDLE_FORMAT_VERSION,
    backup_database,
    pack_conversations,
    restore_database,
    unpack_bundle,
)


# --- Fixtures ---


@pytest.fixture
def source_idx(tmp_path: Path) -> Indexer:
    """Source indexer with two devin_local conversations + one cascade."""
    idx = Indexer(db_path=tmp_path / "source.db")
    idx.init_schema()

    # Devin Local conversation 1
    traj1 = TrajectoryInfo(
        trajectory_id="traj-dl-1",
        cascade_id="dl-uuid-001",
        source_type="devin_local",
        project_path="/home/user/project-a",
        agent_mode="normal",
        credit_cost=1.5,
        acu_cost=10.0,
        title_override="First DL conversation",
        created_at_override=1700000000.0,
        updated_at_override=1700100000.0,
        steps=[
            StepInfo(index=0, variant_field=19, content_text="Hello world",
                     role="user", on_main_chain=1, timestamp=1700000000.0),
            StepInfo(index=1, variant_field=20, content_text="Hi there!",
                     role="assistant", on_main_chain=1, model="gpt-4",
                     timestamp=1700001000.0,
                     thinking="I should greet the user",
                     tool_calls_json='[{"id": "tc-1", "name": "read_file", "arguments": {"path": "/tmp/test.txt"}}]'),
            StepInfo(index=2, variant_field=37, content_text="File contents here",
                     role="tool", on_main_chain=1, tool_call_id="tc-1",
                     timestamp=1700002000.0),
        ],
        rounds=[
            RoundInfo(round_number=1, prompt="Hello world", start_step=0, end_step=2),
        ],
        checkpoints=[
            CheckpointInfo(step_index=2, checkpoint_index=0,
                           user_intent="User said hello",
                           session_summary="Greeted user",
                           conversation_title="First DL conversation"),
        ],
    )
    idx.index_trajectory(traj1, cascade_id="dl-uuid-001")

    # Devin Local conversation 2
    traj2 = TrajectoryInfo(
        trajectory_id="traj-dl-2",
        cascade_id="dl-uuid-002",
        source_type="devin_local",
        project_path="/home/user/project-b",
        title_override="Second DL conversation",
        created_at_override=1700200000.0,
        updated_at_override=1700300000.0,
        steps=[
            StepInfo(index=0, variant_field=19, content_text="Help me code",
                     role="user", on_main_chain=1, timestamp=1700200000.0),
            StepInfo(index=1, variant_field=20, content_text="Sure!",
                     role="assistant", on_main_chain=1, timestamp=1700201000.0),
        ],
        rounds=[
            RoundInfo(round_number=1, prompt="Help me code", start_step=0, end_step=1),
        ],
    )
    idx.index_trajectory(traj2, cascade_id="dl-uuid-002")

    # Cascade conversation (should be excluded from pack)
    traj_c = TrajectoryInfo(
        trajectory_id="traj-c-1",
        cascade_id="c-uuid-001",
        source_type="cascade",
        project_path="/home/user/project-a",
        steps=[
            StepInfo(index=0, variant_field=19, content_text="Cascade hello"),
        ],
    )
    idx.index_trajectory(traj_c, cascade_id="c-uuid-001")

    yield idx
    idx.close()


@pytest.fixture
def target_idx(tmp_path: Path) -> Indexer:
    """Empty target indexer."""
    idx = Indexer(db_path=tmp_path / "target.db")
    idx.init_schema()
    yield idx
    idx.close()


def _conv_count(idx: Indexer) -> int:
    """Count conversations in the DB."""
    cur = idx.conn.execute("SELECT COUNT(*) FROM conversations")
    return cur.fetchone()[0]


def _get_conv(idx: Indexer, cascade_id: str) -> dict:
    """Get a full conversation by cascade_id."""
    conv = idx.get_conversation(cascade_id)
    assert conv is not None, f"Conversation {cascade_id} not found"
    return conv


# --- Pack tests ---


def test_pack_all_devlocal_only(source_idx: Indexer):
    """pack with no filters exports only devin_local conversations."""
    bundle = pack_conversations(source_idx)
    raw = gzip.decompress(bundle)
    # Write to temp file and inspect
    import tempfile
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as tmp:
        tmp.write(raw)
        tmp_path = Path(tmp.name)
    try:
        conn = sqlite3.connect(str(tmp_path))
        count = conn.execute(
            "SELECT COUNT(*) FROM conversations WHERE source_type = 'devin_local'"
        ).fetchone()[0]
        cascade_count = conn.execute(
            "SELECT COUNT(*) FROM conversations WHERE source_type = 'cascade'"
        ).fetchone()[0]
        fmt = conn.execute("SELECT value FROM _meta WHERE key = 'format_version'").fetchone()[0]
        conn.close()
    finally:
        tmp_path.unlink(missing_ok=True)

    assert count == 2
    assert cascade_count == 0
    assert int(fmt) == BUNDLE_FORMAT_VERSION


def test_pack_by_cascade_id(source_idx: Indexer):
    """pack with specific cascade_ids exports only those conversations."""
    bundle = pack_conversations(source_idx, cascade_ids=["dl-uuid-001"])
    raw = gzip.decompress(bundle)
    import tempfile
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as tmp:
        tmp.write(raw)
        tmp_path = Path(tmp.name)
    try:
        conn = sqlite3.connect(str(tmp_path))
        count = conn.execute("SELECT COUNT(*) FROM conversations").fetchone()[0]
        cascade_id = conn.execute("SELECT cascade_id FROM conversations").fetchone()[0]
        conn.close()
    finally:
        tmp_path.unlink(missing_ok=True)

    assert count == 1
    assert cascade_id == "dl-uuid-001"


def test_pack_by_numeric_id(source_idx: Indexer):
    """pack accepts numeric DB ids."""
    bundle = pack_conversations(source_idx, cascade_ids=["2"])
    raw = gzip.decompress(bundle)
    import tempfile
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as tmp:
        tmp.write(raw)
        tmp_path = Path(tmp.name)
    try:
        conn = sqlite3.connect(str(tmp_path))
        count = conn.execute("SELECT COUNT(*) FROM conversations").fetchone()[0]
        conn.close()
    finally:
        tmp_path.unlink(missing_ok=True)

    assert count == 1


def test_pack_by_project(source_idx: Indexer):
    """pack with --project filter."""
    bundle = pack_conversations(source_idx, project="/home/user/project-a")
    raw = gzip.decompress(bundle)
    import tempfile
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as tmp:
        tmp.write(raw)
        tmp_path = Path(tmp.name)
    try:
        conn = sqlite3.connect(str(tmp_path))
        count = conn.execute("SELECT COUNT(*) FROM conversations").fetchone()[0]
        conn.close()
    finally:
        tmp_path.unlink(missing_ok=True)

    # Only dl-uuid-001 has project-a (cascade is excluded even though it has project-a)
    assert count == 1


def test_pack_empty_bundle(source_idx: Indexer):
    """pack with no matching conversations produces a valid empty bundle."""
    bundle = pack_conversations(source_idx, cascade_ids=["nonexistent-uuid"])
    raw = gzip.decompress(bundle)
    import tempfile
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as tmp:
        tmp.write(raw)
        tmp_path = Path(tmp.name)
    try:
        conn = sqlite3.connect(str(tmp_path))
        count = conn.execute("SELECT COUNT(*) FROM conversations").fetchone()[0]
        meta_count = conn.execute(
            "SELECT value FROM _meta WHERE key = 'conversation_count'"
        ).fetchone()[0]
        conn.close()
    finally:
        tmp_path.unlink(missing_ok=True)

    assert count == 0
    assert int(meta_count) == 0


# --- Unpack tests ---


def test_unpack_round_trip(source_idx: Indexer, target_idx: Indexer):
    """Pack from source, unpack into target — all data preserved."""
    bundle = pack_conversations(source_idx)
    result = unpack_bundle(target_idx, bundle)

    assert result["imported"] == 2
    assert result["updated"] == 0
    assert _conv_count(target_idx) == 2

    # Verify conversation 1 content
    conv1 = _get_conv(target_idx, "dl-uuid-001")
    assert conv1["title"] == "First DL conversation"
    assert conv1["source_type"] == "devin_local"
    assert conv1["project_path"] == "/home/user/project-a"
    assert conv1["agent_mode"] == "normal"
    assert conv1["credit_cost"] == 1.5
    assert conv1["imported"] == 1
    assert conv1["archived"] == 0
    assert len(conv1["steps"]) == 3
    assert len(conv1["rounds"]) == 1
    assert len(conv1["checkpoints"]) == 1
    assert len(conv1["tool_calls"]) == 1

    # Verify step content
    step0 = conv1["steps"][0]
    assert step0["content_text"] == "Hello world"
    assert step0["role"] == "user"
    assert step0["on_main_chain"] == 1

    step1 = conv1["steps"][1]
    assert step1["thinking"] == "I should greet the user"
    assert step1["tool_calls_json"] is not None

    # Verify tool_calls remapping (step_id and result_step_id should be valid)
    tc = conv1["tool_calls"][0]
    assert tc["tool_name"] == "read_file"
    assert tc["step_id"] is not None
    assert tc["result_step_id"] is not None
    # The step_id should point to the assistant step (index 1)
    cur = target_idx.conn.execute(
        "SELECT step_index FROM steps WHERE id = ?", (tc["step_id"],)
    )
    assert cur.fetchone()[0] == 1
    # The result_step_id should point to the tool step (index 2)
    cur = target_idx.conn.execute(
        "SELECT step_index FROM steps WHERE id = ?", (tc["result_step_id"],)
    )
    assert cur.fetchone()[0] == 2

    # Verify conversation 2
    conv2 = _get_conv(target_idx, "dl-uuid-002")
    assert conv2["title"] == "Second DL conversation"
    assert conv2["imported"] == 1


def test_unpack_dry_run(source_idx: Indexer, target_idx: Indexer):
    """dry_run lists conversations without writing."""
    bundle = pack_conversations(source_idx)
    result = unpack_bundle(target_idx, bundle, dry_run=True)

    assert result["imported"] == 2
    assert result["updated"] == 0
    assert len(result["conversations"]) == 2
    assert _conv_count(target_idx) == 0  # nothing written


def test_unpack_update_existing(source_idx: Indexer, target_idx: Indexer):
    """Re-importing the same bundle updates existing conversations (idempotent)."""
    bundle = pack_conversations(source_idx)

    # First import
    result1 = unpack_bundle(target_idx, bundle)
    assert result1["imported"] == 2
    assert result1["updated"] == 0

    # Second import — should update, not duplicate
    result2 = unpack_bundle(target_idx, bundle)
    assert result2["imported"] == 0
    assert result2["updated"] == 2
    assert _conv_count(target_idx) == 2  # no duplicates


def test_unpack_imported_flag_set(source_idx: Indexer, target_idx: Indexer):
    """Imported conversations have imported=1."""
    bundle = pack_conversations(source_idx)
    unpack_bundle(target_idx, bundle)

    cur = target_idx.conn.execute(
        "SELECT imported FROM conversations WHERE cascade_id = 'dl-uuid-001'"
    )
    assert cur.fetchone()[0] == 1


def test_unpack_fts5_rebuilt(source_idx: Indexer, target_idx: Indexer):
    """FTS5 index is rebuilt via triggers after unpack — search works."""
    from dcr.search import SearchEngine

    bundle = pack_conversations(source_idx)
    unpack_bundle(target_idx, bundle)

    engine = SearchEngine(db_path=target_idx.db_path, auto_sync=False)
    results = engine.search("Hello world", limit=10)
    engine.close()

    assert results.total >= 1
    # The imported conversation should be searchable
    found = any(r.source_table for r in results.results)
    assert found


# --- Sync exemption tests ---


def _make_fake_sessions_db(path: Path) -> None:
    """Create a minimal sessions.db that DevinLocalReader can read (empty)."""
    conn = sqlite3.connect(str(path))
    conn.execute(
        """CREATE TABLE sessions (
            id TEXT PRIMARY KEY,
            title TEXT,
            model TEXT,
            agent_mode TEXT,
            working_directory TEXT,
            created_at REAL,
            last_activity_at REAL,
            main_chain_id INTEGER,
            metadata TEXT
        )"""
    )
    conn.execute("CREATE TABLE refinery_schema_history (version INTEGER)")
    conn.execute("INSERT INTO refinery_schema_history VALUES (1)")
    conn.commit()
    conn.close()


def test_unpack_exempt_from_sync_archival(source_idx: Indexer, target_idx: Indexer, tmp_path: Path):
    """Imported conversations are not archived by _sync_devin_local."""
    bundle = pack_conversations(source_idx)
    unpack_bundle(target_idx, bundle)

    # Create a fake sessions.db with NO sessions (so all devin_local would be archived)
    fake_db = tmp_path / "fake_sessions.db"
    _make_fake_sessions_db(fake_db)

    # Run sync — imported conversations should NOT be archived
    result = target_idx.sync(devin_local_db=fake_db)
    assert result["archived"] == 0

    # Verify conversations are still active
    cur = target_idx.conn.execute(
        "SELECT archived FROM conversations WHERE cascade_id = 'dl-uuid-001'"
    )
    assert cur.fetchone()[0] == 0


def test_non_imported_still_archived(source_idx: Indexer, target_idx: Indexer, tmp_path: Path):
    """Non-imported devin_local conversations ARE still archived by sync."""
    # Manually insert a non-imported devin_local conversation in target
    traj = TrajectoryInfo(
        trajectory_id="traj-local",
        cascade_id="local-uuid-001",
        source_type="devin_local",
        steps=[StepInfo(index=0, variant_field=19, content_text="local")],
    )
    target_idx.index_trajectory(traj, cascade_id="local-uuid-001")

    # Create a fake sessions.db that doesn't have this session
    fake_db = tmp_path / "fake_sessions2.db"
    _make_fake_sessions_db(fake_db)

    result = target_idx.sync(devin_local_db=fake_db)
    # The non-imported conversation should be archived
    assert result["archived"] >= 1

    cur = target_idx.conn.execute(
        "SELECT archived FROM conversations WHERE cascade_id = 'local-uuid-001'"
    )
    assert cur.fetchone()[0] == 1


# --- Error handling ---


def test_unpack_future_format_version(target_idx: Indexer, tmp_path: Path):
    """Bundle with future format version is rejected."""
    import tempfile

    # Create a bundle with format_version = 999
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as tmp:
        tmp_path2 = Path(tmp.name)
    conn = sqlite3.connect(str(tmp_path2))
    conn.execute("CREATE TABLE _meta (key TEXT PRIMARY KEY, value TEXT)")
    conn.execute("INSERT INTO _meta VALUES ('format_version', '999')")
    conn.execute("CREATE TABLE conversations (id INTEGER PRIMARY KEY, cascade_id TEXT)")
    conn.commit()
    conn.close()
    try:
        bundle = gzip.compress(tmp_path2.read_bytes())
    finally:
        tmp_path2.unlink(missing_ok=True)

    with pytest.raises(ValueError, match="newer than supported"):
        unpack_bundle(target_idx, bundle)


def test_unpack_invalid_gzip(target_idx: Indexer):
    """Invalid gzip data raises an error."""
    with pytest.raises(Exception):
        unpack_bundle(target_idx, b"not a gzip file")


# --- Backup / Restore tests (ADR-0013) ---


def test_backup_creates_valid_copy(source_idx: Indexer, tmp_path: Path):
    """backup_database creates a valid, queryable copy of the DB."""
    backup_path = backup_database(source_idx, output_path=tmp_path / "backup.db")

    assert backup_path.exists()
    # The backup should be a valid SQLite DB with the same conversations
    bconn = sqlite3.connect(str(backup_path))
    count = bconn.execute("SELECT COUNT(*) FROM conversations").fetchone()[0]
    bconn.close()

    assert count == 3  # 2 devin_local + 1 cascade


def test_backup_default_filename(source_idx: Indexer):
    """backup with no output path creates a timestamped file next to the DB."""
    backup_path = backup_database(source_idx)

    assert backup_path.exists()
    assert backup_path.parent == source_idx.db_path.parent
    assert source_idx.db_path.name in backup_path.name  # dcr.db.YYYYMMDD-HHMMSS
    backup_path.unlink(missing_ok=True)


def test_backup_wal_consistency(source_idx: Indexer, tmp_path: Path):
    """backup produces a consistent copy even in WAL mode.

    The indexer enables WAL mode. We write via a separate connection (simulating
    a concurrent writer) and commit, leaving the data in the WAL. The backup
    API checkpoints the WAL automatically.
    """
    # Write via a separate connection (committed to WAL, not yet checkpointed)
    other_conn = sqlite3.connect(str(source_idx.db_path))
    other_conn.execute(
        "INSERT INTO conversations (cascade_id, source_type) VALUES ('wal-test', 'devin_local')"
    )
    other_conn.commit()
    other_conn.close()

    backup_path = backup_database(source_idx, output_path=tmp_path / "wal_backup.db")

    # The backup should include the WAL data (API backup checkpoints WAL)
    bconn = sqlite3.connect(str(backup_path))
    count = bconn.execute("SELECT COUNT(*) FROM conversations").fetchone()[0]
    bconn.close()

    assert count == 4  # 3 original + 1 wal-test
    # Clean up the extra row from the source
    source_idx.conn.execute("DELETE FROM conversations WHERE cascade_id = 'wal-test'")
    source_idx.conn.commit()


def test_restore_round_trip(source_idx: Indexer, tmp_path: Path):
    """backup then restore gives back the same data."""
    backup_path = backup_database(source_idx, output_path=tmp_path / "backup.db")

    # Create a target DB and restore into it
    target_db = tmp_path / "target.db"
    target = Indexer(db_path=target_db)
    target.init_schema()
    result = restore_database(target, backup_path)

    assert result["restored"] is True
    assert result["backup_conversations"] == 3

    # Reopen and verify
    target2 = Indexer(db_path=target_db)
    target2.init_schema()
    count = target2.conn.execute("SELECT COUNT(*) FROM conversations").fetchone()[0]
    target2.close()

    assert count == 3


def test_restore_safety_check(source_idx: Indexer, tmp_path: Path):
    """restore refuses if current DB has more conversations than backup."""
    # Create a backup of the source (3 conversations)
    backup_path = backup_database(source_idx, output_path=tmp_path / "backup.db")

    # Create a target with MORE conversations
    target_db = tmp_path / "target.db"
    target = Indexer(db_path=target_db)
    target.init_schema()
    # Add 5 conversations to the target
    for i in range(5):
        traj = TrajectoryInfo(
            trajectory_id=f"traj-{i}",
            cascade_id=f"uuid-{i}",
            source_type="devin_local",
            steps=[StepInfo(index=0, variant_field=19, content_text=f"msg {i}")],
        )
        target.index_trajectory(traj, cascade_id=f"uuid-{i}")

    # Restore should refuse (5 > 3)
    with pytest.raises(ValueError, match="Safety check failed"):
        restore_database(target, backup_path)

    target.close()


def test_restore_force_overrides_safety_check(source_idx: Indexer, tmp_path: Path):
    """restore --force overrides the safety check."""
    backup_path = backup_database(source_idx, output_path=tmp_path / "backup.db")

    target_db = tmp_path / "target.db"
    target = Indexer(db_path=target_db)
    target.init_schema()
    for i in range(5):
        traj = TrajectoryInfo(
            trajectory_id=f"traj-{i}",
            cascade_id=f"uuid-{i}",
            source_type="devin_local",
            steps=[StepInfo(index=0, variant_field=19, content_text=f"msg {i}")],
        )
        target.index_trajectory(traj, cascade_id=f"uuid-{i}")

    # Force restore — should succeed
    result = restore_database(target, backup_path, force=True)
    assert result["restored"] is True

    # Verify the target now has 3 conversations (the backup's count)
    target2 = Indexer(db_path=target_db)
    target2.init_schema()
    count = target2.conn.execute("SELECT COUNT(*) FROM conversations").fetchone()[0]
    target2.close()

    assert count == 3


def test_restore_invalid_backup(tmp_path: Path):
    """restore rejects a non-SQLite file."""
    fake_backup = tmp_path / "fake.db"
    fake_backup.write_text("not a database")

    target = Indexer(db_path=tmp_path / "target.db")
    target.init_schema()

    with pytest.raises(ValueError, match="not a valid SQLite database"):
        restore_database(target, fake_backup)

    target.close()


def test_restore_missing_backup(tmp_path: Path):
    """restore rejects a non-existent file."""
    target = Indexer(db_path=tmp_path / "target.db")
    target.init_schema()

    with pytest.raises(ValueError, match="Backup file not found"):
        restore_database(target, tmp_path / "nonexistent.db")

    target.close()


def test_restore_non_dcr_database(tmp_path: Path):
    """restore rejects a valid SQLite DB without DCR tables."""
    fake_backup = tmp_path / "notdcr.db"
    conn = sqlite3.connect(str(fake_backup))
    conn.execute("CREATE TABLE other (id INTEGER)")
    conn.commit()
    conn.close()

    target = Indexer(db_path=tmp_path / "target.db")
    target.init_schema()

    with pytest.raises(ValueError, match="not a valid DCR database"):
        restore_database(target, fake_backup)

    target.close()
