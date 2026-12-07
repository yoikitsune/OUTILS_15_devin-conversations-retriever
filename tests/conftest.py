"""Pytest configuration for deterministic test lanes.

By default tests must not read Julien's real Cascade/Devin Local data: those
sources are large, machine-dependent, and make the ordinary edit-test loop
unusable. Tests marked ``@pytest.mark.real`` are skipped unless ``--run-real``
is passed explicitly.
"""

from __future__ import annotations

from pathlib import Path

import pytest


def pytest_addoption(parser: pytest.Parser) -> None:
    """Register the opt-in flag for tests using real local user data."""
    parser.addoption(
        "--run-real",
        action="store_true",
        default=False,
        help="run tests that read real local Cascade/Devin data (slow, machine-dependent)",
    )


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Skip real-data tests unless the user explicitly opted in."""
    if config.getoption("--run-real"):
        return
    skip_real = pytest.mark.skip(reason="reads local user data; pass --run-real to enable")
    for item in items:
        if "real" in item.keywords:
            item.add_marker(skip_real)


@pytest.fixture(autouse=True)
def isolate_user_data_sources(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
) -> None:
    """Keep ordinary tests away from real Cascade and Devin Local sources."""
    if request.node.get_closest_marker("real"):
        return

    import dcr.devin_local as devin_local_mod
    import dcr.indexer as indexer_mod

    monkeypatch.setattr(indexer_mod, "DEFAULT_CASCADE_DIR", tmp_path / "no-cascade")
    monkeypatch.setattr(devin_local_mod, "DEFAULT_DEVIN_LOCAL_DB", tmp_path / "no-sessions.db")
