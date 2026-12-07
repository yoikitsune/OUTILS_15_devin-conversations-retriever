"""SQLite + FTS5 indexer for Windsurf Cascade conversations.

Stores parsed trajectory data in SQLite with FTS5 full-text search
on conversation content (prompts, step text, checkpoint summaries).

See docs/architecture.md for schema design.
"""

from __future__ import annotations

import json
import logging
import os
import sqlite3
import sys
from dataclasses import asdict
from pathlib import Path
from typing import Any

from dcr.parser import TrajectoryInfo

logger = logging.getLogger(__name__)

if sys.platform == "win32":
    # Windows: use %LOCALAPPDATA%\dcr\ (conventional local app data location).
    DEFAULT_DB_PATH = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "dcr" / "dcr.db"
else:
    DEFAULT_DB_PATH = Path.home() / ".local" / "share" / "dcr" / "dcr.db"
DEFAULT_CASCADE_DIR = Path.home() / ".codeium" / "windsurf" / "cascade"

_checkout_warning_emitted = False


def _running_from_checkout() -> bool:
    """Return True when the dcr package is imported from a source checkout."""
    for parent in Path(__file__).resolve().parents:
        if parent.name in ("site-packages", "dist-packages"):
            return False
        if (parent / "pyproject.toml").is_file():
            return True
    return False


def resolve_db_path(explicit: Path | str | None = None) -> Path:
    """Resolve the database path.

    Precedence: explicit argument, then the ``DCR_DB_PATH`` environment
    variable, then the stable default (``~/.local/share/dcr/dcr.db``).

    When the package runs from a development checkout and neither an explicit
    path nor ``DCR_DB_PATH`` is set, a one-time warning is printed to stderr so
    the canonical archive is not used by accident in development.

    Args:
        explicit: Explicit path (CLI ``--db``). Takes precedence over the
            environment variable.

    Returns:
        The resolved database path.
    """
    if explicit is not None:
        return Path(explicit)
    env_path = os.environ.get("DCR_DB_PATH")
    if env_path:
        return Path(env_path)
    global _checkout_warning_emitted
    if not _checkout_warning_emitted and _running_from_checkout():
        _checkout_warning_emitted = True
        print(
            "WARNING: dcr runs from a development checkout and uses the canonical "
            f"database {DEFAULT_DB_PATH}. Use scripts/dcr-dev (or DCR_DB_PATH) for "
            "development.",
            file=sys.stderr,
        )
    return DEFAULT_DB_PATH


SCHEMA_SQL = """
-- Main tables
CREATE TABLE IF NOT EXISTS conversations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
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
    indexed_at TEXT DEFAULT (datetime('now')),
    -- Devin Local enrichment (ADR-0005). NULL for Cascade.
    source_type TEXT DEFAULT 'cascade',
    agent_mode TEXT,
    credit_cost REAL,
    acu_cost REAL,
    -- Devin Local session classification/context (session 1096 conventions).
    -- workspace_dirs is a JSON array serialized as TEXT.
    session_kind TEXT,
    session_origin TEXT,
    workspace_dirs TEXT,
    -- ADR-0012: conversations imported via `dcr unpack` are exempt from
    -- sync archival (they have no row in the local sessions.db).
    imported INTEGER DEFAULT 0
);

CREATE TABLE IF NOT EXISTS rounds (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id INTEGER NOT NULL,
    round_number INTEGER NOT NULL,
    prompt TEXT,
    start_step INTEGER,
    end_step INTEGER,
    FOREIGN KEY (conversation_id) REFERENCES conversations(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS steps (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id INTEGER NOT NULL,
    step_index INTEGER NOT NULL,
    type INTEGER,
    status INTEGER,
    variant_field INTEGER,
    content_text TEXT,
    timestamp REAL,
    model TEXT,
    -- Devin Local enrichment (ADR-0005). NULL for Cascade.
    role TEXT,
    thinking TEXT,
    tool_calls_json TEXT,
    tool_call_id TEXT,
    node_id INTEGER,
    parent_node_id INTEGER,
    on_main_chain INTEGER,
    FOREIGN KEY (conversation_id) REFERENCES conversations(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS checkpoints (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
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
    edited_files TEXT,
    FOREIGN KEY (conversation_id) REFERENCES conversations(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS tool_calls (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id INTEGER NOT NULL,
    step_id INTEGER,
    tool_call_id TEXT,
    tool_name TEXT,
    arguments_json TEXT,
    result_step_id INTEGER,
    result_text TEXT,
    FOREIGN KEY (conversation_id) REFERENCES conversations(id) ON DELETE CASCADE
);

-- FTS5 virtual tables for full-text search
CREATE VIRTUAL TABLE IF NOT EXISTS rounds_fts USING fts5(
    prompt,
    content='rounds',
    content_rowid='id',
    tokenize='unicode61'
);

CREATE VIRTUAL TABLE IF NOT EXISTS steps_fts USING fts5(
    content_text,
    content='steps',
    content_rowid='id',
    tokenize='unicode61'
);

CREATE VIRTUAL TABLE IF NOT EXISTS checkpoints_fts USING fts5(
    user_intent,
    session_summary,
    code_change_summary,
    memory_summary,
    conversation_title,
    content='checkpoints',
    content_rowid='id',
    tokenize='unicode61'
);

CREATE VIRTUAL TABLE IF NOT EXISTS tool_calls_fts USING fts5(
    arguments_json,
    result_text,
    content='tool_calls',
    content_rowid='id',
    tokenize='unicode61'
);

-- Triggers to keep FTS5 in sync with main tables
CREATE TRIGGER IF NOT EXISTS rounds_ai AFTER INSERT ON rounds BEGIN
    INSERT INTO rounds_fts(rowid, prompt) VALUES (new.id, new.prompt);
END;

CREATE TRIGGER IF NOT EXISTS rounds_ad AFTER DELETE ON rounds BEGIN
    INSERT INTO rounds_fts(rounds_fts, rowid, prompt) VALUES ('delete', old.id, old.prompt);
END;

CREATE TRIGGER IF NOT EXISTS rounds_au AFTER UPDATE ON rounds BEGIN
    INSERT INTO rounds_fts(rounds_fts, rowid, prompt) VALUES ('delete', old.id, old.prompt);
    INSERT INTO rounds_fts(rowid, prompt) VALUES (new.id, new.prompt);
END;

CREATE TRIGGER IF NOT EXISTS steps_ai AFTER INSERT ON steps BEGIN
    INSERT INTO steps_fts(rowid, content_text) VALUES (new.id, new.content_text);
END;

CREATE TRIGGER IF NOT EXISTS steps_ad AFTER DELETE ON steps BEGIN
    INSERT INTO steps_fts(steps_fts, rowid, content_text) VALUES ('delete', old.id, old.content_text);
END;

CREATE TRIGGER IF NOT EXISTS steps_au AFTER UPDATE ON steps BEGIN
    INSERT INTO steps_fts(steps_fts, rowid, content_text) VALUES ('delete', old.id, old.content_text);
    INSERT INTO steps_fts(rowid, content_text) VALUES (new.id, new.content_text);
END;

CREATE TRIGGER IF NOT EXISTS checkpoints_ai AFTER INSERT ON checkpoints BEGIN
    INSERT INTO checkpoints_fts(rowid, user_intent, session_summary, code_change_summary, memory_summary, conversation_title)
    VALUES (new.id, new.user_intent, new.session_summary, new.code_change_summary, new.memory_summary, new.conversation_title);
END;

CREATE TRIGGER IF NOT EXISTS checkpoints_ad AFTER DELETE ON checkpoints BEGIN
    INSERT INTO checkpoints_fts(checkpoints_fts, rowid, user_intent, session_summary, code_change_summary, memory_summary, conversation_title)
    VALUES ('delete', old.id, old.user_intent, old.session_summary, old.code_change_summary, old.memory_summary, old.conversation_title);
END;

CREATE TRIGGER IF NOT EXISTS checkpoints_au AFTER UPDATE ON checkpoints BEGIN
    INSERT INTO checkpoints_fts(checkpoints_fts, rowid, user_intent, session_summary, code_change_summary, memory_summary, conversation_title)
    VALUES ('delete', old.id, old.user_intent, old.session_summary, old.code_change_summary, old.memory_summary, old.conversation_title);
    INSERT INTO checkpoints_fts(rowid, user_intent, session_summary, code_change_summary, memory_summary, conversation_title)
    VALUES (new.id, new.user_intent, new.session_summary, new.code_change_summary, new.memory_summary, new.conversation_title);
END;

CREATE TRIGGER IF NOT EXISTS tool_calls_ai AFTER INSERT ON tool_calls BEGIN
    INSERT INTO tool_calls_fts(rowid, arguments_json, result_text) VALUES (new.id, new.arguments_json, new.result_text);
END;

CREATE TRIGGER IF NOT EXISTS tool_calls_ad AFTER DELETE ON tool_calls BEGIN
    INSERT INTO tool_calls_fts(tool_calls_fts, rowid, arguments_json, result_text) VALUES ('delete', old.id, old.arguments_json, old.result_text);
END;

CREATE TRIGGER IF NOT EXISTS tool_calls_au AFTER UPDATE ON tool_calls BEGIN
    INSERT INTO tool_calls_fts(tool_calls_fts, rowid, arguments_json, result_text) VALUES ('delete', old.id, old.arguments_json, old.result_text);
    INSERT INTO tool_calls_fts(rowid, arguments_json, result_text) VALUES (new.id, new.arguments_json, new.result_text);
END;

-- Index for faster cascade_id lookups
CREATE INDEX IF NOT EXISTS idx_conversations_cascade_id ON conversations(cascade_id);
CREATE INDEX IF NOT EXISTS idx_conversations_project_path ON conversations(project_path);
CREATE INDEX IF NOT EXISTS idx_conversations_created_at ON conversations(created_at);
CREATE INDEX IF NOT EXISTS idx_rounds_conversation_id ON rounds(conversation_id);
CREATE INDEX IF NOT EXISTS idx_steps_conversation_id ON steps(conversation_id);
CREATE INDEX IF NOT EXISTS idx_checkpoints_conversation_id ON checkpoints(conversation_id);
CREATE INDEX IF NOT EXISTS idx_tool_calls_conversation_id ON tool_calls(conversation_id);
CREATE INDEX IF NOT EXISTS idx_tool_calls_tool_call_id ON tool_calls(tool_call_id);
"""

MIGRATION_SQL = [
    "ALTER TABLE conversations ADD COLUMN archived INTEGER DEFAULT 0",
    "ALTER TABLE conversations ADD COLUMN archived_at TEXT",
    "CREATE INDEX IF NOT EXISTS idx_conversations_archived ON conversations(archived)",
    # Devin Local enrichment (ADR-0005). Idempotent — OperationalError
    # (column already exists) is swallowed by init_schema().
    "ALTER TABLE conversations ADD COLUMN source_type TEXT DEFAULT 'cascade'",
    "ALTER TABLE conversations ADD COLUMN agent_mode TEXT",
    "ALTER TABLE conversations ADD COLUMN credit_cost REAL",
    "ALTER TABLE conversations ADD COLUMN acu_cost REAL",
    "ALTER TABLE steps ADD COLUMN role TEXT",
    "ALTER TABLE steps ADD COLUMN thinking TEXT",
    "ALTER TABLE steps ADD COLUMN tool_calls_json TEXT",
    "ALTER TABLE steps ADD COLUMN tool_call_id TEXT",
    "ALTER TABLE steps ADD COLUMN node_id INTEGER",
    "ALTER TABLE steps ADD COLUMN parent_node_id INTEGER",
    "ALTER TABLE steps ADD COLUMN on_main_chain INTEGER",
    "CREATE INDEX IF NOT EXISTS idx_conversations_source_type ON conversations(source_type)",
    "CREATE INDEX IF NOT EXISTS idx_steps_node_id ON steps(node_id)",
    "CREATE INDEX IF NOT EXISTS idx_steps_on_main_chain ON steps(on_main_chain)",
    # ADR-0012: imported flag for conversations transferred via dcr unpack.
    "ALTER TABLE conversations ADD COLUMN imported INTEGER DEFAULT 0",
    "CREATE INDEX IF NOT EXISTS idx_conversations_imported ON conversations(imported)",
    # Devin Local session classification/context (session 1096 conventions).
    "ALTER TABLE conversations ADD COLUMN session_kind TEXT",
    "ALTER TABLE conversations ADD COLUMN session_origin TEXT",
    "ALTER TABLE conversations ADD COLUMN workspace_dirs TEXT",
    "CREATE INDEX IF NOT EXISTS idx_conversations_session_kind ON conversations(session_kind)",
    "CREATE INDEX IF NOT EXISTS idx_conversations_session_origin ON conversations(session_origin)",
]


def _decode_workspace_dirs(raw: Any) -> list[str]:
    """Decode the SQL TEXT representation of workspace_dirs into a list."""
    if not raw or not isinstance(raw, str):
        return []
    try:
        parsed = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return []
    if not isinstance(parsed, list):
        return []
    return [item for item in parsed if isinstance(item, str) and item]


def _project_filter(alias: str, project: str) -> tuple[str, list[str]]:
    """Return the SQL condition and params for exact/path-prefix project matching.

    The match is segment-aware (``/proj`` matches ``/proj`` and
    ``/proj/sub`` but not ``/project``), mirroring the historical ``dcr list``
    filter. For Devin Local conversations the condition also inspects every
    directory in the JSON ``workspace_dirs`` array.
    """
    prefix = project + "/%"
    condition = (
        f"({alias}.project_path = ? OR {alias}.project_path LIKE ? "
        f"OR EXISTS (SELECT 1 FROM json_each({alias}.workspace_dirs) AS ws "
        f"WHERE ws.value = ? OR ws.value LIKE ?))"
    )
    return condition, [project, prefix, project, prefix]


def _conversation_filter_where(
    project: str | None = None,
    source_type: str | None = None,
    kind: str | None = None,
    origin: str | None = None,
) -> tuple[str, list[Any]]:
    """Build the shared WHERE clause for conversation list/filter queries."""
    conditions: list[str] = []
    params: list[Any] = []
    if project:
        condition, condition_params = _project_filter("conversations", project)
        conditions.append(condition)
        params.extend(condition_params)
    if source_type:
        conditions.append("source_type = ?")
        params.append(source_type)
    if kind:
        if kind == "cascade":
            conditions.append("source_type = 'cascade'")
        else:
            conditions.append("session_kind = ?")
            params.append(kind)
    if origin:
        conditions.append("session_origin = ?")
        params.append(origin)
    where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    return where, params


class Indexer:
    """SQLite + FTS5 indexer for conversation data."""

    def __init__(self, db_path: Path | str | None = None) -> None:
        """Initialize the indexer.

        Args:
            db_path: Path to the SQLite database file.
                If None, uses ``DCR_DB_PATH`` when set, else DEFAULT_DB_PATH
                (~/.local/share/dcr/dcr.db). See :func:`resolve_db_path`.
        """
        self.db_path = resolve_db_path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn: sqlite3.Connection | None = None

    @property
    def conn(self) -> sqlite3.Connection:
        """Lazy connection with foreign keys enabled."""
        if self._conn is None:
            self._conn = sqlite3.connect(str(self.db_path))
            self._conn.execute("PRAGMA foreign_keys = ON")
            self._conn.execute("PRAGMA journal_mode = WAL")
        return self._conn

    def init_schema(self) -> None:
        """Create database schema if not exists, and run migrations."""
        self.conn.executescript(SCHEMA_SQL)
        for stmt in MIGRATION_SQL:
            try:
                self.conn.execute(stmt)
            except sqlite3.OperationalError:
                pass  # Column already exists
        self.conn.commit()

    def close(self) -> None:
        """Close the database connection."""
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    def __enter__(self) -> Indexer:
        self.init_schema()
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        self.close()

    def is_indexed(self, cascade_id: str, pb_mtime: float, pb_size: int) -> bool:
        """Check if a conversation is already indexed with same mtime and size.

        Args:
            cascade_id: The cascade UUID (filename stem).
            pb_mtime: Modification time of the .pb file.
            pb_size: File size of the .pb file.

        Returns:
            True if already indexed with matching mtime and size.
        """
        cur = self.conn.execute(
            "SELECT pb_mtime, pb_size FROM conversations WHERE cascade_id = ?",
            (cascade_id,),
        )
        row = cur.fetchone()
        if row is None:
            return False
        return row[0] == pb_mtime and row[1] == pb_size

    def index_trajectory(
        self,
        traj: TrajectoryInfo,
        cascade_id: str,
        pb_mtime: float = 0.0,
        pb_size: int = 0,
    ) -> int:
        """Index a single parsed trajectory into the database.

        If a conversation with the same cascade_id already exists,
        it is updated in-place (preserving its numeric ID) and its
        child rows (rounds, steps, checkpoints) are replaced.

        Args:
            traj: Parsed TrajectoryInfo from dcr.parser.
            cascade_id: The cascade UUID (filename stem of the .pb file).
            pb_mtime: Modification time of the source .pb file.
            pb_size: Size of the source .pb file.

        Returns:
            The conversation_id (numeric primary key) of the indexed conversation.
        """
        self.init_schema()

        workspace_dirs_json = (
            json.dumps(traj.workspace_dirs or [], ensure_ascii=False)
            if traj.source_type == "devin_local"
            else None
        )

        # Check if conversation already exists (preserve stable numeric ID)
        cur = self.conn.execute(
            "SELECT id FROM conversations WHERE cascade_id = ?",
            (cascade_id,),
        )
        row = cur.fetchone()
        if row is not None:
            conv_id = row[0]
            # Update existing row, preserving the autoincrement ID
            self.conn.execute(
                """UPDATE conversations SET
                   trajectory_id = ?, title = ?, trajectory_type = ?, source = ?,
                   project_path = ?, git_branch = ?, model = ?,
                   created_at = ?, updated_at = ?,
                   step_count = ?, round_count = ?, checkpoint_count = ?,
                   pb_mtime = ?, pb_size = ?,
                   archived = 0, archived_at = NULL,
                   indexed_at = datetime('now'),
                   source_type = ?, agent_mode = ?, credit_cost = ?, acu_cost = ?,
                   session_kind = ?, session_origin = ?, workspace_dirs = ?
                   WHERE id = ?""",
                (
                    traj.trajectory_id,
                    traj.title,
                    traj.trajectory_type,
                    traj.source,
                    traj.project_path,
                    traj.git_branch,
                    traj.model,
                    traj.created_at,
                    traj.updated_at,
                    traj.step_count,
                    traj.round_count,
                    len(traj.checkpoints),
                    pb_mtime,
                    pb_size,
                    traj.source_type,
                    traj.agent_mode,
                    traj.credit_cost,
                    traj.acu_cost,
                    traj.session_kind,
                    traj.session_origin,
                    workspace_dirs_json,
                    conv_id,
                ),
            )
            # Delete old child rows (triggers will clean FTS5 entries)
            self.conn.execute("DELETE FROM rounds WHERE conversation_id = ?", (conv_id,))
            self.conn.execute("DELETE FROM tool_calls WHERE conversation_id = ?", (conv_id,))
            self.conn.execute("DELETE FROM steps WHERE conversation_id = ?", (conv_id,))
            self.conn.execute("DELETE FROM checkpoints WHERE conversation_id = ?", (conv_id,))
        else:
            # Insert new conversation
            cur = self.conn.execute(
                """INSERT INTO conversations
                   (cascade_id, trajectory_id, title, trajectory_type, source,
                    project_path, git_branch, model, created_at, updated_at,
                    step_count, round_count, checkpoint_count, pb_mtime, pb_size,
                    source_type, agent_mode, credit_cost, acu_cost,
                    session_kind, session_origin, workspace_dirs)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    cascade_id,
                    traj.trajectory_id,
                    traj.title,
                    traj.trajectory_type,
                    traj.source,
                    traj.project_path,
                    traj.git_branch,
                    traj.model,
                    traj.created_at,
                    traj.updated_at,
                    traj.step_count,
                    traj.round_count,
                    len(traj.checkpoints),
                    pb_mtime,
                    pb_size,
                    traj.source_type,
                    traj.agent_mode,
                    traj.credit_cost,
                    traj.acu_cost,
                    traj.session_kind,
                    traj.session_origin,
                    workspace_dirs_json,
                ),
            )
            conv_id = cur.lastrowid

        # Insert rounds
        for rnd in traj.rounds:
            self.conn.execute(
                """INSERT INTO rounds
                   (conversation_id, round_number, prompt, start_step, end_step)
                   VALUES (?, ?, ?, ?, ?)""",
                (conv_id, rnd.round_number, rnd.prompt, rnd.start_step, rnd.end_step),
            )

        # Insert steps (track rowids for tool_calls join)
        step_rowids: list[int] = []
        for step in traj.steps:
            cur = self.conn.execute(
                """INSERT INTO steps
                   (conversation_id, step_index, type, status, variant_field,
                    content_text, timestamp, model,
                    role, thinking, tool_calls_json, tool_call_id,
                    node_id, parent_node_id, on_main_chain)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    conv_id,
                    step.index,
                    step.type,
                    step.status,
                    step.variant_field,
                    step.content_text,
                    step.timestamp,
                    step.model,
                    step.role,
                    step.thinking,
                    step.tool_calls_json,
                    step.tool_call_id,
                    step.node_id,
                    step.parent_node_id,
                    step.on_main_chain,
                ),
            )
            step_rowids.append(cur.lastrowid)

        # Insert tool_calls (join assistant tool_calls with tool-role results)
        self._index_tool_calls(conv_id, traj.steps, step_rowids)

        # Insert checkpoints
        for cp in traj.checkpoints:
            self.conn.execute(
                """INSERT INTO checkpoints
                   (conversation_id, step_index, checkpoint_index,
                    user_intent, session_summary, code_change_summary,
                    memory_summary, conversation_title, plan_snapshot,
                    intent_only, included_step_index_start, included_step_index_end,
                    edited_files)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    conv_id,
                    cp.step_index,
                    cp.checkpoint_index,
                    cp.user_intent,
                    cp.session_summary,
                    cp.code_change_summary,
                    cp.memory_summary,
                    cp.conversation_title,
                    cp.plan_snapshot,
                    int(cp.intent_only),
                    cp.included_step_index_start,
                    cp.included_step_index_end,
                    "\n".join(cp.edited_files),
                ),
            )

        self.conn.commit()
        return conv_id

    def _index_tool_calls(
        self,
        conv_id: int,
        steps: list,
        step_rowids: list[int],
    ) -> None:
        """Populate the tool_calls table by joining tool call arrays with results.

        For each assistant step with ``tool_calls_json``, parses the JSON array
        and inserts one ``tool_calls`` row per call. The result text is looked
        up from tool-role steps matching on ``tool_call_id``.

        Args:
            conv_id: The conversation numeric ID.
            steps: The list of StepInfo objects (parallel to step_rowids).
            step_rowids: The DB rowids of the inserted steps.
        """
        import json as _json

        # Build tool_call_id → (step_rowid, content_text) map from tool-role steps.
        results: dict[str, tuple[int, str]] = {}
        for i, step in enumerate(steps):
            if step.role == "tool" and step.tool_call_id:
                results[step.tool_call_id] = (step_rowids[i], step.content_text or "")

        for i, step in enumerate(steps):
            if not step.tool_calls_json:
                continue
            try:
                calls = _json.loads(step.tool_calls_json)
            except (ValueError, TypeError):
                continue
            if not isinstance(calls, list):
                continue
            for call in calls:
                if not isinstance(call, dict):
                    continue
                tc_id = call.get("id")
                tool_name = call.get("name") or ""
                args_json = _json.dumps(call.get("arguments")) if call.get("arguments") is not None else None
                result_step_id, result_text = (None, None)
                if tc_id and tc_id in results:
                    result_step_id, result_text = results[tc_id]
                self.conn.execute(
                    """INSERT INTO tool_calls
                       (conversation_id, step_id, tool_call_id, tool_name,
                        arguments_json, result_step_id, result_text)
                       VALUES (?, ?, ?, ?, ?, ?, ?)""",
                    (conv_id, step_rowids[i], tc_id, tool_name, args_json, result_step_id, result_text),
                )

    def index_file(
        self,
        pb_path: Path,
        plaintext: bytes | None = None,
    ) -> int | None:
        """Decrypt, parse, and index a single .pb file.

        Args:
            pb_path: Path to the .pb file.
            plaintext: Pre-decrypted plaintext bytes. If None, decrypts from pb_path.

        Returns:
            conversation_id if indexed, None if skipped (already up-to-date).
        """
        from dcr.decrypt import decrypt_file
        from dcr.parser import parse

        self.init_schema()

        stat = pb_path.stat()
        cascade_id = pb_path.stem

        if self.is_indexed(cascade_id, stat.st_mtime, stat.st_size):
            return None

        if plaintext is None:
            plaintext = decrypt_file(pb_path)

        traj = parse(plaintext)
        return self.index_trajectory(
            traj,
            cascade_id=cascade_id,
            pb_mtime=stat.st_mtime,
            pb_size=stat.st_size,
        )

    def index_directory(
        self,
        input_dir: Path,
        force: bool = False,
    ) -> tuple[int, int, int, list[str]]:
        """Index all .pb files in a directory.

        Args:
            input_dir: Directory containing .pb files.
            force: If True, re-index all files even if unchanged.

        Returns:
            Tuple of (indexed_count, skipped_count, failed_count, error_messages).
        """
        from dcr.decrypt import decrypt_file
        from dcr.parser import parse

        self.init_schema()

        ok = 0
        skipped = 0
        failed = 0
        errors: list[str] = []

        for pb_path in sorted(input_dir.glob("*.pb")):
            try:
                stat = pb_path.stat()
                cascade_id = pb_path.stem

                if not force and self.is_indexed(cascade_id, stat.st_mtime, stat.st_size):
                    skipped += 1
                    continue

                traj = parse(decrypt_file(pb_path))
                self.index_trajectory(
                    traj,
                    cascade_id=cascade_id,
                    pb_mtime=stat.st_mtime,
                    pb_size=stat.st_size,
                )
                ok += 1
            except Exception as exc:
                failed += 1
                errors.append(f"{pb_path.name}: {exc}")

        return ok, skipped, failed, errors

    def sync(
        self,
        cascade_dir: Path | None = None,
        remove_stale: bool = False,
        devin_local_db: Path | str | None = None,
        recent: int | None = None,
    ) -> dict[str, Any]:
        """Synchronize the database with both Cascade and Devin Local sources.

        Scans for new/modified ``.pb`` files (Cascade) and new/modified
        sessions in ``sessions.db`` (Devin Local), indexing them.
        Conversations whose source file/row no longer exists are marked as
        archived (``archived=1``) but are NEVER deleted from the database.

        Missing sources are skipped silently (e.g. Cascade disabled).

        Args:
            cascade_dir: Directory containing ``.pb`` files.
                If None, uses ``DEFAULT_CASCADE_DIR``.
            remove_stale: Deprecated, ignored. Kept for backward compatibility.
                Stale conversations are always archived, never deleted.
            devin_local_db: Path to the Devin Local ``sessions.db``.
                If None, uses ``DEFAULT_DEVIN_LOCAL_DB``.
            recent: If set, only the ``recent`` most recently modified
                conversations **per source** are synced. Stale-archival is
                disabled in this mode: conversations outside the window are
                not "deleted", just not refreshed. Intended for dev loops
                where a full sync is too slow.

        Returns:
            Dict with top-level keys (new, updated, unchanged, archived,
            failed, errors) aggregating both sources, plus a ``sources`` key
            with per-source breakdowns (``cascade``, ``devin_local``).
        """
        if recent is not None and (
            not isinstance(recent, int) or isinstance(recent, bool) or recent <= 0
        ):
            raise ValueError("recent must be a positive integer")
        self.init_schema()

        cascade_res = self._sync_cascade(cascade_dir, recent=recent)
        devin_res = self._sync_devin_local(devin_local_db, recent=recent)

        # Aggregate top-level counts.
        agg: dict[str, Any] = {
            k: cascade_res[k] + devin_res[k]
            for k in ("new", "updated", "unchanged", "archived", "failed")
        }
        agg["errors"] = cascade_res["errors"] + devin_res["errors"]
        agg["sources"] = {"cascade": cascade_res, "devin_local": devin_res}
        # Backward-compat: expose devin_local counts at top level too.
        agg["devin_local"] = devin_res
        return agg

    def _sync_cascade(
        self,
        cascade_dir: Path | None = None,
        recent: int | None = None,
    ) -> dict[str, Any]:
        """Sync Cascade ``.pb`` files. See :meth:`sync` for the public API.

        Args:
            recent: When set, only the ``recent`` most recently modified
                ``.pb`` files are synced and stale-archival is skipped.

        Returns:
            Dict with keys: new, updated, unchanged, archived, failed, errors.
        """
        from dcr.decrypt import decrypt_file
        from dcr.parser import parse

        if cascade_dir is None:
            cascade_dir = DEFAULT_CASCADE_DIR

        empty = {"new": 0, "updated": 0, "unchanged": 0, "archived": 0,
                 "failed": 0, "errors": []}
        if not cascade_dir.exists():
            return empty

        # Scan .pb files on disk
        pb_files = {p.stem: p for p in cascade_dir.glob("*.pb")}
        if recent is not None:
            # Keep only the `recent` most recently modified files.
            pb_files = dict(
                sorted(
                    pb_files.items(),
                    key=lambda kv: kv[1].stat().st_mtime,
                    reverse=True,
                )[:recent]
            )

        # Get indexed Cascade cascade_ids only (don't touch Devin Local rows)
        cur = self.conn.execute(
            "SELECT cascade_id FROM conversations WHERE source_type = 'cascade'"
        )
        indexed_ids = {row[0] for row in cur.fetchall()}

        new = 0
        updated = 0
        unchanged = 0
        archived = 0
        failed = 0
        errors: list[str] = []

        # Index new/modified files
        for cascade_id, pb_path in sorted(pb_files.items()):
            try:
                stat = pb_path.stat()
                if self.is_indexed(cascade_id, stat.st_mtime, stat.st_size):
                    unchanged += 1
                    continue

                was_indexed = cascade_id in indexed_ids
                traj = parse(decrypt_file(pb_path))
                self.index_trajectory(
                    traj,
                    cascade_id=cascade_id,
                    pb_mtime=stat.st_mtime,
                    pb_size=stat.st_size,
                )
                if was_indexed:
                    updated += 1
                else:
                    new += 1
            except Exception as exc:
                failed += 1
                errors.append(f"{pb_path.name}: {exc}")

        # Archive Cascade conversations whose .pb file no longer exists.
        # Skipped in limited (recent=) mode: unseen files are outside the
        # sync window, not deleted.
        if recent is None:
            stale_ids = indexed_ids - set(pb_files.keys())
            for cascade_id in stale_ids:
                cur = self.conn.execute(
                    "UPDATE conversations SET archived = 1, archived_at = datetime('now') "
                    "WHERE cascade_id = ? AND source_type = 'cascade' AND archived = 0",
                    (cascade_id,),
                )
                archived += cur.rowcount
            if archived > 0:
                self.conn.commit()

        return {
            "new": new,
            "updated": updated,
            "unchanged": unchanged,
            "archived": archived,
            "failed": failed,
            "errors": errors,
        }

    def _sync_devin_local(
        self,
        db_path: Path | str | None = None,
        recent: int | None = None,
    ) -> dict[str, Any]:
        """Sync Devin Local sessions from ``sessions.db``.

        Incremental change detection — a session is re-indexed when ANY of:

        - ``sessions.last_activity_at`` is newer than the indexed
          ``updated_at`` (covers title/metadata changes),
        - ``MAX(message_nodes.created_at)`` is newer than the max
          ``steps.timestamp`` actually indexed (watermark — covers nodes
          appended after the last recorded activity),
        - the ``message_nodes`` row count differs from the indexed
          ``step_count`` (covers same-second appends and backdated
          batch inserts — ``last_activity_at`` is NOT bumped by all
          ``message_nodes`` writes, e.g. compaction/forest rewrites).

        Sessions absent from ``sessions.db`` are archived (never deleted).

        The source DB is opened read-only (``mode=ro``).

        Args:
            db_path: Path to the Devin Local ``sessions.db``.
                If None, uses ``DEFAULT_DEVIN_LOCAL_DB``.
            recent: When set, only the ``recent`` sessions with the highest
                ``last_activity_at`` are synced and stale-archival is skipped.

        Returns:
            Dict with keys: new, updated, unchanged, archived, failed, errors.
        """
        from dcr.devin_local import DEFAULT_DEVIN_LOCAL_DB, DevinLocalReader

        if db_path is None:
            db_path = DEFAULT_DEVIN_LOCAL_DB

        self.init_schema()

        empty = {"new": 0, "updated": 0, "unchanged": 0, "archived": 0,
                 "failed": 0, "errors": []}
        if not Path(db_path).exists():
            return empty

        new = 0
        updated = 0
        unchanged = 0
        archived = 0
        failed = 0
        errors: list[str] = []

        # Map indexed Devin Local session id → (updated_at, step_count,
        # max_step_ts) for the incremental check. max_step_ts is
        # MAX(steps.timestamp) — the newest node created_at actually
        # indexed — used as watermark because sessions.updated_at only
        # mirrors last_activity_at, which does NOT advance on every
        # message_nodes write. ADR-0012: imported conversations
        # (imported=1) are excluded — they have no row in sessions.db
        # and must not be re-synced or archived.
        cur = self.conn.execute(
            """SELECT c.cascade_id, c.updated_at, c.step_count, MAX(s.timestamp),
                      c.session_kind, c.workspace_dirs
               FROM conversations c
               LEFT JOIN steps s ON s.conversation_id = c.id
               WHERE c.source_type = 'devin_local' AND c.imported = 0
               GROUP BY c.cascade_id"""
        )
        indexed: dict[str, tuple[float, int, float, str | None, str | None]] = {
            row[0]: (row[1] or 0.0, row[2] or 0, row[3] or 0.0, row[4], row[5])
            for row in cur.fetchall()
        }

        try:
            reader = DevinLocalReader(db_path)
            reader.check_schema()
            sessions = reader.list_sessions()
            if recent is not None:
                # list_sessions orders by last_activity_at ASC — keep the tail.
                sessions = sessions[-recent:]
        except Exception as exc:
            return {"new": 0, "updated": 0, "unchanged": 0, "archived": 0,
                    "failed": 0, "errors": [f"devin_local: {exc}"]}

        # Per-session node stats: last node timestamp + row count.
        # One grouped scan — needed because sessions.last_activity_at
        # is not bumped by every message_nodes write. Isolated in its
        # own try: a sessions.db without message_nodes must not abort
        # the sync (archival of stale sessions must still run).
        node_stats: dict[str, tuple[float, int]] | None = {}
        try:
            node_stats = {
                row[0]: (float(row[1] or 0), row[2])
                for row in reader.conn.execute(
                    "SELECT session_id, MAX(created_at), COUNT(*) "
                    "FROM message_nodes GROUP BY session_id"
                )
            }
        except sqlite3.OperationalError:
            node_stats = None
            logger.warning(
                "devin_local: message_nodes stats unavailable — "
                "falling back to last_activity_at-only incremental check"
            )

        try:
            seen_ids: set[str] = set()
            for s in sessions:
                sid = s["id"]
                seen_ids.add(sid)
                last_activity = float(s["last_activity_at"]) if s["last_activity_at"] else 0.0
                prev = indexed.get(sid)
                if prev is not None:
                    prev_updated, prev_steps, prev_max_ts, prev_kind, prev_workspaces = prev
                    if node_stats is not None:
                        max_node_ts, node_count = node_stats.get(sid, (0.0, 0))
                    else:
                        max_node_ts, node_count = 0.0, prev_steps
                    # Schema backfill: rows indexed before the session fields
                    # existed must be re-read once even when their incremental
                    # watermarks are unchanged. session_origin is NOT a signal
                    # (NULL is legitimate); session_kind and workspace_dirs are
                    # always populated by the reader (ACP fallback + working
                    # directory fallback).
                    needs_kind_backfill = prev_kind is None or prev_workspaces is None
                    if (last_activity <= prev_updated
                            and max_node_ts <= prev_max_ts
                            and node_count == prev_steps
                            and not needs_kind_backfill):
                        unchanged += 1
                        continue
                try:
                    traj = reader.read_session(sid)
                    if traj is None:
                        continue
                    self.index_trajectory(traj, cascade_id=sid)
                    if prev is not None:
                        updated += 1
                    else:
                        new += 1
                except Exception as exc:
                    failed += 1
                    errors.append(f"devin_local:{sid}: {exc}")

            # Archive Devin Local sessions no longer in sessions.db.
            # Skipped in limited (recent=) mode: unseen sessions are outside
            # the sync window, not deleted.
            if recent is None:
                stale_ids = set(indexed.keys()) - seen_ids
                for sid in stale_ids:
                    cur = self.conn.execute(
                        "UPDATE conversations SET archived = 1, archived_at = datetime('now') "
                        "WHERE cascade_id = ? AND source_type = 'devin_local' AND archived = 0",
                        (sid,),
                    )
                    archived += cur.rowcount
                if archived > 0:
                    self.conn.commit()
        finally:
            reader.close()

        return {
            "new": new,
            "updated": updated,
            "unchanged": unchanged,
            "archived": archived,
            "failed": failed,
            "errors": errors,
        }

    def get_status(self) -> dict[str, Any]:
        """Return indexing status and statistics.

        Returns:
            Dict with conversation_count, step_count, round_count,
            checkpoint_count, db_path, db_size, plus per-source breakdowns
            under the ``sources`` key (``cascade``, ``devin_local``).
        """
        cur = self.conn.execute(
            """SELECT
                (SELECT COUNT(*) FROM conversations) as conv_count,
                (SELECT COUNT(*) FROM conversations WHERE archived = 0) as active_count,
                (SELECT COUNT(*) FROM conversations WHERE archived = 1) as archived_count,
                (SELECT COUNT(*) FROM steps) as step_count,
                (SELECT COUNT(*) FROM rounds) as round_count,
                (SELECT COUNT(*) FROM checkpoints) as cp_count,
                (SELECT COUNT(*) FROM tool_calls) as tc_count"""
        )
        row = cur.fetchone()
        conv_count, active_count, archived_count, step_count, round_count, cp_count, tc_count = row

        # Per-source breakdown (ADR-0005).
        sources: dict[str, dict[str, int]] = {}
        for src in ("cascade", "devin_local"):
            cur = self.conn.execute(
                """SELECT
                    (SELECT COUNT(*) FROM conversations WHERE source_type = ?) as convs,
                    (SELECT COUNT(*) FROM conversations WHERE source_type = ? AND archived = 0) as active,
                    (SELECT COUNT(*) FROM steps s JOIN conversations c ON s.conversation_id = c.id
                       WHERE c.source_type = ?) as steps,
                    (SELECT COUNT(*) FROM checkpoints cp JOIN conversations c ON cp.conversation_id = c.id
                       WHERE c.source_type = ?) as cps""",
                (src, src, src, src),
            )
            sc, sa, ss, scp = cur.fetchone()
            sources[src] = {
                "conversation_count": sc,
                "active_count": sa,
                "step_count": ss,
                "checkpoint_count": scp,
            }

        db_size = self.db_path.stat().st_size if self.db_path.exists() else 0

        # Devin Local schema version (Phase 3.1)
        devin_schema: dict[str, Any] = {}
        try:
            from dcr.devin_local import DEFAULT_DEVIN_LOCAL_DB, KNOWN_SCHEMA_VERSION, DevinLocalReader
            detected = None
            if DEFAULT_DEVIN_LOCAL_DB.exists():
                with DevinLocalReader(db_path=DEFAULT_DEVIN_LOCAL_DB) as reader:
                    detected = reader.schema_version()
            devin_schema = {
                "detected_version": detected,
                "known_version": KNOWN_SCHEMA_VERSION,
                "status": "ok" if detected is None or detected <= KNOWN_SCHEMA_VERSION else "ahead",
            }
        except Exception:
            devin_schema = {"detected_version": None, "known_version": None, "status": "unavailable"}

        return {
            "conversation_count": conv_count,
            "active_count": active_count,
            "archived_count": archived_count,
            "step_count": step_count,
            "round_count": round_count,
            "checkpoint_count": cp_count,
            "tool_call_count": tc_count,
            "db_path": str(self.db_path),
            "db_size": db_size,
            "sources": sources,
            "devin_schema": devin_schema,
        }

    def list_conversations(
        self,
        limit: int = 50,
        project: str | None = None,
        source_type: str | None = None,
        kind: str | None = None,
        origin: str | None = None,
    ) -> list[dict[str, Any]]:
        """List indexed conversations.

        Args:
            limit: Maximum number of conversations to return.
            project: If given, filter by project path (exact or path-prefix
                match) across ``project_path`` and every ``workspace_dirs`` entry.
            source_type: If given, filter by source type ("cascade" or "devin_local").
            kind: If given, filter by session kind. ``cascade`` selects Cascade
                conversations; other values match ``conversations.session_kind``.
            origin: If given, exact-match ``conversations.session_origin``.

        Returns:
            List of dicts with conversation metadata.
        """
        where, params = _conversation_filter_where(
            project=project, source_type=source_type, kind=kind, origin=origin
        )
        cur = self.conn.execute(
            f"""SELECT id, cascade_id, trajectory_id, title,
                      step_count, round_count, checkpoint_count,
                      project_path, git_branch, model, created_at, updated_at,
                      pb_mtime, indexed_at, archived, archived_at,
                      source_type, agent_mode, credit_cost, acu_cost,
                      session_kind, session_origin, workspace_dirs
               FROM conversations
               {where}
               ORDER BY created_at DESC
               LIMIT ?""",
            (*params, limit),
        )
        columns = [d[0] for d in cur.description]
        convs = [dict(zip(columns, row)) for row in cur.fetchall()]
        for conv in convs:
            conv["workspace_dirs"] = _decode_workspace_dirs(conv.get("workspace_dirs"))
        return convs

    def list_conversations_page(
        self,
        limit: int = 100,
        offset: int = 0,
        project: str | None = None,
        source_type: str | None = None,
        kind: str | None = None,
        origin: str | None = None,
    ) -> dict[str, Any]:
        """List one deterministic page of indexed conversations.

        Unlike :meth:`list_conversations` — kept unchanged for the CLI, pack,
        and legacy callers — this primitive returns both the page rows and the
        filtered total. Rows are ordered by ``created_at DESC, id DESC`` so
        ties on ``created_at`` cannot duplicate or drop rows at page
        boundaries. ``imported`` conversations are included: they are part of
        the permanent archive even though sync ignores them.

        Args:
            limit: Positive maximum number of rows to return.
            offset: Zero-based number of filtered rows to skip.
            project: Exact/segment-aware path-prefix project filter.
            source_type: Optional exact source type filter.
            kind: Optional session kind filter (``cascade`` selects Cascade rows).
            origin: Optional exact session origin filter.

        Returns:
            ``{"rows": [...], "total": <filtered row count>}``.

        Raises:
            ValueError: If ``limit`` is not positive or ``offset`` is negative.
        """
        if not isinstance(limit, int) or isinstance(limit, bool) or limit <= 0:
            raise ValueError("limit must be a positive integer")
        if not isinstance(offset, int) or isinstance(offset, bool) or offset < 0:
            raise ValueError("offset must be a non-negative integer")
        where, params = _conversation_filter_where(
            project=project, source_type=source_type, kind=kind, origin=origin
        )
        total = self.conn.execute(
            f"SELECT COUNT(*) FROM conversations {where}", params
        ).fetchone()[0]
        cur = self.conn.execute(
            f"""SELECT id, cascade_id, trajectory_id, title,
                      step_count, round_count, checkpoint_count,
                      project_path, git_branch, model, created_at, updated_at,
                      pb_mtime, indexed_at, archived, archived_at,
                      source_type, agent_mode, credit_cost, acu_cost,
                      session_kind, session_origin, workspace_dirs, imported
               FROM conversations
               {where}
               ORDER BY created_at DESC, id DESC
               LIMIT ? OFFSET ?""",
            (*params, limit, offset),
        )
        columns = [d[0] for d in cur.description]
        rows = [dict(zip(columns, row)) for row in cur.fetchall()]
        for row in rows:
            row["workspace_dirs"] = _decode_workspace_dirs(row.get("workspace_dirs"))
        return {"rows": rows, "total": total}

    def list_filter_options(
        self,
        project: str | None = None,
        kind: str | None = None,
        origin: str | None = None,
    ) -> dict[str, list[str]]:
        """Return contextual filter options computed on the filtered archive.

        For each filter dimension, its own active value is ignored while the
        other active filters are applied. Thus the options of one select are
        those compatible with the *other* selects, and they are computed over
        the archive rather than over the current page.
        """
        specs = {
            "kind": {"project": project, "kind": None, "origin": origin},
            "project": {"project": None, "kind": kind, "origin": origin},
            "origin": {"project": project, "kind": kind, "origin": None},
        }
        result: dict[str, list[str]] = {}
        for dimension, filters in specs.items():
            where, params = _conversation_filter_where(**filters)
            cur = self.conn.execute(
                f"""SELECT project_path, source_type, session_kind, session_origin,
                          workspace_dirs
                   FROM conversations
                   {where}""",
                params,
            )
            kinds: set[str] = set()
            projects: set[str] = set()
            origins: set[str] = set()
            for project_path, source_type, session_kind, session_origin, workspace_raw in cur:
                if source_type == "cascade":
                    kinds.add("cascade")
                elif session_kind:
                    kinds.add(session_kind)
                if project_path:
                    projects.add(project_path)
                for workspace in _decode_workspace_dirs(workspace_raw):
                    projects.add(workspace)
                if session_origin:
                    origins.add(session_origin)
            if dimension == "kind":
                result["kind"] = sorted(kinds)
            elif dimension == "project":
                result["project"] = sorted(projects)
            else:
                result["origin"] = sorted(origins)
        return result

    def get_conversation(self, cascade_id: str) -> dict[str, Any] | None:
        """Get a conversation with its rounds, steps, and checkpoints.

        Args:
            cascade_id: The cascade UUID.

        Returns:
            Dict with conversation metadata and nested rounds, steps, checkpoints.
            None if not found.
        """
        cur = self.conn.execute(
            "SELECT id FROM conversations WHERE cascade_id = ?",
            (cascade_id,),
        )
        row = cur.fetchone()
        if row is None:
            return None
        return self._fetch_conversation(row[0])

    def get_conversation_by_db_id(self, db_id: int) -> dict[str, Any] | None:
        """Get a conversation by its numeric database ID.

        Args:
            db_id: The numeric ID (autoincrement primary key).

        Returns:
            Dict with conversation metadata and nested rounds, steps, checkpoints.
            None if not found.
        """
        cur = self.conn.execute(
            "SELECT id FROM conversations WHERE id = ?",
            (db_id,),
        )
        row = cur.fetchone()
        if row is None:
            return None
        return self._fetch_conversation(row[0])

    def get_conversation_summary(self, db_id: int) -> dict[str, Any] | None:
        """Get a conversation summary (metadata + last checkpoint) by DB ID.

        Read-only primitive shared by ``dcr serve`` (side drawer, phase 2)
        and the future ``dcr export --mode summary`` (ADR-0009 pending —
        not implemented in this chantier). No sync is performed.

        The "last checkpoint" is the one with the highest ``step_index``,
        tie-broken by ``checkpoint_index`` (``ORDER BY step_index DESC,
        checkpoint_index DESC LIMIT 1``). ``edited_files`` is stored in the
        DB as a ``"\\n"``-joined string and is returned as a list (empty
        entries stripped).

        Args:
            db_id: The numeric ID (autoincrement primary key) of the
                conversation.

        Returns:
            ``None`` if the conversation does not exist. Otherwise a dict::

                {
                  "conversation": {<conversation metadata columns>},
                  "last_checkpoint": {
                    "user_intent", "session_summary", "code_change_summary",
                    "memory_summary", "edited_files": list[str],
                    "conversation_title", "step_index", "checkpoint_index"
                  } | None
                }

            ``last_checkpoint`` is ``None`` when the conversation has no
            checkpoint row.
        """
        cur = self.conn.execute(
            """SELECT id, cascade_id, trajectory_id, title,
                      trajectory_type, source, project_path, git_branch, model,
                      created_at, updated_at, step_count, round_count,
                      checkpoint_count, pb_mtime, indexed_at,
                      archived, archived_at,
                      source_type, agent_mode, credit_cost, acu_cost,
                      session_kind, session_origin, workspace_dirs,
                      imported
               FROM conversations WHERE id = ?""",
            (db_id,),
        )
        row = cur.fetchone()
        if row is None:
            return None
        columns = [d[0] for d in cur.description]
        conv = dict(zip(columns, row))
        conv["workspace_dirs"] = _decode_workspace_dirs(conv.get("workspace_dirs"))

        cur = self.conn.execute(
            """SELECT step_index, checkpoint_index,
                      user_intent, session_summary, code_change_summary,
                      memory_summary, conversation_title, edited_files
               FROM checkpoints WHERE conversation_id = ?
               ORDER BY step_index DESC, checkpoint_index DESC
               LIMIT 1""",
            (db_id,),
        )
        cp_row = cur.fetchone()
        last_checkpoint: dict[str, Any] | None = None
        if cp_row is not None:
            cp_columns = [d[0] for d in cur.description]
            cp = dict(zip(cp_columns, cp_row))
            edited = cp.get("edited_files") or ""
            cp["edited_files"] = [f for f in edited.split("\n") if f.strip()]
            last_checkpoint = cp

        return {"conversation": conv, "last_checkpoint": last_checkpoint}

    def _fetch_conversation(self, conv_id: int) -> dict[str, Any] | None:
        """Fetch full conversation data by numeric ID."""
        cur = self.conn.execute(
            "SELECT id FROM conversations WHERE id = ?",
            (conv_id,),
        )
        row = cur.fetchone()
        if row is None:
            return None

        # Conversation metadata
        cur = self.conn.execute(
            """SELECT id, cascade_id, trajectory_id, title,
                      trajectory_type, source, project_path, git_branch, model,
                      created_at, updated_at, step_count, round_count,
                      checkpoint_count, pb_mtime, indexed_at,
                      archived, archived_at,
                      source_type, agent_mode, credit_cost, acu_cost,
                      session_kind, session_origin, workspace_dirs,
                      imported
               FROM conversations WHERE id = ?""",
            (conv_id,),
        )
        columns = [d[0] for d in cur.description]
        conv = dict(zip(columns, cur.fetchone()))
        conv["workspace_dirs"] = _decode_workspace_dirs(conv.get("workspace_dirs"))

        # Rounds
        cur = self.conn.execute(
            """SELECT id, round_number, prompt, start_step, end_step
               FROM rounds WHERE conversation_id = ?
               ORDER BY round_number""",
            (conv_id,),
        )
        columns = [d[0] for d in cur.description]
        conv["rounds"] = [dict(zip(columns, row)) for row in cur.fetchall()]

        # Steps
        cur = self.conn.execute(
            """SELECT id, step_index, type, status, variant_field,
                      content_text, timestamp, model,
                      role, thinking, tool_calls_json, tool_call_id,
                      node_id, parent_node_id, on_main_chain
               FROM steps WHERE conversation_id = ?
               ORDER BY step_index""",
            (conv_id,),
        )
        columns = [d[0] for d in cur.description]
        conv["steps"] = [dict(zip(columns, row)) for row in cur.fetchall()]

        # Checkpoints
        cur = self.conn.execute(
            """SELECT id, step_index, checkpoint_index,
                      user_intent, session_summary, code_change_summary,
                      memory_summary, conversation_title, edited_files
               FROM checkpoints WHERE conversation_id = ?
               ORDER BY step_index""",
            (conv_id,),
        )
        columns = [d[0] for d in cur.description]
        conv["checkpoints"] = [dict(zip(columns, row)) for row in cur.fetchall()]

        # Tool calls
        cur = self.conn.execute(
            """SELECT id, step_id, tool_call_id, tool_name,
                      arguments_json, result_step_id, result_text
               FROM tool_calls WHERE conversation_id = ?
               ORDER BY id""",
            (conv_id,),
        )
        columns = [d[0] for d in cur.description]
        conv["tool_calls"] = [dict(zip(columns, row)) for row in cur.fetchall()]

        return conv
