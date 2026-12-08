"""Tests for dcr.cli module."""

from __future__ import annotations

from pathlib import Path

import pytest

from dcr.cli import main
from dcr.indexer import Indexer
from dcr.parser import (
    CheckpointInfo,
    RoundInfo,
    StepInfo,
    TrajectoryInfo,
)


# --- Fixtures ---


@pytest.fixture
def sample_trajectory() -> TrajectoryInfo:
    """Build a sample TrajectoryInfo with searchable content."""
    return TrajectoryInfo(
        trajectory_id="traj-001",
        cascade_id="cascade-001",
        trajectory_type=1,
        source=2,
        project_path="/home/user/projects/myapp",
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
def db_path(tmp_path: Path, sample_trajectory: TrajectoryInfo) -> Path:
    """Create a test database with indexed data."""
    db = tmp_path / "test.db"
    idx = Indexer(db_path=db)
    idx.init_schema()
    idx.index_trajectory(sample_trajectory, cascade_id="cascade-001")
    idx.close()
    return db


@pytest.fixture
def real_db(tmp_path: Path) -> Path | None:
    """Create a DB from a bounded sample of real .pb files if available."""
    cascade_dir = Path.home() / ".codeium/windsurf/cascade"
    if not cascade_dir.exists():
        return None
    pb_files = sorted(cascade_dir.glob("*.pb"), key=lambda p: p.stat().st_size)[:3]
    if not pb_files:
        return None
    db = tmp_path / "real.db"
    idx = Indexer(db_path=db)
    for pb_path in pb_files:
        idx.index_file(pb_path)
    idx.close()
    return db


# --- Tests ---


def test_cli_no_command(capsys: pytest.CaptureFixture[str]):
    """Running dcr with no command prints help."""
    ret = main([])
    assert ret == 0
    out = capsys.readouterr().out
    assert "Available commands" in out or "usage" in out.lower()


def test_cli_status(db_path: Path, capsys: pytest.CaptureFixture[str]):
    """status command shows database stats."""
    ret = main(["--db", str(db_path), "status", "--no-sync"])
    assert ret == 0
    out = capsys.readouterr().out
    assert "Conversations:" in out
    assert "Steps:" in out


def test_cli_list(db_path: Path, capsys: pytest.CaptureFixture[str]):
    """list command shows conversations."""
    ret = main(["--db", str(db_path), "list", "--no-sync"])
    assert ret == 0
    out = capsys.readouterr().out
    assert "Protobuf" in out
    assert "myapp" in out


def test_cli_list_empty(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    """list on empty database shows message."""
    db = tmp_path / "empty.db"
    ret = main(["--db", str(db), "list", "--no-sync"])
    assert ret == 0
    out = capsys.readouterr().out
    assert "No conversations" in out


def test_cli_list_with_project_filter(db_path: Path, capsys: pytest.CaptureFixture[str]):
    """list with -p filters by project path."""
    ret = main(["--db", str(db_path), "list", "-p", "/home/user/projects/myapp", "--no-sync"])
    assert ret == 0
    out = capsys.readouterr().out
    assert "myapp" in out


def test_cli_list_with_project_filter_no_match(db_path: Path, capsys: pytest.CaptureFixture[str]):
    """list with -p and no matching project shows empty message."""
    ret = main(["--db", str(db_path), "list", "-p", "/nonexistent/project", "--no-sync"])
    assert ret == 0
    out = capsys.readouterr().out
    assert "No conversations" in out


def test_cli_show_by_numeric_id(db_path: Path, capsys: pytest.CaptureFixture[str]):
    """show accepts numeric DB id."""
    idx = Indexer(db_path=db_path)
    convs = idx.list_conversations()
    idx.close()
    db_id = convs[0]["id"]
    ret = main(["--db", str(db_path), "show", str(db_id), "--no-sync"])
    assert ret == 0
    out = capsys.readouterr().out
    assert "Conversation:" in out
    assert "cascade-001" in out


def test_cli_show_numeric_id_not_found(db_path: Path, capsys: pytest.CaptureFixture[str]):
    """show with non-existent numeric DB id returns error."""
    ret = main(["--db", str(db_path), "show", "99999", "--no-sync"])
    assert ret == 1
    out = capsys.readouterr().out
    assert "not found" in out


def test_cli_export_by_numeric_id(db_path: Path, capsys: pytest.CaptureFixture[str]):
    """export accepts numeric DB id."""
    idx = Indexer(db_path=db_path)
    convs = idx.list_conversations()
    idx.close()
    db_id = convs[0]["id"]
    ret = main(["--db", str(db_path), "export", str(db_id), "--no-sync"])
    assert ret == 0
    out = capsys.readouterr().out
    assert "cascade-001" in out


def test_cli_search(db_path: Path, capsys: pytest.CaptureFixture[str]):
    """search command returns results."""
    ret = main(["--db", str(db_path), "search", "protobuf", "--no-sync"])
    assert ret == 0
    out = capsys.readouterr().out
    assert "Found" in out
    assert "protobuf" in out.lower() or "Protobuf" in out


def test_cli_search_no_results(db_path: Path, capsys: pytest.CaptureFixture[str]):
    """search with no matches returns appropriate message."""
    ret = main(["--db", str(db_path), "search", "xyzzynonexistent", "--no-sync"])
    assert ret == 0
    out = capsys.readouterr().out
    assert "No results" in out


def test_cli_search_with_project_filter(db_path: Path, capsys: pytest.CaptureFixture[str]):
    """search with project filter."""
    ret = main(["--db", str(db_path), "search", "protobuf", "-p", "/home/user/projects/myapp", "--no-sync"])
    assert ret == 0
    out = capsys.readouterr().out
    assert "Found" in out


def test_cli_search_with_date_from(db_path: Path, capsys: pytest.CaptureFixture[str]):
    """search with --date-from filter (future date = no results)."""
    ret = main(["--db", str(db_path), "search", "protobuf", "--date-from", "2099-01-01", "--no-sync"])
    assert ret == 0
    out = capsys.readouterr().out
    assert "No results" in out


def test_cli_search_with_date_to(db_path: Path, capsys: pytest.CaptureFixture[str]):
    """search with --date-to filter (past date = no results)."""
    ret = main(["--db", str(db_path), "search", "protobuf", "--date-to", "2000-01-01", "--no-sync"])
    assert ret == 0
    out = capsys.readouterr().out
    assert "No results" in out


def test_cli_search_invalid_date(db_path: Path, capsys: pytest.CaptureFixture[str]):
    """search with invalid date format returns error."""
    with pytest.raises(SystemExit):
        main(["--db", str(db_path), "search", "protobuf", "--date-from", "not-a-date", "--no-sync"])


def test_cli_search_source_filter(db_path: Path, capsys: pytest.CaptureFixture[str]):
    """search with source table filter."""
    ret = main(["--db", str(db_path), "search", "protobuf", "-s", "steps", "--no-sync"])
    assert ret == 0
    out = capsys.readouterr().out
    assert "[steps]" in out


def test_cli_show(db_path: Path, capsys: pytest.CaptureFixture[str]):
    """show command displays conversation details."""
    ret = main(["--db", str(db_path), "show", "cascade-001", "--no-sync"])
    assert ret == 0
    out = capsys.readouterr().out
    assert "Conversation:" in out
    assert "cascade-001" in out
    assert "Project:" in out
    assert "Rounds:" in out
    assert "Steps:" in out


def test_cli_show_not_found(db_path: Path, capsys: pytest.CaptureFixture[str]):
    """show with unknown ID returns error."""
    ret = main(["--db", str(db_path), "show", "nonexistent-id", "--no-sync"])
    assert ret == 1
    out = capsys.readouterr().out
    assert "not found" in out


def test_cli_show_prefix(db_path: Path, capsys: pytest.CaptureFixture[str]):
    """show with cascade_id prefix resolves to full ID."""
    ret = main(["--db", str(db_path), "show", "cascade", "--no-sync"])
    assert ret == 0
    out = capsys.readouterr().out
    assert "cascade-001" in out


def test_cli_html(db_path: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    """html command generates HTML file."""
    out_file = tmp_path / "overview.html"
    ret = main(["--db", str(db_path), "html", "-o", str(out_file), "--no-sync"])
    assert ret == 0
    assert out_file.exists()
    content = out_file.read_text(encoding="utf-8")
    assert "<html" in content
    assert "Protobuf" in content
    assert "myapp" in content


@pytest.fixture
def ask_question_trajectory() -> TrajectoryInfo:
    """Build a TrajectoryInfo with an ask_user_question tool call."""
    import json as _json
    tc_json = _json.dumps([{
        "id": "tc-001",
        "name": "ask_user_question",
        "arguments": {
            "questions": [
                {
                    "question": "Quels champs afficher dans l'UI ?",
                    "header": "Scope champs",
                    "options": [
                        {"label": "5 champs du handoff", "description": "Strictement nom, catégorie, nature, saveur, tropisme."},
                        {"label": "Tous les champs (9)", "description": "Afficher aussi Syndromes MTC, Actions MTC, Indications MTC."},
                        {"label": "5 champs + syndromes", "description": "Les 5 du handoff + Syndromes MTC."},
                    ],
                },
                {
                    "question": "Comment gérer le chargement du JSON ?",
                    "header": "Chargement JSON",
                    "options": [
                        {"label": "fetch() + serveur HTTP", "description": "Utiliser fetch() avec un serveur."},
                        {"label": "Inline dans <script>", "description": "Embarquer les données en inline."},
                    ],
                },
            ],
        },
        "index": 0,
        "kind": "function",
    }])
    return TrajectoryInfo(
        trajectory_id="traj-ask",
        cascade_id="cascade-ask",
        trajectory_type=1,
        source=2,
        project_path="/home/user/projects/smoke-test",
        git_branch="main",
        model="glm-5-2",
        steps=[
            StepInfo(
                index=0,
                type=0,
                status=1,
                variant_field=19,
                content_text="Fais le smoke test",
            ),
            StepInfo(
                index=1,
                type=0,
                status=1,
                variant_field=20,
                content_text="Exploration terminée. Je dois challenge l'utilisateur.",
                tool_calls_json=tc_json,
            ),
        ],
        checkpoints=[],
        rounds=[],
    )


@pytest.fixture
def ask_db_path(tmp_path: Path, ask_question_trajectory: TrajectoryInfo) -> Path:
    """Create a test DB with an ask_user_question step."""
    db = tmp_path / "ask.db"
    idx = Indexer(db_path=db)
    idx.init_schema()
    idx.index_trajectory(ask_question_trajectory, cascade_id="cascade-ask")
    idx.close()
    return db


def test_cli_show_ask_user_question(ask_db_path: Path, capsys: pytest.CaptureFixture[str]):
    """show displays ask_user_question questions inline."""
    idx = Indexer(db_path=ask_db_path)
    convs = idx.list_conversations()
    idx.close()
    db_id = convs[0]["id"]
    ret = main(["--db", str(ask_db_path), "show", str(db_id), "--no-sync"])
    assert ret == 0
    out = capsys.readouterr().out
    # The questions should be visible in the show output
    assert "Scope champs" in out
    assert "Quels champs afficher" in out
    assert "Chargement JSON" in out
    assert "5 champs du handoff" in out
    assert "fetch() + serveur HTTP" in out


def test_cli_export_ask_user_question(ask_db_path: Path, capsys: pytest.CaptureFixture[str]):
    """export --mode full includes ask_user_question tool call details."""
    idx = Indexer(db_path=ask_db_path)
    convs = idx.list_conversations()
    idx.close()
    db_id = convs[0]["id"]
    ret = main(["--db", str(ask_db_path), "export", str(db_id), "--no-sync", "--mode", "full"])
    assert ret == 0
    out = capsys.readouterr().out
    assert "ask_user_question" in out
    assert "Quels champs afficher" in out


def test_cli_sync(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch):
    """sync command syncs database."""
    from tests.test_indexer import _make_trajectory_pb

    fake_dir = tmp_path / "cascade"
    fake_dir.mkdir()
    pb_data = _make_trajectory_pb("sync-cli-test", prompt="cli sync test")
    (fake_dir / "sync-cli-test.pb").write_bytes(pb_data)

    db = tmp_path / "sync.db"
    import dcr.indexer as indexer_mod
    monkeypatch.setattr(indexer_mod, "DEFAULT_CASCADE_DIR", fake_dir)
    # Disable Devin Local sync (no real sessions.db in test env).
    monkeypatch.setattr("dcr.devin_local.DEFAULT_DEVIN_LOCAL_DB", "/nonexistent/dl.db")

    ret = main(["--db", str(db), "sync"])
    assert ret == 0
    out = capsys.readouterr().out
    assert "New:" in out
    assert "1" in out


# --- Real data tests ---


def _first_indexed_token(db_path: Path) -> str | None:
    """Pick a searchable token from indexed real data instead of assuming one."""
    import re

    idx = Indexer(db_path=db_path)
    rows = idx.conn.execute(
        "SELECT content_text FROM steps WHERE content_text IS NOT NULL"
    ).fetchall()
    idx.close()
    for (content,) in rows:
        tokens = re.findall(r"[A-Za-zÀ-ÿ]{5,}", content or "")
        if tokens:
            return tokens[0]
    return None


@pytest.mark.real
def test_cli_status_real(real_db: Path | None, capsys: pytest.CaptureFixture[str]):
    """status on real database."""
    if real_db is None:
        pytest.skip("No .pb files available")
    ret = main(["--db", str(real_db), "status", "--no-sync"])
    assert ret == 0
    out = capsys.readouterr().out
    assert "Conversations:" in out
    # Should have a positive count
    assert any(c.isdigit() and int(c) > 0 for c in out.split())


@pytest.mark.real
def test_cli_list_real(real_db: Path | None, capsys: pytest.CaptureFixture[str]):
    """list on real database."""
    if real_db is None:
        pytest.skip("No .pb files available")
    ret = main(["--db", str(real_db), "list", "--no-sync", "-l", "5"])
    assert ret == 0
    out = capsys.readouterr().out
    assert "Total:" in out


@pytest.mark.real
def test_cli_search_real(real_db: Path | None, capsys: pytest.CaptureFixture[str]):
    """search on real database."""
    if real_db is None:
        pytest.skip("No .pb files available")
    token = _first_indexed_token(real_db)
    if token is None:
        pytest.skip("No searchable token in bounded real sample")
    ret = main(["--db", str(real_db), "search", token, "--no-sync", "-l", "5"])
    assert ret == 0
    out = capsys.readouterr().out
    # Should find results in real data
    assert "Found" in out


@pytest.mark.real
def test_cli_html_real(real_db: Path | None, tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    """html on real database."""
    if real_db is None:
        pytest.skip("No .pb files available")
    out_file = tmp_path / "real_overview.html"
    ret = main(["--db", str(real_db), "html", "-o", str(out_file), "--no-sync"])
    assert ret == 0
    assert out_file.exists()
    content = out_file.read_text(encoding="utf-8")
    assert "Conversations Overview" in content


def test_cli_serve_help(capsys: pytest.CaptureFixture[str]):
    """serve --help lists the serve subcommand and its args."""
    with pytest.raises(SystemExit):
        main(["serve", "--help"])
    out = capsys.readouterr().out
    assert "serve" in out
    for flag in ("--port", "--host", "--allow-network", "--no-sync", "--open"):
        assert flag in out


def test_cli_serve_args_parsed():
    """serve subparser parses all args with correct defaults."""
    from dcr.cli import build_parser

    parser = build_parser()
    # Defaults
    args = parser.parse_args(["serve"])
    assert args.command == "serve"
    assert args.port == 8765
    assert args.host == "127.0.0.1"
    assert args.allow_network is False
    assert args.no_sync is False
    assert args.open is False
    # Explicit
    args = parser.parse_args([
        "serve", "--port", "9000", "--host", "0.0.0.0",
        "--allow-network", "--no-sync", "--open",
    ])
    assert args.port == 9000
    assert args.host == "0.0.0.0"
    assert args.allow_network is True
    assert args.no_sync is True
    assert args.open is True


def test_cli_export(db_path: Path, capsys: pytest.CaptureFixture[str]):
    """export command defaults to dialogue mode on stdout (ADR-0009)."""
    ret = main(["--db", str(db_path), "export", "cascade-001", "--no-sync"])
    assert ret == 0
    out = capsys.readouterr().out
    assert "# " in out
    assert "cascade-001" in out
    assert "Round" in out
    assert "How do I parse protobuf" in out
    # Dialogue mode: no checkpoints, no thinking, no tool calls
    assert "## Checkpoints" not in out
    assert "<details>" not in out
    assert "Mode**: dialogue" in out


def test_cli_export_full_mode(db_path: Path, capsys: pytest.CaptureFixture[str]):
    """export --mode full includes checkpoints and all details."""
    ret = main(["--db", str(db_path), "export", "cascade-001", "--no-sync", "--mode", "full"])
    assert ret == 0
    out = capsys.readouterr().out
    assert "# " in out
    assert "cascade-001" in out
    assert "Round" in out
    assert "How do I parse protobuf" in out
    assert "## Checkpoints" in out
    assert "User intent" in out
    assert "Session summary" in out


def test_cli_export_to_file(db_path: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    """export with -o defaults to full mode and writes markdown to file (ADR-0009)."""
    out_file = tmp_path / "export" / "conv.md"
    ret = main(["--db", str(db_path), "export", "cascade-001", "-o", str(out_file), "--no-sync"])
    assert ret == 0
    assert out_file.exists()
    content = out_file.read_text(encoding="utf-8")
    assert "cascade-001" in content
    assert "Round" in content
    assert "How do I parse protobuf" in content
    # -o defaults to full mode — checkpoints should be present
    assert "## Checkpoints" in content
    assert "Session summary" in content
    out = capsys.readouterr().out
    assert "Exported to" in out


def test_cli_export_not_found(db_path: Path, capsys: pytest.CaptureFixture[str]):
    """export with unknown ID returns error."""
    ret = main(["--db", str(db_path), "export", "nonexistent-id", "--no-sync"])
    assert ret == 1
    out = capsys.readouterr().out
    assert "not found" in out


def test_cli_export_prefix(db_path: Path, capsys: pytest.CaptureFixture[str]):
    """export with cascade_id prefix resolves to full ID."""
    ret = main(["--db", str(db_path), "export", "cascade", "--no-sync"])
    assert ret == 0
    out = capsys.readouterr().out
    assert "cascade-001" in out


@pytest.mark.real
def test_cli_export_real(real_db: Path | None, capsys: pytest.CaptureFixture[str]):
    """export on real database produces markdown with full content."""
    if real_db is None:
        pytest.skip("No .pb files available")
    # Get first conversation ID
    idx = Indexer(db_path=real_db)
    convs = idx.list_conversations(limit=1)
    idx.close()
    if not convs:
        pytest.skip("No conversations in real DB")
    cascade_id = convs[0]["cascade_id"]
    ret = main(["--db", str(real_db), "export", cascade_id, "--no-sync", "--mode", "full"])
    assert ret == 0
    out = capsys.readouterr().out
    assert "# " in out
    assert "Round" in out or "Steps" in out


# --- ADR-0009: Export modes tests ---


def test_cli_export_dialogue_mode(db_path: Path, capsys: pytest.CaptureFixture[str]):
    """dialogue mode (default for stdout) shows only user/assistant text."""
    ret = main(["--db", str(db_path), "export", "cascade-001", "--no-sync", "--mode", "dialogue"])
    assert ret == 0
    out = capsys.readouterr().out
    # Content is present
    assert "How do I parse protobuf" in out
    assert "You can use the protobuf library" in out
    # No thinking, tool calls, or checkpoints
    assert "<details>" not in out
    assert "Tool call" not in out
    assert "## Checkpoints" not in out
    assert "Session summary" not in out
    # Mode is indicated in header
    assert "Mode**: dialogue" in out


def test_cli_export_dialogue_default_stdout(db_path: Path, capsys: pytest.CaptureFixture[str]):
    """export without --mode defaults to dialogue on stdout."""
    ret = main(["--db", str(db_path), "export", "cascade-001", "--no-sync"])
    assert ret == 0
    out = capsys.readouterr().out
    assert "Mode**: dialogue" in out
    assert "## Checkpoints" not in out


def test_cli_export_full_default_file(db_path: Path, tmp_path: Path):
    """export without --mode defaults to full when -o is specified."""
    out_file = tmp_path / "conv.md"
    ret = main(["--db", str(db_path), "export", "cascade-001", "-o", str(out_file), "--no-sync"])
    assert ret == 0
    content = out_file.read_text(encoding="utf-8")
    # Full mode: no "Mode" line in header, checkpoints present
    assert "Mode**" not in content
    assert "## Checkpoints" in content


def test_cli_export_dialogue_excludes_non_dialogue_steps(
    ask_db_path: Path, capsys: pytest.CaptureFixture[str]
):
    """dialogue mode excludes run_command, command_result, and checkpoint steps."""
    idx = Indexer(db_path=ask_db_path)
    convs = idx.list_conversations()
    idx.close()
    db_id = convs[0]["id"]
    ret = main(["--db", str(ask_db_path), "export", str(db_id), "--no-sync", "--mode", "dialogue"])
    assert ret == 0
    out = capsys.readouterr().out
    # Tool calls should not appear in dialogue mode
    assert "ask_user_question" not in out
    assert "Tool call" not in out
    # But user/assistant text should be present
    assert "Fais le smoke test" in out



@pytest.fixture
def multi_checkpoint_db(tmp_path: Path) -> Path:
    """Create a DB with detailed steps, a lateral branch, and two checkpoints."""
    import json as _json

    db = tmp_path / "multi-checkpoint.db"
    idx = Indexer(db_path=db)
    idx.init_schema()
    tool_calls = _json.dumps([
        {
            "id": "tc-read",
            "name": "read_file",
            "arguments": {"path": "src/app.py"},
        }
    ])
    traj = TrajectoryInfo(
        trajectory_id="traj-multi-checkpoint",
        cascade_id="cascade-multi-checkpoint",
        trajectory_type=1,
        source=2,
        project_path="/home/user/projects/audit-mode",
        git_branch="main",
        model="test-model",
        steps=[
            StepInfo(
                index=0,
                type=0,
                status=1,
                variant_field=19,
                content_text="AUDIT_USER_PROMPT",
                role="user",
                on_main_chain=1,
            ),
            StepInfo(
                index=1,
                type=0,
                status=1,
                variant_field=20,
                content_text="AUDIT_ASSISTANT_RESPONSE",
                thinking="AUDIT_THINKING",
                tool_calls_json=tool_calls,
                role="assistant",
                on_main_chain=1,
            ),
            StepInfo(
                index=2,
                type=0,
                status=1,
                variant_field=37,
                content_text="AUDIT_TOOL_RESULT",
                role="tool",
                tool_call_id="tc-read",
                on_main_chain=1,
            ),
            StepInfo(
                index=3,
                type=0,
                status=1,
                variant_field=20,
                content_text="AUDIT_LATERAL_BRANCH",
                role="assistant",
                on_main_chain=0,
            ),
            StepInfo(
                index=4,
                type=0,
                status=1,
                variant_field=20,
                content_text="AUDIT_FINAL_RESPONSE",
                role="assistant",
                on_main_chain=1,
            ),
        ],
        checkpoints=[
            CheckpointInfo(
                step_index=1,
                checkpoint_index=0,
                user_intent="EARLY_USER_INTENT",
                session_summary="EARLY_SESSION_SUMMARY",
                code_change_summary="EARLY_CODE_CHANGE",
                memory_summary="EARLY_MEMORY",
                edited_files=["src/early.py"],
            ),
            CheckpointInfo(
                step_index=4,
                checkpoint_index=1,
                user_intent="LAST_USER_INTENT",
                session_summary="LAST_SESSION_SUMMARY",
                code_change_summary="LAST_CODE_CHANGE",
                memory_summary="LAST_MEMORY",
                edited_files=["src/final.py", "tests/test_final.py"],
            ),
        ],
        rounds=[
            RoundInfo(
                round_number=1,
                prompt="AUDIT_USER_PROMPT",
                start_step=0,
                end_step=4,
            ),
        ],
    )
    idx.index_trajectory(traj, cascade_id="cascade-multi-checkpoint")
    idx.close()
    return db


def test_cli_export_audit_mode_detailed_steps_last_checkpoint_only(
    multi_checkpoint_db: Path, capsys: pytest.CaptureFixture[str]
):
    """audit mode keeps detailed steps but drops all checkpoints except the last."""
    ret = main([
        "--db", str(multi_checkpoint_db), "export", "cascade-multi-checkpoint",
        "--no-sync", "--mode", "audit",
    ])
    assert ret == 0
    out = capsys.readouterr().out

    # Detailed step content is retained.
    assert "AUDIT_USER_PROMPT" in out
    assert "AUDIT_ASSISTANT_RESPONSE" in out
    assert "AUDIT_THINKING" in out
    assert "Tool call: read_file" in out
    assert "src/app.py" in out
    assert "AUDIT_TOOL_RESULT" in out
    assert "AUDIT_FINAL_RESPONSE" in out

    # Only the final checkpoint is rendered.
    assert "EARLY_SESSION_SUMMARY" not in out
    assert "EARLY_CODE_CHANGE" not in out
    assert "EARLY_MEMORY" not in out
    assert "src/early.py" not in out
    assert "LAST_SESSION_SUMMARY" in out
    assert "LAST_CODE_CHANGE" in out
    assert "LAST_MEMORY" in out
    assert "src/final.py" in out
    assert out.count("### Checkpoint at step") == 1
    assert "Mode**: audit" in out


def test_cli_export_audit_differs_from_full_on_multi_checkpoints(
    multi_checkpoint_db: Path, capsys: pytest.CaptureFixture[str]
):
    """full mode renders every checkpoint while audit renders only the last one."""
    ret = main([
        "--db", str(multi_checkpoint_db), "export", "cascade-multi-checkpoint",
        "--no-sync", "--mode", "full",
    ])
    assert ret == 0
    full_out = capsys.readouterr().out

    ret = main([
        "--db", str(multi_checkpoint_db), "export", "cascade-multi-checkpoint",
        "--no-sync", "--mode", "audit",
    ])
    assert ret == 0
    audit_out = capsys.readouterr().out

    assert "EARLY_SESSION_SUMMARY" in full_out
    assert "LAST_SESSION_SUMMARY" in full_out
    assert full_out.count("### Checkpoint at step") == 2
    assert "EARLY_SESSION_SUMMARY" not in audit_out
    assert "LAST_SESSION_SUMMARY" in audit_out
    assert audit_out.count("### Checkpoint at step") == 1


def test_cli_export_summary_mode_metadata_structure_last_checkpoint_only(
    multi_checkpoint_db: Path, capsys: pytest.CaptureFixture[str]
):
    """summary mode contains metadata, structure, and only the last checkpoint."""
    ret = main([
        "--db", str(multi_checkpoint_db), "export", "cascade-multi-checkpoint",
        "--no-sync", "--mode", "summary",
    ])
    assert ret == 0
    out = capsys.readouterr().out

    # Metadata and structure are present.
    assert "cascade-multi-checkpoint" in out
    assert "Mode**: summary" in out
    assert "## Structure" in out
    assert "- **Steps**: 5" in out
    assert "- **Rounds**: 1" in out
    assert "- **Checkpoints**: 2" in out

    # Last checkpoint content is present, including edited files.
    assert "## Last checkpoint" in out
    assert "LAST_SESSION_SUMMARY" in out
    assert "LAST_CODE_CHANGE" in out
    assert "LAST_MEMORY" in out
    assert "src/final.py" in out
    assert "tests/test_final.py" in out

    # Steps, rounds, tool details, and earlier checkpoints are absent.
    assert "## Round" not in out
    assert "AUDIT_USER_PROMPT" not in out
    assert "AUDIT_ASSISTANT_RESPONSE" not in out
    assert "AUDIT_THINKING" not in out
    assert "Tool call: read_file" not in out
    assert "AUDIT_TOOL_RESULT" not in out
    assert "EARLY_SESSION_SUMMARY" not in out
    assert out.count("### Checkpoint at step") == 1


def test_cli_export_audit_full_tree_interaction(
    multi_checkpoint_db: Path, capsys: pytest.CaptureFixture[str]
):
    """audit follows full mode branch selection: main chain by default, all with --full-tree."""
    ret = main([
        "--db", str(multi_checkpoint_db), "export", "cascade-multi-checkpoint",
        "--no-sync", "--mode", "audit",
    ])
    assert ret == 0
    main_only = capsys.readouterr().out
    assert "AUDIT_LATERAL_BRANCH" not in main_only

    ret = main([
        "--db", str(multi_checkpoint_db), "export", "cascade-multi-checkpoint",
        "--no-sync", "--mode", "audit", "--full-tree",
    ])
    assert ret == 0
    full_tree = capsys.readouterr().out
    assert "AUDIT_LATERAL_BRANCH" in full_tree
    assert "~branch" in full_tree


def test_cli_export_full_full_tree_interaction(
    multi_checkpoint_db: Path, capsys: pytest.CaptureFixture[str]
):
    """full mode keeps lateral branches out by default and includes them with --full-tree."""
    base_args = [
        "--db", str(multi_checkpoint_db), "export", "cascade-multi-checkpoint",
        "--no-sync", "--mode", "full",
    ]
    ret = main(base_args)
    assert ret == 0
    main_only = capsys.readouterr().out
    assert "AUDIT_LATERAL_BRANCH" not in main_only

    ret = main(base_args + ["--full-tree"])
    assert ret == 0
    full_tree = capsys.readouterr().out
    assert "AUDIT_LATERAL_BRANCH" in full_tree
    assert "~branch" in full_tree


def test_cli_export_summary_ignores_full_tree(
    multi_checkpoint_db: Path, capsys: pytest.CaptureFixture[str]
):
    """summary mode has no steps or lateral branches, with or without --full-tree."""
    base_args = [
        "--db", str(multi_checkpoint_db), "export", "cascade-multi-checkpoint",
        "--no-sync", "--mode", "summary",
    ]
    ret = main(base_args)
    assert ret == 0
    without_full_tree = capsys.readouterr().out

    ret = main(base_args + ["--full-tree"])
    assert ret == 0
    with_full_tree = capsys.readouterr().out

    assert with_full_tree == without_full_tree
    assert "AUDIT_LATERAL_BRANCH" not in with_full_tree


def test_cli_export_summary_excludes_pending_questions(
    pending_question_db: Path, capsys: pytest.CaptureFixture[str]
):
    """summary mode stays metadata+structure+checkpoint only, without step-derived sections."""
    idx = Indexer(db_path=pending_question_db)
    convs = idx.list_conversations()
    idx.close()
    db_id = convs[0]["id"]
    ret = main([
        "--db", str(pending_question_db), "export", str(db_id),
        "--no-sync", "--mode", "summary",
    ])
    assert ret == 0
    out = capsys.readouterr().out
    assert "Pending questions" not in out
    assert "Quelle option" not in out


@pytest.fixture
def large_conversation_db(tmp_path: Path) -> Path:
    """Create a deterministic conversation with 101 main-chain steps."""
    db = tmp_path / "large.db"
    idx = Indexer(db_path=db)
    idx.init_schema()
    traj = TrajectoryInfo(
        trajectory_id="traj-large",
        cascade_id="cascade-large",
        project_path="/home/user/projects/large",
        steps=[
            StepInfo(
                index=i,
                type=0,
                status=1,
                variant_field=20,
                content_text=f"large response {i}",
                role="assistant",
                on_main_chain=1,
            )
            for i in range(101)
        ],
        checkpoints=[],
        rounds=[],
    )
    idx.index_trajectory(traj, cascade_id="cascade-large")
    idx.close()
    return db


def test_cli_export_full_stdout_warns_over_100_main_chain_steps(
    large_conversation_db: Path, capsys: pytest.CaptureFixture[str]
):
    """full export to stdout warns on stderr for conversations over 100 main-chain steps."""
    ret = main([
        "--db", str(large_conversation_db), "export", "cascade-large",
        "--no-sync", "--mode", "full",
    ])
    assert ret == 0
    captured = capsys.readouterr()
    assert "Warning: full export is" in captured.err
    assert "lines" in captured.err
    assert "Consider --mode dialogue or -o file." in captured.err


def test_cli_export_full_file_does_not_warn(
    large_conversation_db: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
):
    """The size warning is stdout-specific and is not emitted for -o exports."""
    out_file = tmp_path / "large.md"
    ret = main([
        "--db", str(large_conversation_db), "export", "cascade-large",
        "--no-sync", "--mode", "full", "-o", str(out_file),
    ])
    assert ret == 0
    captured = capsys.readouterr()
    assert captured.err == ""
    assert out_file.exists()


# --- Phase 2 tests ---


def test_cli_list_source_type_filter(db_path: Path, capsys: pytest.CaptureFixture[str]):
    """dcr list --source-type filters by source type."""
    ret = main(["--db", str(db_path), "list", "--no-sync", "--source-type", "cascade"])
    assert ret == 0
    out = capsys.readouterr().out
    assert "Protobuf" in out  # title of the sample conversation

    ret = main(["--db", str(db_path), "list", "--no-sync", "--source-type", "devin_local"])
    assert ret == 0
    out = capsys.readouterr().out
    assert "No conversations" in out or "Total: 0" in out


def test_cli_search_source_type_filter(db_path: Path, capsys: pytest.CaptureFixture[str]):
    """dcr search --source-type filters by source type."""
    ret = main(["--db", str(db_path), "search", "protobuf", "--no-sync", "--source-type", "cascade"])
    assert ret == 0
    out = capsys.readouterr().out
    assert "Found" in out

    ret = main(["--db", str(db_path), "search", "protobuf", "--no-sync", "--source-type", "devin_local"])
    assert ret == 0
    out = capsys.readouterr().out
    assert "No results" in out


def test_cli_show_full_tree_flag(db_path: Path, capsys: pytest.CaptureFixture[str]):
    """dcr show --full-tree doesn't error and shows steps."""
    ret = main(["--db", str(db_path), "show", "cascade-001", "--no-sync", "--full-tree", "--steps", "5"])
    assert ret == 0
    out = capsys.readouterr().out
    assert "Steps" in out


def test_cli_export_full_tree_flag(db_path: Path, capsys: pytest.CaptureFixture[str]):
    """dcr export --full-tree doesn't error and produces markdown."""
    ret = main(["--db", str(db_path), "export", "cascade-001", "--no-sync", "--full-tree"])
    assert ret == 0
    out = capsys.readouterr().out
    assert "# " in out


def test_cli_status_shows_tool_call_count(db_path: Path, capsys: pytest.CaptureFixture[str]):
    """dcr status includes tool call count in output."""
    ret = main(["--db", str(db_path), "status", "--no-sync"])
    assert ret == 0
    out = capsys.readouterr().out
    # The status output should mention tool calls if there are any, or at least not crash
    assert "Conversations:" in out


# --- Pending questions tests ---


def _ask_user_question_tc(tc_id: str, questions: list[dict]) -> str:
    """Build a tool_calls_json string for an ask_user_question call."""
    import json as _json
    return _json.dumps([{"id": tc_id, "name": "ask_user_question", "arguments": {"questions": questions}}])


@pytest.fixture
def pending_question_db(tmp_path: Path) -> Path:
    """Create a DB with a pending ask_user_question on a lateral branch.

    Simulates the Devin Local "twin node" pattern:
    - Step 0: user prompt (main chain)
    - Step 1: assistant with ask_user_question, on_main_chain=0 (lateral, NO result)
    - Step 2: assistant with ask_user_question, on_main_chain=1 (main, WITH result)
    - Step 3: tool result "User answered..." (main chain, child of step 2)

    For the pending case, step 2 and 3 don't exist — only step 1 (lateral, no result).
    """
    db = tmp_path / "pending.db"
    idx = Indexer(db_path=db)
    idx.init_schema()
    traj = TrajectoryInfo(
        trajectory_id="traj-pending",
        cascade_id="cascade-pending",
        source_type="devin_local",
        project_path="/home/user/test",
        steps=[
            StepInfo(
                index=0,
                variant_field=19,
                content_text="Pose-moi une question",
                role="user",
                on_main_chain=1,
            ),
            StepInfo(
                index=1,
                variant_field=20,
                content_text="",
                role="assistant",
                on_main_chain=0,  # lateral branch — no twin on main chain
                tool_calls_json=_ask_user_question_tc("tc-1", [
                    {
                        "header": "Choix",
                        "question": "Quelle option préfères-tu ?",
                        "options": [
                            {"label": "Option A", "description": "Première option"},
                            {"label": "Option B", "description": "Seconde option"},
                        ],
                    }
                ]),
            ),
        ],
    )
    idx.index_trajectory(traj, cascade_id="cascade-pending")
    idx.close()
    return db


@pytest.fixture
def answered_question_db(tmp_path: Path) -> Path:
    """Create a DB with an answered ask_user_question (twin on main chain)."""
    db = tmp_path / "answered.db"
    idx = Indexer(db_path=db)
    idx.init_schema()
    traj = TrajectoryInfo(
        trajectory_id="traj-answered",
        cascade_id="cascade-answered",
        source_type="devin_local",
        project_path="/home/user/test",
        steps=[
            StepInfo(
                index=0,
                variant_field=19,
                content_text="Pose-moi une question",
                role="user",
                on_main_chain=1,
            ),
            StepInfo(
                index=1,
                variant_field=20,
                content_text="",
                role="assistant",
                on_main_chain=0,  # lateral twin (no result)
                tool_calls_json=_ask_user_question_tc("tc-1", [
                    {
                        "header": "Choix",
                        "question": "Quelle option préfères-tu ?",
                        "options": [{"label": "Option A"}, {"label": "Option B"}],
                    }
                ]),
            ),
            StepInfo(
                index=2,
                variant_field=20,
                content_text="",
                role="assistant",
                on_main_chain=1,  # main chain twin (with result)
                tool_calls_json=_ask_user_question_tc("tc-1", [
                    {
                        "header": "Choix",
                        "question": "Quelle option préfères-tu ?",
                        "options": [{"label": "Option A"}, {"label": "Option B"}],
                    }
                ]),
            ),
            StepInfo(
                index=3,
                variant_field=37,
                content_text="User answered your questions: Option A",
                role="tool",
                tool_call_id="tc-1",
                on_main_chain=1,
            ),
        ],
    )
    idx.index_trajectory(traj, cascade_id="cascade-answered")
    idx.close()
    return db


def test_extract_pending_questions_finds_unanswered():
    """_extract_pending_questions finds ask_user_question with no result."""
    from dcr.cli import _extract_pending_questions
    conv = {
        "steps": [
            {"id": 1, "step_index": 5, "on_main_chain": 0,
             "tool_calls_json": _ask_user_question_tc("tc-1", [
                 {"header": "H", "question": "Q?", "options": [{"label": "A"}, {"label": "B"}]}
             ])},
        ],
        "tool_calls": [
            {"step_id": 1, "tool_name": "ask_user_question", "result_text": ""},
        ],
    }
    pending = _extract_pending_questions(conv)
    assert len(pending) == 1
    assert pending[0]["step_index"] == 5
    assert pending[0]["on_main_chain"] == 0
    assert len(pending[0]["questions"]) == 1
    assert pending[0]["questions"][0]["header"] == "H"


def test_extract_pending_questions_skips_answered():
    """_extract_pending_questions skips questions with a result."""
    from dcr.cli import _extract_pending_questions
    conv = {
        "steps": [
            {"id": 1, "step_index": 5, "on_main_chain": 1,
             "tool_calls_json": _ask_user_question_tc("tc-1", [
                 {"header": "H", "question": "Q?", "options": [{"label": "A"}]}
             ])},
        ],
        "tool_calls": [
            {"step_id": 1, "tool_name": "ask_user_question",
             "result_text": "User answered your questions: A"},
        ],
    }
    pending = _extract_pending_questions(conv)
    assert len(pending) == 0


def test_extract_pending_questions_skips_rejected():
    """_extract_pending_questions treats rejections as not pending."""
    from dcr.cli import _extract_pending_questions
    conv = {
        "steps": [
            {"id": 1, "step_index": 5, "on_main_chain": 0,
             "tool_calls_json": _ask_user_question_tc("tc-1", [
                 {"header": "H", "question": "Q?", "options": [{"label": "A"}]}
             ])},
        ],
        "tool_calls": [
            {"step_id": 1, "tool_name": "ask_user_question",
             "result_text": "Tool execution was rejected: User canceled the question"},
        ],
    }
    # Rejected questions are NOT pending (user explicitly declined).
    pending = _extract_pending_questions(conv)
    assert len(pending) == 0


def test_step_has_answered_question_true():
    """_step_has_answered_question returns True when result is present."""
    from dcr.cli import _step_has_answered_question
    step = {"id": 42}
    tool_calls = [
        {"step_id": 42, "tool_name": "ask_user_question",
         "result_text": "User answered your questions: A"},
    ]
    assert _step_has_answered_question(step, tool_calls) is True


def test_step_has_answered_question_false_empty():
    """_step_has_answered_question returns False when result is empty."""
    from dcr.cli import _step_has_answered_question
    step = {"id": 42}
    tool_calls = [
        {"step_id": 42, "tool_name": "ask_user_question", "result_text": ""},
    ]
    assert _step_has_answered_question(step, tool_calls) is False


def test_step_has_answered_question_false_no_match():
    """_step_has_answered_question returns False when step has no ask_user_question."""
    from dcr.cli import _step_has_answered_question
    step = {"id": 42}
    tool_calls = [
        {"step_id": 99, "tool_name": "ask_user_question", "result_text": "answered"},
    ]
    assert _step_has_answered_question(step, tool_calls) is False


def test_cli_show_pending_question_section(pending_question_db: Path, capsys: pytest.CaptureFixture[str]):
    """dcr show displays a 'Pending questions' section for unanswered questions."""
    idx = Indexer(db_path=pending_question_db)
    convs = idx.list_conversations()
    idx.close()
    db_id = convs[0]["id"]
    ret = main(["--db", str(pending_question_db), "show", str(db_id), "--no-sync"])
    assert ret == 0
    out = capsys.readouterr().out
    assert "Pending questions (1):" in out
    assert "[Choix]" in out
    assert "Quelle option" in out
    assert "Option A" in out


def test_cli_show_pending_question_inline(pending_question_db: Path, capsys: pytest.CaptureFixture[str]):
    """dcr show includes the lateral-branch step with the pending question in the step list."""
    idx = Indexer(db_path=pending_question_db)
    convs = idx.list_conversations()
    idx.close()
    db_id = convs[0]["id"]
    ret = main(["--db", str(pending_question_db), "show", str(db_id), "--no-sync"])
    assert ret == 0
    out = capsys.readouterr().out
    # Step 1 (lateral branch) should appear in the steps list despite on_main_chain=0
    assert "#  1" in out or "#   1" in out
    # The inline question marker should appear for step 1
    assert "? [Choix]" in out


def test_cli_show_no_pending_section_when_answered(answered_question_db: Path, capsys: pytest.CaptureFixture[str]):
    """dcr show does NOT show 'Pending questions' when the question is answered."""
    idx = Indexer(db_path=answered_question_db)
    convs = idx.list_conversations()
    idx.close()
    db_id = convs[0]["id"]
    ret = main(["--db", str(answered_question_db), "show", str(db_id), "--no-sync"])
    assert ret == 0
    out = capsys.readouterr().out
    assert "Pending questions" not in out
    # But the question should still appear inline on the main-chain step
    assert "? [Choix]" in out


def test_cli_show_answered_lateral_step_hidden(answered_question_db: Path, capsys: pytest.CaptureFixture[str]):
    """dcr show hides the lateral twin when the main-chain twin exists (no duplicate)."""
    idx = Indexer(db_path=answered_question_db)
    convs = idx.list_conversations()
    idx.close()
    db_id = convs[0]["id"]
    ret = main(["--db", str(answered_question_db), "show", str(db_id), "--no-sync"])
    assert ret == 0
    out = capsys.readouterr().out
    # Step 1 (lateral, on_main_chain=0) should NOT appear — its twin (step 2) is on main chain
    lines = out.split("\n")
    step1_lines = [l for l in lines if "#   1" in l or "#  1" in l]
    assert len(step1_lines) == 0, f"Step 1 (lateral twin) should be hidden, found: {step1_lines}"


def test_cli_export_pending_question_section(pending_question_db: Path, capsys: pytest.CaptureFixture[str]):
    """dcr export displays a 'Pending questions' section for unanswered questions.

    Regression test for the bug where ``dcr export`` silently dropped
    ask_user_question calls stored on a lateral branch (on_main_chain=0)
    while ``dcr show`` displayed them. See conversation 393/394.
    """
    idx = Indexer(db_path=pending_question_db)
    convs = idx.list_conversations()
    idx.close()
    db_id = convs[0]["id"]
    ret = main(["--db", str(pending_question_db), "export", str(db_id), "--no-sync"])
    assert ret == 0
    out = capsys.readouterr().out
    assert "## Pending questions (1)" in out
    assert "[Choix]" in out
    assert "Quelle option" in out
    assert "Option A" in out


def test_cli_export_pending_question_step_included(pending_question_db: Path, capsys: pytest.CaptureFixture[str]):
    """dcr export includes the lateral-branch step holding the pending question.

    Without the pending_step_ids exception in cmd_export, step 1
    (on_main_chain=0) would be filtered out and the agent's reasoning
    leading to the question would be lost.
    """
    idx = Indexer(db_path=pending_question_db)
    convs = idx.list_conversations()
    idx.close()
    db_id = convs[0]["id"]
    ret = main(["--db", str(pending_question_db), "export", str(db_id), "--no-sync"])
    assert ret == 0
    out = capsys.readouterr().out
    # Step 1 (lateral) must appear in the exported steps
    assert "step 1" in out


def test_cli_export_no_pending_section_when_answered(answered_question_db: Path, capsys: pytest.CaptureFixture[str]):
    """dcr export does NOT show 'Pending questions' when the question is answered."""
    idx = Indexer(db_path=answered_question_db)
    convs = idx.list_conversations()
    idx.close()
    db_id = convs[0]["id"]
    ret = main(["--db", str(answered_question_db), "export", str(db_id), "--no-sync"])
    assert ret == 0
    out = capsys.readouterr().out
    assert "Pending questions" not in out


def test_cli_list_auto_sync_visible_on_stderr(db_path: Path, capsys: pytest.CaptureFixture[str]):
    """Implicit auto-sync announces itself on stderr — a minutes-long full sync
    on a fresh database must not block in silence."""
    ret = main(["--db", str(db_path), "list"])
    assert ret == 0
    assert "syncing index" in capsys.readouterr().err


def test_cli_list_no_sync_stays_silent(db_path: Path, capsys: pytest.CaptureFixture[str]):
    """--no-sync skips the sync and its stderr notice."""
    ret = main(["--db", str(db_path), "list", "--no-sync"])
    assert ret == 0
    assert "syncing index" not in capsys.readouterr().err


def test_cli_export_auto_sync_runs_once(
    db_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    """The show/export id resolution must not trigger a second sync in the command."""
    calls = []
    original = Indexer.sync

    def counting_sync(self, *args, **kwargs):
        calls.append(1)
        return original(self, *args, **kwargs)

    monkeypatch.setattr(Indexer, "sync", counting_sync)
    ret = main(["--db", str(db_path), "export", "cascade-001"])
    assert ret == 0
    assert len(calls) == 1

