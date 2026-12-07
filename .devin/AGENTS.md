# .devin/AGENTS.md — Devin Conversations Retriever

## Project Identity

- **Name**: Devin Conversations Retriever (DCR)
- **Type**: CLI tool (Python) — MCP server rejected (ADR-0004)
- **Purpose**: Decrypt, index, and permanently archive conversation histories from both Cascade (encrypted `.pb`) and Devin Local (SQLite `sessions.db`). The SQLite database is a permanent archive — conversations are never deleted.

## Inventory

### Rules
- `update-docs` (model_decision) — met a jour progress.md, docs/architecture.md, docs/index.md, AGENTS.md quand un milestone est complete ou en fin de session
- `definition-of-done` (model_decision) — criteres pour marquer un milestone comme termine
- `test-with-code` (model_decision) — exige un test par module ; tests cibles pendant l'iteration, suite deterministe complete avant commit, lane real opt-in
- `git-commit-discipline` (model_decision) — granularite au cas par cas, validation utilisateur avant commit, tests avant commit, pas de commit en bloc
- `task-sequencing` (model_decision) — execute les taches d'une phase sequentiellement, valide tests + utilisateur avant de passer a la suivante

### Skills
- `cascade-self-config` (global skill, project references in `.devin/skills/cascade-self-config/references/`)
- `dcr-conversation` (project skill — `@conversation` retrieval & context injection)

### Workflows
- `/end-session` — protocole de handoff en fin de session

## Development Commands

```bash
# Setup (Linux/macOS)
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"

# Setup (Windows)
python -m venv .venv
.venv\Scripts\pip install -e ".[dev]"

# Test — deterministic lane (real-data tests skipped by default)
.venv/bin/pytest tests/ -v                         # Linux/macOS
.venv\Scripts\pytest tests/ -v                     # Windows
.venv/bin/python -m pytest tests/ -v --run-real -m real  # real-data smoke lane (opt-in)

# CLI
.venv/bin/dcr sync                  # Linux/macOS
.venv\Scripts\dcr sync              # Windows
.venv/bin/dcr search "query"
.venv/bin/dcr list [-p <project>]
.venv/bin/dcr show <id_or_uuid>
.venv/bin/dcr export <id_or_uuid> [-o file]
.venv/bin/dcr status
.venv/bin/dcr html
.venv/bin/dcr serve [--port 8765] [--host 127.0.0.1] [--allow-network] [--no-sync] [--open]
```

## Key Files

- `progress.md` — current status, read first
- `docs/architecture.md` — technical design before coding
- `docs/index.md` — documentation router
- `docs/decisions/` — ADRs for design rationale
- `src/dcr/decrypt.py` — AES-256-GCM decryption module
- `src/dcr/parser.py` — protobuf wire-format parser
- `src/dcr/devin_local.py` — Devin Local SQLite reader (sessions.db → TrajectoryInfo, full-tree, on_main_chain)
- `src/dcr/indexer.py` — SQLite + FTS5 indexer with sync() (both Cascade + Devin Local) and archival (stale conversations are archived, never deleted)
- `src/dcr/search.py` — FTS5 search engine with filters and auto-sync
- `src/dcr/cli.py` — CLI interface with 12 subcommands (sync, search, list, show, export, status, html, serve, pack, unpack, backup, restore)
- `src/dcr/html_render.py` — Shared HTML rendering for `dcr html` (static) + `dcr serve` (interactive) — ADR-0010
- `src/dcr/serve.py` — Local HTTP server (`dcr serve`) for interactive overview + refresh + side drawer — ADR-0010
- `src/dcr/pack.py` — Pack/unpack conversations for transfer between DCR databases (compressed SQLite bundle) + backup/restore — ADR-0012 + ADR-0013
- `artifacts/` — gitignored, contains decrypted data

## Conventions

- All new code in `src/dcr/`
- Tests mirror `src/` structure in `tests/`
- Update `progress.md` at end of each session
- The AES key is a known constant, not a secret
