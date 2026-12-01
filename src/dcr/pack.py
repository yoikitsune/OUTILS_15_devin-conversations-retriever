"""Pack/unpack conversations for transfer between DCR databases (ADR-0012).

Exports selected ``devin_local`` conversations into a compressed SQLite bundle
(``.dcrpack``), and imports them into another DCR database. The bundle is a
standalone SQLite file (data tables only, no FTS5/triggers) compressed with
gzip. On import, IDs are remapped and ``imported=1`` is set to exempt the
conversations from sync archival.

See ``docs/decisions/0012-pack-unpack-transfer.md`` for the full rationale.
"""

from __future__ import annotations

import datetime
import gzip
import sqlite3
import tempfile
from pathlib import Path
from typing import Any

from dcr.indexer import Indexer, _project_filter

# Bundle format version — bump when the bundle structure changes.
# Unpack checks this and refuses bundles from incompatible future versions.
BUNDLE_FORMAT_VERSION = 1

# Tables copied into the bundle, in dependency order (parents before children).
# Each entry is (table_name, column_list_without_id, has_conversation_id).
# The ``id`` column is preserved as-is in the bundle for internal consistency.
_BUNDLE_SCHEMA = """
CREATE TABLE _meta (
    key TEXT PRIMARY KEY,
    value TEXT
);

CREATE TABLE conversations (
    id INTEGER PRIMARY KEY,
    cascade_id TEXT UNIQUE NOT NULL,
    trajectory_id TEXT,
    title TEXT,
    trajectory_type INTEGER,
    source INTEGER,
    project_path TEXT,
    git_branch TEXT,
    model TEXT,
    created_at REAL,
    updated_at REAL,
    step_count INTEGER DEFAULT 0,
    round_count INTEGER DEFAULT 0,
    checkpoint_count INTEGER DEFAULT 0,
    pb_mtime REAL DEFAULT 0,
    pb_size INTEGER DEFAULT 0,
    archived INTEGER DEFAULT 0,
    archived_at TEXT,
    indexed_at TEXT,
    source_type TEXT DEFAULT 'cascade',
    agent_mode TEXT,
    credit_cost REAL,
    acu_cost REAL,
    imported INTEGER DEFAULT 0,
    session_kind TEXT,
    session_origin TEXT,
    workspace_dirs TEXT
);

CREATE TABLE rounds (
    id INTEGER PRIMARY KEY,
    conversation_id INTEGER NOT NULL,
    round_number INTEGER NOT NULL,
    prompt TEXT,
    start_step INTEGER,
    end_step INTEGER
);

CREATE TABLE steps (
    id INTEGER PRIMARY KEY,
    conversation_id INTEGER NOT NULL,
    step_index INTEGER NOT NULL,
    type INTEGER,
    status INTEGER,
    variant_field INTEGER,
    content_text TEXT,
    timestamp REAL,
    model TEXT,
    role TEXT,
    thinking TEXT,
    tool_calls_json TEXT,
    tool_call_id TEXT,
    node_id INTEGER,
    parent_node_id INTEGER,
    on_main_chain INTEGER
);

CREATE TABLE checkpoints (
    id INTEGER PRIMARY KEY,
    conversation_id INTEGER NOT NULL,
    step_index INTEGER NOT NULL,
    checkpoint_index INTEGER,
    user_intent TEXT,
    session_summary TEXT,
    code_change_summary TEXT,
    memory_summary TEXT,
    conversation_title TEXT,
    plan_snapshot TEXT,
    intent_only INTEGER DEFAULT 0,
    included_step_index_start INTEGER,
    included_step_index_end INTEGER,
    edited_files TEXT
);

CREATE TABLE tool_calls (
    id INTEGER PRIMARY KEY,
    conversation_id INTEGER NOT NULL,
    step_id INTEGER,
    tool_call_id TEXT,
    tool_name TEXT,
    arguments_json TEXT,
    result_step_id INTEGER,
    result_text TEXT
);

CREATE INDEX idx_bundle_rounds_conv ON rounds(conversation_id);
CREATE INDEX idx_bundle_steps_conv ON steps(conversation_id);
CREATE INDEX idx_bundle_checkpoints_conv ON checkpoints(conversation_id);
CREATE INDEX idx_bundle_tool_calls_conv ON tool_calls(conversation_id);
"""

# Column lists for each table (excluding ``id`` which is preserved as-is).
_CONV_COLUMNS = [
    "cascade_id", "trajectory_id", "title", "trajectory_type", "source",
    "project_path", "git_branch", "model", "created_at", "updated_at",
    "step_count", "round_count", "checkpoint_count", "pb_mtime", "pb_size",
    "archived", "archived_at", "indexed_at", "source_type", "agent_mode",
    "credit_cost", "acu_cost", "imported",
    # Session classification/context (additive; absent in format-v1 bundles
    # written before these fields existed).
    "session_kind", "session_origin", "workspace_dirs",
]
_ROUND_COLUMNS = ["conversation_id", "round_number", "prompt", "start_step", "end_step"]
_STEP_COLUMNS = [
    "conversation_id", "step_index", "type", "status", "variant_field",
    "content_text", "timestamp", "model", "role", "thinking",
    "tool_calls_json", "tool_call_id", "node_id", "parent_node_id", "on_main_chain",
]
_CHECKPOINT_COLUMNS = [
    "conversation_id", "step_index", "checkpoint_index", "user_intent",
    "session_summary", "code_change_summary", "memory_summary",
    "conversation_title", "plan_snapshot", "intent_only",
    "included_step_index_start", "included_step_index_end", "edited_files",
]
_TC_COLUMNS = [
    "conversation_id", "step_id", "tool_call_id", "tool_name",
    "arguments_json", "result_step_id", "result_text",
]

_CHILD_TABLES = [
    ("rounds", _ROUND_COLUMNS),
    ("steps", _STEP_COLUMNS),
    ("checkpoints", _CHECKPOINT_COLUMNS),
    ("tool_calls", _TC_COLUMNS),
]


def _select_conversation_ids(
    idx: Indexer,
    cascade_ids: list[str] | None = None,
    project: str | None = None,
    date_from: float | None = None,
    date_to: float | None = None,
) -> list[int]:
    """Select devin_local conversation IDs matching the given filters.

    Args:
        idx: Source indexer (initialized).
        cascade_ids: If given, restrict to these cascade_ids (UUID or numeric
            DB id, resolved to numeric DB id).
        project: If given, filter by project path (exact or path-prefix) across project_path and workspace_dirs.
        date_from: If given, only conversations created after this timestamp.
        date_to: If given, only conversations created before this timestamp.

    Returns:
        List of numeric conversation IDs (``conversations.id``).
    """
    conditions = ["source_type = 'devin_local'"]
    params: list[Any] = []

    if cascade_ids:
        # Resolve each to a numeric DB id (could be UUID or numeric).
        numeric_ids: list[int] = []
        for cid in cascade_ids:
            if cid.isdigit():
                numeric_ids.append(int(cid))
            else:
                cur = idx.conn.execute(
                    "SELECT id FROM conversations WHERE cascade_id = ?",
                    (cid,),
                )
                row = cur.fetchone()
                if row:
                    numeric_ids.append(row[0])
        if not numeric_ids:
            return []
        placeholders = ",".join("?" * len(numeric_ids))
        conditions.append(f"id IN ({placeholders})")
        params.extend(numeric_ids)

    if project:
        condition, condition_params = _project_filter("conversations", project)
        conditions.append(condition)
        params.extend(condition_params)

    if date_from is not None:
        conditions.append("created_at >= ?")
        params.append(date_from)

    if date_to is not None:
        conditions.append("created_at <= ?")
        params.append(date_to)

    where = " AND ".join(conditions)
    cur = idx.conn.execute(
        f"SELECT id FROM conversations WHERE {where} ORDER BY created_at DESC",
        params,
    )
    return [row[0] for row in cur.fetchall()]


def pack_conversations(
    idx: Indexer,
    cascade_ids: list[str] | None = None,
    project: str | None = None,
    date_from: float | None = None,
    date_to: float | None = None,
) -> bytes:
    """Pack selected devin_local conversations into a compressed SQLite bundle.

    Args:
        idx: Source indexer (initialized, with sync if desired by caller).
        cascade_ids: If given, restrict to these cascade_ids or numeric DB ids.
        project: If given, filter by project path (exact or prefix).
        date_from: If given, only conversations created after this timestamp.
        date_to: If given, only conversations created before this timestamp.

    Returns:
        Gzip-compressed SQLite bytes (the ``.dcrpack`` content).
    """
    conv_ids = _select_conversation_ids(
        idx, cascade_ids=cascade_ids, project=project,
        date_from=date_from, date_to=date_to,
    )

    # Build bundle in a temp file.
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as tmp:
        bundle_path = Path(tmp.name)

    try:
        conn = sqlite3.connect(str(bundle_path))
        conn.executescript(_BUNDLE_SCHEMA)

        # _meta header
        now = datetime.datetime.now().isoformat()
        conn.execute(
            "INSERT INTO _meta (key, value) VALUES (?, ?), (?, ?), (?, ?)",
            ("format_version", str(BUNDLE_FORMAT_VERSION),
             "created_at", now,
             "conversation_count", str(len(conv_ids))),
        )

        if not conv_ids:
            conn.commit()
            conn.close()
            return gzip.compress(bundle_path.read_bytes())

        # Copy conversations
        placeholders = ",".join("?" * len(conv_ids))
        cols = ", ".join(_CONV_COLUMNS)
        cur = idx.conn.execute(
            f"SELECT id, {cols} FROM conversations WHERE id IN ({placeholders})",
            conv_ids,
        )
        rows = cur.fetchall()
        for row in rows:
            old_id = row[0]
            col_values = row[1:]
            # Reset archived and imported in the bundle — unpack will set imported=1.
            col_list = list(col_values)
            # archived is at index 14 (0-based in _CONV_COLUMNS)
            col_list[_CONV_COLUMNS.index("archived")] = 0
            col_list[_CONV_COLUMNS.index("archived_at")] = None
            col_list[_CONV_COLUMNS.index("imported")] = 0
            conn.execute(
                f"INSERT INTO conversations (id, {cols}) VALUES (?, {', '.join('?' * len(_CONV_COLUMNS))})",
                (old_id, *col_list),
            )

        # Copy child tables
        for table, columns in _CHILD_TABLES:
            cols = ", ".join(columns)
            cur = idx.conn.execute(
                f"SELECT id, {cols} FROM {table} WHERE conversation_id IN ({placeholders})",
                conv_ids,
            )
            rows = cur.fetchall()
            for row in rows:
                old_id = row[0]
                conn.execute(
                    f"INSERT INTO {table} (id, {cols}) VALUES (?, {', '.join('?' * len(columns))})",
                    row,
                )

        conn.commit()
        conn.close()

        return gzip.compress(bundle_path.read_bytes())
    finally:
        bundle_path.unlink(missing_ok=True)


def unpack_bundle(
    idx: Indexer,
    bundle_bytes: bytes,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Import conversations from a compressed SQLite bundle into the target DB.

    On conflict (same ``cascade_id``), the existing conversation is updated
    (children replaced, ID preserved). All imported conversations are marked
    ``imported=1`` to exempt them from sync archival.

    Args:
        idx: Target indexer (initialized).
        bundle_bytes: Gzip-compressed SQLite bytes (from :func:`pack_conversations`
            or read from a ``.dcrpack`` file).
        dry_run: If True, list what would be imported without writing.

    Returns:
        Dict with keys: ``imported`` (count), ``updated`` (count), ``skipped``
        (count), ``conversations`` (list of dicts with cascade_id, title,
        action), ``format_version`` (int).
    """
    raw = gzip.decompress(bundle_bytes)

    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as tmp:
        bundle_path = Path(tmp.name)
        bundle_path.write_bytes(raw)

    bconn: sqlite3.Connection | None = None
    try:
        bconn = sqlite3.connect(str(bundle_path))
        bconn.row_factory = sqlite3.Row

        # Check format version
        cur = bconn.execute("SELECT value FROM _meta WHERE key = 'format_version'")
        row = cur.fetchone()
        fmt_version = int(row[0]) if row else 0
        if fmt_version > BUNDLE_FORMAT_VERSION:
            raise ValueError(
                f"Bundle format version {fmt_version} is newer than supported "
                f"({BUNDLE_FORMAT_VERSION}). Upgrade dcr to import this bundle."
            )

        # List conversations in bundle
        cur = bconn.execute(
            "SELECT id, cascade_id, title, project_path, source_type FROM conversations"
        )
        bundle_convs = [dict(row) for row in cur.fetchall()]

        # Additive schema compatibility: bundles written before the session
        # classification fields existed do not have these columns. Select only
        # the columns present, then re-expand with NULL defaults.
        bundle_conv_columns = {
            row[1] for row in bconn.execute("PRAGMA table_info(conversations)").fetchall()
        }
        selectable_conv_columns = [c for c in _CONV_COLUMNS if c in bundle_conv_columns]

        result: dict[str, Any] = {
            "imported": 0,
            "updated": 0,
            "skipped": 0,
            "conversations": [],
            "format_version": fmt_version,
        }

        if dry_run:
            for bc in bundle_convs:
                cur = idx.conn.execute(
                    "SELECT id FROM conversations WHERE cascade_id = ?",
                    (bc["cascade_id"],),
                )
                existing = cur.fetchone()
                action = "update" if existing else "new"
                result["conversations"].append({
                    "cascade_id": bc["cascade_id"],
                    "title": bc["title"],
                    "action": action,
                })
                if action == "new":
                    result["imported"] += 1
                else:
                    result["updated"] += 1
            bconn.close()
            bconn = None
            return result

        for bc in bundle_convs:
            old_conv_id = bc["id"]
            cascade_id = bc["cascade_id"]

            # Fetch all column values available in the bundle for this conversation.
            cur = bconn.execute(
                f"SELECT {', '.join(selectable_conv_columns)} FROM conversations WHERE id = ?",
                (old_conv_id,),
            )
            present_vals = dict(zip(selectable_conv_columns, cur.fetchone()))
            vals = [present_vals.get(c) for c in _CONV_COLUMNS]

            # Split vals into logical groups (by _CONV_COLUMNS index):
            #   0: cascade_id
            #   1-14: trajectory_id .. pb_size
            #   15-17: archived, archived_at, indexed_at (overridden on import)
            #   18-21: source_type, agent_mode, credit_cost, acu_cost
            #   22: imported (overridden to 1 on import)
            #   23-25: session_kind, session_origin, workspace_dirs
            core_vals = vals[1:15]       # trajectory_id .. pb_size
            src_vals = vals[18:22]       # source_type .. acu_cost
            session_vals = vals[23:26]   # session classification/context

            # Check if conversation exists in target
            cur = idx.conn.execute(
                "SELECT id FROM conversations WHERE cascade_id = ?",
                (cascade_id,),
            )
            existing = cur.fetchone()
            is_update = existing is not None

            if is_update:
                conv_id = existing[0]
                idx.conn.execute(
                    """UPDATE conversations SET
                       trajectory_id = ?, title = ?, trajectory_type = ?, source = ?,
                       project_path = ?, git_branch = ?, model = ?,
                       created_at = ?, updated_at = ?,
                       step_count = ?, round_count = ?, checkpoint_count = ?,
                       pb_mtime = ?, pb_size = ?,
                       archived = 0, archived_at = NULL,
                       indexed_at = datetime('now'),
                       source_type = ?, agent_mode = ?, credit_cost = ?, acu_cost = ?,
                       session_kind = ?, session_origin = ?, workspace_dirs = ?,
                       imported = 1
                       WHERE id = ?""",
                    (*core_vals, *src_vals, *session_vals, conv_id),
                )
                # Delete old child rows (triggers clean FTS5)
                for table, _ in _CHILD_TABLES:
                    idx.conn.execute(
                        f"DELETE FROM {table} WHERE conversation_id = ?",
                        (conv_id,),
                    )
            else:
                cur2 = idx.conn.execute(
                    """INSERT INTO conversations
                       (cascade_id, trajectory_id, title, trajectory_type, source,
                        project_path, git_branch, model, created_at, updated_at,
                        step_count, round_count, checkpoint_count, pb_mtime, pb_size,
                        archived, archived_at, indexed_at, source_type, agent_mode,
                        credit_cost, acu_cost, imported,
                        session_kind, session_origin, workspace_dirs)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, NULL, datetime('now'), ?, ?, ?, ?, 1, ?, ?, ?)""",
                    (cascade_id, *core_vals, *src_vals, *session_vals),
                )
                conv_id = cur2.lastrowid

            # Copy child tables with ID remapping
            # Build old_step_id → new_step_id mapping for tool_calls
            step_id_map: dict[int, int] = {}

            # Steps first (tool_calls reference them)
            cur = bconn.execute(
                f"SELECT id, {', '.join(_STEP_COLUMNS)} FROM steps WHERE conversation_id = ? ORDER BY step_index",
                (old_conv_id,),
            )
            for row in cur.fetchall():
                old_step_id = row["id"]
                vals = [row[c] for c in _STEP_COLUMNS]
                # Replace conversation_id with new
                vals[0] = conv_id
                cols = ", ".join(_STEP_COLUMNS)
                placeholders = ", ".join("?" * len(_STEP_COLUMNS))
                cur2 = idx.conn.execute(
                    f"INSERT INTO steps ({cols}) VALUES ({placeholders})",
                    vals,
                )
                step_id_map[old_step_id] = cur2.lastrowid

            # Rounds, checkpoints (just remap conversation_id)
            for table, columns in [("rounds", _ROUND_COLUMNS), ("checkpoints", _CHECKPOINT_COLUMNS)]:
                cur = bconn.execute(
                    f"SELECT {', '.join(columns)} FROM {table} WHERE conversation_id = ?",
                    (old_conv_id,),
                )
                for row in cur.fetchall():
                    vals = [row[c] for c in columns]
                    vals[0] = conv_id  # remap conversation_id
                    cols = ", ".join(columns)
                    placeholders = ", ".join("?" * len(columns))
                    idx.conn.execute(
                        f"INSERT INTO {table} ({cols}) VALUES ({placeholders})",
                        vals,
                    )

            # Tool calls (remap conversation_id, step_id, result_step_id)
            cur = bconn.execute(
                f"SELECT {', '.join(_TC_COLUMNS)} FROM tool_calls WHERE conversation_id = ? ORDER BY id",
                (old_conv_id,),
            )
            for row in cur.fetchall():
                vals = [row[c] for c in _TC_COLUMNS]
                vals[0] = conv_id  # conversation_id
                vals[1] = step_id_map.get(vals[1])  # step_id
                vals[5] = step_id_map.get(vals[5]) if vals[5] is not None else None  # result_step_id
                cols = ", ".join(_TC_COLUMNS)
                placeholders = ", ".join("?" * len(_TC_COLUMNS))
                idx.conn.execute(
                    f"INSERT INTO tool_calls ({cols}) VALUES ({placeholders})",
                    vals,
                )

            idx.conn.commit()

            action = "update" if is_update else "new"
            if action == "new":
                result["imported"] += 1
            else:
                result["updated"] += 1
            result["conversations"].append({
                "cascade_id": cascade_id,
                "title": bc["title"],
                "action": action,
            })

        bconn.close()
        bconn = None
        return result
    finally:
        if bconn is not None:
            bconn.close()
        bundle_path.unlink(missing_ok=True)


def backup_database(
    idx: Indexer,
    output_path: Path | str | None = None,
) -> Path:
    """Create a consistent backup of the DCR database (ADR-0013).

    Uses ``sqlite3.Connection.backup()`` — the SQLite online backup API that
    produces a consistent copy even in WAL mode (handles WAL checkpoint
    automatically). The backup is a complete, functional SQLite database.

    Args:
        idx: Indexer connected to the source database.
        output_path: Destination path for the backup. If None, defaults to
            ``dcr.db.YYYYMMDD-HHMMSS`` in the same directory as the source DB.

    Returns:
        The path to the created backup file.
    """
    if output_path is None:
        timestamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        output_path = idx.db_path.parent / f"{idx.db_path.name}.{timestamp}"
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    # Use the SQLite online backup API — consistent even in WAL mode.
    src_conn = idx.conn  # triggers lazy connection if needed
    dest_conn = sqlite3.connect(str(output_path))
    try:
        src_conn.backup(dest_conn)
    finally:
        dest_conn.close()

    return output_path


def restore_database(
    idx: Indexer,
    backup_path: Path | str,
    force: bool = False,
) -> dict[str, Any]:
    """Restore the DCR database from a backup file (ADR-0013).

    Validates the backup, checks for potential data loss (current DB has more
    conversations than the backup), and overwrites the current DB.

    Args:
        idx: Indexer connected to the current database (will be closed and
            overwritten).
        backup_path: Path to the backup file.
        force: If True, skip the data-loss safety check.

    Returns:
        Dict with keys: ``restored`` (bool), ``backup_conversations`` (int),
        ``current_conversations`` (int), ``backup_path`` (str).

    Raises:
        ValueError: If the backup is invalid or if the safety check fails
            (current DB has more conversations) and ``force`` is False.
    """
    backup_path = Path(backup_path)
    if not backup_path.exists():
        raise ValueError(f"Backup file not found: {backup_path}")

    # Validate the backup is a readable SQLite DB with DCR tables.
    try:
        bconn = sqlite3.connect(str(backup_path))
        tables = [row[0] for row in bconn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()]
        if "conversations" not in tables:
            bconn.close()
            raise ValueError(
                f"Backup file is not a valid DCR database (no 'conversations' table): {backup_path}"
            )
        backup_conv_count = bconn.execute(
            "SELECT COUNT(*) FROM conversations"
        ).fetchone()[0]
        bconn.close()
    except sqlite3.DatabaseError as exc:
        raise ValueError(f"Backup file is not a valid SQLite database: {exc}") from exc

    # Check current DB conversation count.
    current_conv_count = idx.conn.execute(
        "SELECT COUNT(*) FROM conversations"
    ).fetchone()[0]

    if not force and current_conv_count > backup_conv_count:
        raise ValueError(
            f"Safety check failed: current DB has {current_conv_count} conversations, "
            f"but backup has only {backup_conv_count}. Restoring would lose "
            f"{current_conv_count - backup_conv_count} conversation(s). "
            f"Use --force to override."
        )

    # Close the current connection before overwriting the file.
    db_path = idx.db_path
    idx.close()

    # Overwrite the DB file (and clean up WAL/SHM sidecars).
    import shutil
    shutil.copy2(str(backup_path), str(db_path))
    for suffix in ("-wal", "-shm"):
        sidecar = Path(str(db_path) + suffix)
        if sidecar.exists():
            sidecar.unlink()

    return {
        "restored": True,
        "backup_conversations": backup_conv_count,
        "current_conversations": current_conv_count,
        "backup_path": str(backup_path),
    }
