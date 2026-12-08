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

# Decrypt + index all conversations (development DB — never the canonical archive)
./scripts/dcr-dev sync    # Linux/macOS (sets DCR_DB_PATH to .dcr-dev/dcr.db)
.venv\Scripts\dcr sync    # Windows (set DCR_DB_PATH manually)

./scripts/dcr-dev status  # Linux/macOS
.venv\Scripts\dcr status  # Windows

# Fast deterministic tests (real-data tests are skipped by default)
.venv/bin/pytest tests/ -q
```

> **Dev loop on a fresh `.dcr-dev` database** — read commands (`list`, `show`,
> `export`, `search`…) auto-sync implicitly, and a first full sync indexes
> everything (minutes, gigabytes, previously in total silence — the sync now
> announces itself on stderr). For cheap iterations: sync once explicitly
> (`./scripts/dcr-dev sync --recent N` for a bounded window), then use
> `--no-sync` on read commands.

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
│   ├── dcr-dev            # Development launcher (DCR_DB_PATH → .dcr-dev/dcr.db)
│   └── check_devin_schema.py  # Devin Local schema compatibility checker
├── integration.json       # Integration contract consumed by the integrator (ADR-0015)
├── tests/
│   ├── conftest.py       # Test isolation + opt-in real-data lane
│   ├── test_decrypt.py
│   ├── test_parser.py
│   ├── test_indexer.py
│   ├── test_search.py
│   ├── test_cli.py
│   ├── test_serve.py      # dcr serve HTTP server tests
│   ├── test_html_render.py # conversation-detail dialogue/accordion rendering tests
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
- Don't install anything system-wide from this repo (wrapper, skill symlink, systemd unit) — that belongs to the integrator (ADR-0015)
- Don't run `dcr` against the canonical archive during development — use `scripts/dcr-dev` or `DCR_DB_PATH`

## Current State

See `progress.md` for the live status board and `docs/index.md` for the full documentation router.
