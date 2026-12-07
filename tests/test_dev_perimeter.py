"""Tests for the dev/prod separation (ADR-0015).

Covers the database path precedence (``--db`` > ``DCR_DB_PATH`` > default), the
development launcher, and the absence of system-install logic in the repository.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

import dcr.indexer as indexer_mod
from dcr.cli import main
from dcr.indexer import DEFAULT_DB_PATH, Indexer, resolve_db_path
from dcr.search import SearchEngine

REPO_ROOT = Path(__file__).resolve().parent.parent


# --- Database path precedence ---


def test_resolve_db_path_explicit_wins_over_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """An explicit path takes precedence over DCR_DB_PATH."""
    monkeypatch.setenv("DCR_DB_PATH", str(tmp_path / "env.db"))
    explicit = tmp_path / "explicit.db"
    assert resolve_db_path(explicit) == explicit


def test_resolve_db_path_env_wins_over_default(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """DCR_DB_PATH is used when no explicit path is given."""
    env_db = tmp_path / "env.db"
    monkeypatch.setenv("DCR_DB_PATH", str(env_db))
    assert resolve_db_path(None) == env_db


def test_resolve_db_path_falls_back_to_default(monkeypatch: pytest.MonkeyPatch) -> None:
    """Without explicit path or env var, the stable default is used."""
    monkeypatch.delenv("DCR_DB_PATH", raising=False)
    monkeypatch.setattr(indexer_mod, "_running_from_checkout", lambda: False)
    assert resolve_db_path(None) == DEFAULT_DB_PATH


def test_indexer_uses_dcr_db_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Indexer resolves DCR_DB_PATH when no explicit path is given."""
    env_db = tmp_path / "env.db"
    monkeypatch.setenv("DCR_DB_PATH", str(env_db))
    idx = Indexer()
    idx.close()
    assert idx.db_path == env_db


def test_search_engine_uses_dcr_db_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """SearchEngine inherits the DCR_DB_PATH resolution through Indexer."""
    env_db = tmp_path / "env.db"
    monkeypatch.setenv("DCR_DB_PATH", str(env_db))
    engine = SearchEngine(auto_sync=False)
    engine.indexer.close()
    assert engine.indexer.db_path == env_db


def test_cli_db_flag_wins_over_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    """`dcr --db` overrides DCR_DB_PATH in the CLI."""
    monkeypatch.setenv("DCR_DB_PATH", str(tmp_path / "env.db"))
    explicit = tmp_path / "explicit.db"
    rc = main(["--db", str(explicit), "status", "--no-sync"])
    assert rc == 0
    out = capsys.readouterr().out
    assert f"Database:     {explicit}" in out


def test_cli_uses_env_without_db_flag(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    """Without --db, the CLI uses DCR_DB_PATH."""
    env_db = tmp_path / "env.db"
    monkeypatch.setenv("DCR_DB_PATH", str(env_db))
    rc = main(["status", "--no-sync"])
    assert rc == 0
    out = capsys.readouterr().out
    assert f"Database:     {env_db}" in out


# --- Checkout guard ---


def test_running_from_checkout_detected() -> None:
    """The test environment runs from the source checkout, not site-packages."""
    assert indexer_mod._running_from_checkout() is True


def test_checkout_warning_emitted_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    """Running from a checkout without an explicit path warns on stderr once."""
    monkeypatch.delenv("DCR_DB_PATH", raising=False)
    monkeypatch.setattr(indexer_mod, "_running_from_checkout", lambda: True)
    monkeypatch.setattr(indexer_mod, "_checkout_warning_emitted", False)

    resolve_db_path(None)
    resolve_db_path(None)
    err = capsys.readouterr().err
    assert err.count("WARNING") == 1
    assert "scripts/dcr-dev" in err


def test_checkout_warning_silent_when_env_set(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    """No warning when DCR_DB_PATH is set."""
    monkeypatch.setenv("DCR_DB_PATH", str(tmp_path / "env.db"))
    monkeypatch.setattr(indexer_mod, "_running_from_checkout", lambda: True)
    monkeypatch.setattr(indexer_mod, "_checkout_warning_emitted", False)

    resolve_db_path(None)
    assert capsys.readouterr().err == ""


# --- Development launcher ---


def _launcher_copy(tmp_path: Path) -> Path:
    """Copy scripts/dcr-dev into a fake repo with a stub .venv/bin/dcr.

    The real launcher is exercised without touching the repository's own
    ``.dcr-dev/`` directory (which may hold a developer's database).
    """
    repo = tmp_path / "repo"
    (repo / "scripts").mkdir(parents=True)
    (repo / ".venv" / "bin").mkdir(parents=True)
    shutil.copy2(REPO_ROOT / "scripts" / "dcr-dev", repo / "scripts" / "dcr-dev")
    stub = repo / ".venv" / "bin" / "dcr"
    stub.write_text('#!/usr/bin/env bash\necho "Database:     $DCR_DB_PATH"\n', encoding="utf-8")
    stub.chmod(0o755)
    return repo


def test_dcr_dev_uses_repo_local_database(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """scripts/dcr-dev points DCR_DB_PATH at <repo>/.dcr-dev/dcr.db."""
    repo = _launcher_copy(tmp_path)
    monkeypatch.delenv("DCR_DB_PATH", raising=False)
    result = subprocess.run(
        ["bash", str(repo / "scripts" / "dcr-dev"), "status"],
        capture_output=True,
        text=True,
        cwd=str(repo),
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    assert f"Database:     {repo / '.dcr-dev' / 'dcr.db'}" in result.stdout


def test_dcr_dev_respects_existing_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """scripts/dcr-dev does not override an existing DCR_DB_PATH."""
    repo = _launcher_copy(tmp_path)
    env_db = tmp_path / "env.db"
    result = subprocess.run(
        ["bash", str(repo / "scripts" / "dcr-dev"), "status"],
        capture_output=True,
        text=True,
        cwd=str(repo),
        env={"PATH": "/usr/bin:/bin", "DCR_DB_PATH": str(env_db)},
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    assert f"Database:     {env_db}" in result.stdout


# --- No system installation in the repository ---


def test_skill_has_no_checkout_fallback() -> None:
    """The dcr-conversation skill must not fall back to the checkout binary."""
    skill = (REPO_ROOT / ".devin" / "skills" / "dcr-conversation" / "SKILL.md").read_text(encoding="utf-8")
    checkout_binary = "/home/julien/Projets/Outils/devin-conversations-retriever/.venv/bin/dcr"
    assert checkout_binary not in skill
    assert "install-skills" not in skill


def test_install_scripts_removed() -> None:
    """install-skills scripts are gone — installation belongs to the integrator."""
    assert not (REPO_ROOT / "scripts" / "install-skills.sh").exists()
    assert not (REPO_ROOT / "scripts" / "install-skills.ps1").exists()


def test_no_repo_script_creates_global_links() -> None:
    """No repository script creates a global wrapper or skill symlink."""
    for script in (REPO_ROOT / "scripts").iterdir():
        if not script.is_file():
            continue
        content = script.read_text(encoding="utf-8", errors="ignore")
        assert ".local/bin" not in content, script
        assert "install-skills" not in content, script
