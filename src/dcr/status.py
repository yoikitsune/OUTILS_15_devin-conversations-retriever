"""Run-status lookup for superviseur ACP sessions.

The superviseur project writes ``runs/<run-id>/run.json`` for each run. The
file carries ``session_id`` (the Devin session slug, i.e. the value stored in
``conversations.cascade_id`` for ``devin_local`` rows), ``statut``, ``pid``
and ``derniere_activite``. ``dcr serve`` joins these files onto the
conversation list to display the *real* run status instead of a temporal
heuristic.

Status correction (same rule as ``superviseur/attendre.py``): a run whose
``statut`` is ``en-cours`` but whose driver ``pid`` is dead is reported as
``interrompu`` — the session is reloadable, the turn is not progressing.

The runs directory is specific to the superviseur installation; it is
configurable via ``dcr serve --runs-dir`` and defaults to
``~/Projets/Outils/superviseur/runs`` when it exists.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

DEFAULT_RUNS_DIR = Path.home() / "Projets/Outils/superviseur/runs"


def _pid_alive(pid: Any) -> bool:
    """Return True if ``pid`` is a live process (signal-0 probe)."""
    if not pid:
        return False
    try:
        os.kill(int(pid), 0)
        return True
    except (OSError, ValueError, TypeError):
        return False


def effective_statut(run: dict[str, Any]) -> str:
    """Return the display status, correcting dead-driver ``en-cours`` runs."""
    statut = run.get("statut") or "?"
    if statut == "en-cours" and not _pid_alive(run.get("pid")):
        return "interrompu"
    return statut


def load_run_statuses(runs_dir: Path | str | None) -> dict[str, dict[str, Any]]:
    """Scan ``runs_dir/*/run.json`` and index statuses by Devin session id.

    Args:
        runs_dir: Directory containing ``<run-id>/run.json`` files. ``None``
            or a non-existent directory yields an empty mapping.

    Returns:
        ``{session_id: {"run_id", "statut", "tours", "derniere_activite"}}``.
        When several runs share a session id, the lexicographically last run
        directory wins (run ids are timestamp-prefixed, so this is the most
        recent run).
    """
    if not runs_dir:
        return {}
    root = Path(runs_dir).expanduser()
    if not root.is_dir():
        return {}
    statuses: dict[str, dict[str, Any]] = {}
    for run_json in sorted(root.glob("*/run.json")):
        try:
            run = json.loads(run_json.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        session_id = run.get("session_id")
        if not session_id:
            continue
        statuses[session_id] = {
            "run_id": run.get("id") or run_json.parent.name,
            "statut": effective_statut(run),
            "tours": run.get("tours"),
            "derniere_activite": run.get("derniere_activite"),
        }
    return statuses


def attach_run_statuses(
    convs: list[dict[str, Any]], statuses: dict[str, dict[str, Any]]
) -> None:
    """Set ``run_status``/``run_id`` on each conversation dict in place.

    The join key is ``cascade_id`` (Devin session slug for ``devin_local``
    rows). Conversations without a matching run get ``None``.
    """
    for conv in convs:
        st = statuses.get(conv.get("cascade_id"))
        conv["run_status"] = st["statut"] if st else None
        conv["run_id"] = st["run_id"] if st else None
