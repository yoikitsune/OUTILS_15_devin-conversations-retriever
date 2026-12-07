# AGENTS.md — Devin Conversations Retriever

> CLI tool to decrypt, index, and permanently archive local Cascade and Devin Local conversation histories. The SQLite database is a permanent archive — conversations are never deleted.

## Quick Start

```bash
# Setup (Linux/macOS)
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"

# Setup (Windows)
python -m venv .venv
.venv\Scripts\pip install -e ".[dev]"

# Decrypt + index all conversations
.venv/bin/dcr sync        # Linux/macOS
.venv\Scripts\dcr sync    # Windows

.venv/bin/dcr status      # Linux/macOS
.venv\Scripts\dcr status  # Windows

# Fast deterministic tests (real-data tests are skipped by default)
.venv/bin/pytest tests/ -q
```

## Tech Stack

- **Language**: Python 3.10+
- **Encryption**: `cryptography` (AES-256-GCM decryption)
- **Protobuf**: `protobuf` (parsing CortexTrajectory)
- **Search**: SQLite + FTS5 (full-text search)
- **Interface**: CLI (`argparse`) — MCP server rejected per ADR-0004

## Project Structure

```
.
├── AGENTS.md              # You are here — entry point for AI agents
├── .devin/                # Devin configuration
│   ├── AGENTS.md          # Devin configuration instructions (scoped to .devin/)
│   └── rules/             # Behavioral rules
├── docs/
│   ├── index.md           # Source-of-truth router
│   ├── architecture.md    # Technical architecture
│   └── decisions/         # Architecture Decision Records (ADR)
├── progress.md            # Living progress tracker
├── pyproject.toml         # Project config
├── src/
│   └── dcr/               # Main package
│       ├── __init__.py
│       ├── devin_local.py # Devin Local SQLite reader (sessions.db → TrajectoryInfo)
│       ├── decrypt.py     # .pb decryption module
│       ├── parser.py      # Protobuf parsing (CortexTrajectory)
│       ├── indexer.py     # SQLite + FTS5 indexing
│       ├── search.py      # Search engine
│       ├── cli.py         # CLI interface (dcr) — 12 subcommands
│       ├── html_render.py # Shared HTML rendering (dcr html + dcr serve) — ADR-0010
│       ├── serve.py       # Local HTTP server (dcr serve) — ADR-0010
│       ├── pack.py        # Pack/unpack transfer + backup/restore (ADR-0012 + ADR-0013)
│       └── models.py      # Pydantic models
├── scripts/
│   ├── install-skills.sh  # Skill install (Linux/macOS, symlinks)
│   ├── install-skills.ps1 # Skill install (Windows, junctions)
│   └── check_devin_schema.py  # Devin Local schema compatibility checker
├── tests/
│   ├── conftest.py       # Test isolation + opt-in real-data lane
│   ├── test_decrypt.py
│   ├── test_parser.py
│   ├── test_indexer.py
│   ├── test_search.py
│   ├── test_cli.py
│   ├── test_serve.py      # dcr serve HTTP server tests
│   ├── test_pack.py       # dcr pack/unpack transfer tests
│   └── test_session_filters.py  # session kind/origin/workspace filters
└── artifacts/             # Decrypted/exported files (gitignored)
```

## Conventions

- Python code follows PEP 8, type hints required on all public functions
- Docstrings on all public functions (Google style)
- Tests in `tests/`, mirror `src/` structure
- No hardcoded secrets — the AES key is a known constant (see `docs/decisions/`)
- Keep `AGENTS.md`, `progress.md`, and `docs/index.md` up to date after each session

## What NOT to Do

- Don't create files in `.windsurf/` — use `.devin/` instead
- Don't commit `artifacts/` — it contains decrypted user data
- Don't add generic coding rules — they're already in the agent's training data
- Don't skip tests — every module must have corresponding test files

## Current State

See `progress.md` for the live status board and `docs/index.md` for the full documentation router.
