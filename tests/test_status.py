"""Tests for dcr.status — superviseur run.json status lookup."""

from __future__ import annotations

import json
import os
from pathlib import Path

from dcr.status import (
    attach_run_statuses,
    effective_statut,
    load_run_statuses,
)


def _write_run(runs_dir: Path, run_id: str, **fields) -> None:
    run_dir = runs_dir / run_id
    run_dir.mkdir(parents=True)
    payload = {"id": run_id, "session_id": "sess-1", "statut": "bilan-propose"}
    payload.update(fields)
    (run_dir / "run.json").write_text(json.dumps(payload), encoding="utf-8")


def test_load_run_statuses_empty_when_missing(tmp_path: Path):
    assert load_run_statuses(tmp_path / "nope") == {}
    assert load_run_statuses(None) == {}


def test_load_run_statuses_reads_run_json(tmp_path: Path):
    _write_run(tmp_path, "2026-01-01-000000-run1", session_id="silent-manta",
               statut="bilan-propose", tours=2, pid=None,
               derniere_activite=123.5)
    statuses = load_run_statuses(tmp_path)
    assert statuses["silent-manta"]["statut"] == "bilan-propose"
    assert statuses["silent-manta"]["run_id"] == "2026-01-01-000000-run1"
    assert statuses["silent-manta"]["tours"] == 2


def test_effective_statut_en_cours_dead_pid_is_interrompu():
    assert effective_statut({"statut": "en-cours", "pid": 99999999}) == "interrompu"
    assert effective_statut({"statut": "en-cours", "pid": None}) == "interrompu"


def test_effective_statut_en_cours_alive_pid_stays():
    assert effective_statut({"statut": "en-cours", "pid": os.getpid()}) == "en-cours"


def test_effective_statut_other_values_passthrough():
    assert effective_statut({"statut": "bilan-propose", "pid": None}) == "bilan-propose"
    assert effective_statut({"statut": "interrompu", "pid": None}) == "interrompu"


def test_load_run_statuses_last_run_wins(tmp_path: Path):
    _write_run(tmp_path, "2026-01-01-000000-old", session_id="sess-1", statut="bilan-propose")
    _write_run(tmp_path, "2026-01-02-000000-new", session_id="sess-1", statut="en-cours", pid=None)
    statuses = load_run_statuses(tmp_path)
    assert statuses["sess-1"]["statut"] == "interrompu"  # en-cours + pid mort
    assert statuses["sess-1"]["run_id"] == "2026-01-02-000000-new"


def test_load_run_statuses_skips_broken_json(tmp_path: Path):
    bad = tmp_path / "2026-01-01-bad"
    bad.mkdir()
    (bad / "run.json").write_text("{not json", encoding="utf-8")
    assert load_run_statuses(tmp_path) == {}


def test_attach_run_statuses_joins_on_cascade_id():
    convs = [
        {"id": 1, "cascade_id": "silent-manta"},
        {"id": 2, "cascade_id": "other-session"},
    ]
    attach_run_statuses(convs, {"silent-manta": {"statut": "bilan-propose", "run_id": "r1"}})
    assert convs[0]["run_status"] == "bilan-propose"
    assert convs[0]["run_id"] == "r1"
    assert convs[1]["run_status"] is None
    assert convs[1]["run_id"] is None
