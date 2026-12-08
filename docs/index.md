# docs/index.md — Source-of-Truth Router

> Last updated: 2026-12-08 (M9 export modes completed)

## Project

**Devin Conversations Retriever (DCR)** — A CLI tool that decrypts, indexes, and enables full-text search across local conversation histories from **both** Cascade (encrypted `.pb` files) and **Devin Local** (SQLite `sessions.db`). The SQLite database is a **permanent archive** — conversations are never deleted, even when the source file is removed. CLI-only — MCP server rejected (see ADR-0004). Unified schema with `source_type` discriminator — see ADR-0005.

## Why

Windsurf/Devin Desktop stores conversation histories locally. Cascade uses encrypted protobuf files; Devin Local uses a plaintext SQLite database. `trajectory_search` is limited to 50 chunks per query and can't search across conversations. DCR indexes all conversations from both sources in a permanent SQLite FTS5 archive, and exposes search via a CLI — enabling both AI agents and humans to find any past discussion. Conversations whose source file is later removed are **archived, not deleted**.

## Documentation Map

| Document | Purpose | When to Read |
|---|---|---|
| [`/AGENTS.md`](../AGENTS.md) | Entry point for AI agents — stack, structure, conventions | First — always |
| [`/progress.md`](../progress.md) | Living status board — what's done, in progress, blocked | Every session start |
| [`/docs/architecture.md`](architecture.md) | Technical architecture — modules, data flow, schemas | Before touching code |
| [`/docs/export-modes-audit.md`](export-modes-audit.md) | Audit of 24 conversations using `dcr export` — usage patterns, friction, mode derivation | To understand ADR-0009 mode rationale |
| [`/docs/decisions/`](decisions/) | Architecture Decision Records (ADRs) | When questioning a design choice |
| [`/.devin/AGENTS.md`](../.devin/AGENTS.md) | Cascade-specific instructions | When working inside Windsurf |

## Source Modules

| Module | Purpose | Status |
|---|---|---|
| [`/src/dcr/decrypt.py`](../src/dcr/decrypt.py) | AES-256-GCM decryption of `.pb` files | Completed (M2) |
| [`/src/dcr/parser.py`](../src/dcr/parser.py) | Protobuf wire-format parsing (enrichment: thinking, tool_calls — Phase 1B, cancelled) | Completed (M3) — enrichment cancelled (Cascade abandoned) |
| [`/src/dcr/devin_local.py`](../src/dcr/devin_local.py) | Devin Local SQLite reader (`sessions.db` → `TrajectoryInfo`, full-tree, `chat_message` JSON) | Completed (M8 Phase 1A) |
| [`/src/dcr/indexer.py`](../src/dcr/indexer.py) | SQLite + FTS5 indexing with sync() (both sources, full-tree for Devin Local, session kind/origin/workspace capture) + deterministic paginated archive listing and contextual filter options | Completed (M4 + M8 Phase 1A + session filters 2026-12-01 + ADR-0014 pagination 2026-12-03) |
| [`/src/dcr/search.py`](../src/dcr/search.py) | FTS5 search engine with filters and auto-sync | Completed (M5) |
| [`/src/dcr/cli.py`](../src/dcr/cli.py) | CLI interface (`dcr`) with 12 subcommands (sync, search, list, show, export, status, html, serve, pack, unpack, backup, restore) | Completed (M6 + M9 export modes + chantier `dcr-serve` + ADR-0012 + ADR-0013) |
| [`/src/dcr/html_render.py`](../src/dcr/html_render.py) | Shared HTML rendering for `dcr html` (static) + `dcr serve` (interactive) — paginated overview table, page-local sort label, refresh JS, server-side type/project/origin filters, drawer JS, conversation-detail dialogue/accordion hierarchy | Completed (chantier `dcr-serve`, ADR-0010 + ADR-0014 pagination 2026-12-03 + dialogue hierarchy 2026-12-07) |
| [`/src/dcr/serve.py`](../src/dcr/serve.py) | Local HTTP server (stdlib `http.server`) for interactive overview — paginated/filterable archive API, explicit Refresh sync, side drawer | Completed (chantier `dcr-serve`, ADR-0010 + ADR-0014 pagination 2026-12-03) |
| [`/src/dcr/pack.py`](../src/dcr/pack.py) | Pack/unpack conversations for transfer between DCR databases (compressed SQLite bundle) + backup/restore | Completed (ADR-0012 + ADR-0013) |
| [`/.devin/skills/dcr-conversation/SKILL.md`](../.devin/skills/dcr-conversation/SKILL.md) | `@conversation` skill — retrieve & inject past conversation context | Completed (M8 Phase 4) — globally distributed via symlink (ADR-0007, path migrated to XDG by ADR-0008) |
| [`/scripts/dcr-dev`](../scripts/dcr-dev) | Development launcher — sets `DCR_DB_PATH` to `.dcr-dev/dcr.db`, never the canonical archive | Completed (ADR-0015) |
| [`/integration.json`](../integration.json) | Integration contract consumed by the integrator (facts, not machine install paths) | Completed (ADR-0015) |

## Decision Records

| ADR | Title | Status |
|---|---|---|
| [ADR-0001](decisions/0001-use-python-mcp-sdk.md) | Use Python + MCP SDK (FastMCP) | Accepted (MCP rationale superseded by ADR-0004) |
| [ADR-0002](decisions/0002-sqlite-fts5-for-search.md) | SQLite + FTS5 for full-text search | Accepted |
| [ADR-0003](decisions/0003-reuse-windsurf-decrypt-tools.md) | Reuse windsurf-local-user-data-decryption tools | Accepted |
| [ADR-0004](decisions/0004-cli-over-mcp.md) | CLI + Skill over MCP server | Accepted |
| [ADR-0005](decisions/0005-unified-schema-devin-local.md) | Unified schema for Devin Local + Cascade | Accepted |
| [ADR-0006](decisions/0006-devin-local-schema-compat.md) | Devin Local schema compatibility strategy | Accepted |
| [ADR-0007](decisions/0007-skill-distribution-symlinks.md) | Skill distribution via symlinks (global rule removal) | Accepted (path amended by ADR-0008; CLI companion superseded by ADR-0015) |
| [ADR-0008](decisions/0008-migrate-xdg-skill-paths.md) | Migration to XDG-convention skill paths | Accepted |
| [ADR-0009](decisions/0009-export-modes.md) | Export modes based on usage audit | Accepted (implemented 2026-12-08) |
| [ADR-0010](decisions/0010-local-http-server.md) | Local HTTP server for interactive overview (`dcr serve`) | Accepted (implemented 2026-08-19) |
| [ADR-0011](decisions/0011-windows-support.md) | Windows support — platform-aware paths + UTF-8 encoding | Accepted (implemented 2026-09-05) |
| [ADR-0012](decisions/0012-pack-unpack-transfer.md) | `dcr pack` / `dcr unpack` — transfer conversations between DCR databases | Accepted (implemented 2026-09-05) |
| [ADR-0013](decisions/0013-backup-restore.md) | `dcr backup` / `dcr restore` — database backup and restore | Accepted (implemented 2026-09-05) |
| [ADR-0014](decisions/0014-serve-pagination-sync-contract.md) | `dcr serve` server-side pagination and explicit sync contract | Accepted (implemented 2026-12-03) |
| [ADR-0015](decisions/0015-dev-perimeter-integrator.md) | dcr stays in its development perimeter; installation delegated to the integrator | Accepted (implemented 2026-12-07) |

## Verification

```bash
# Run the deterministic test lane (real-data tests are skipped by default)
.venv/bin/python -m pytest tests/ -v

# Run the real-data smoke lane explicitly (local Cascade/Devin data, opt-in)
.venv/bin/python -m pytest tests/ -v --run-real -m real

# Schema compatibility check
python scripts/check_devin_schema.py         # human-readable
python scripts/check_devin_schema.py --json  # JSON for CI

# CLI usage — development launcher (never touches the canonical archive)
./scripts/dcr-dev sync       # Sync the dev DB (.dcr-dev/dcr.db)
./scripts/dcr-dev status     # Show DB stats (active + archived, per source, tool_calls count)
./scripts/dcr-dev list -l 5  # List 5 most recent conversations
./scripts/dcr-dev list -p /path/to/project  # Filter by project path
./scripts/dcr-dev list --source-type devin_local  # Filter by source type
./scripts/dcr-dev list --kind acp                # Filter by detected/self-tagged session kind
./scripts/dcr-dev list --origin superviseur-worker  # Filter by x-dcr-session-origin
./scripts/dcr-dev search "protobuf"  # Full-text search (includes archived)
./scripts/dcr-dev search "read" --source-type devin_local  # Filter by source type
./scripts/dcr-dev search "file_path" -s tool_calls  # Search tool_calls table
./scripts/dcr-dev show 04a36d38       # Show conversation (main chain only)
./scripts/dcr-dev show 04a36d38 --full-tree  # Show all steps incl. lateral branches
./scripts/dcr-dev export 04a36d38     # Export dialogue mode (default on stdout)
./scripts/dcr-dev export 04a36d38 --mode audit   # Detailed steps + last checkpoint only
./scripts/dcr-dev export 04a36d38 --mode summary # Metadata/structure + last checkpoint only
./scripts/dcr-dev export 04a36d38 --mode full    # All steps + all checkpoints
./scripts/dcr-dev export 04a36d38 --full-tree    # Dialogue export incl. lateral branches
./scripts/dcr-dev html                # Generate static HTML overview
./scripts/dcr-dev serve               # Launch local HTTP server (paginated overview + explicit refresh sync + drawer)
./scripts/dcr-dev serve --port 9000 --open   # Custom port + open browser
./scripts/dcr-dev serve --no-sync             # Skip initial sync (click Refresh to sync later)
./scripts/dcr-dev pack -o archive.dcrpack      # Pack all devin_local conversations
./scripts/dcr-dev pack 42 -o one.dcrpack       # Pack a single conversation by id
./scripts/dcr-dev pack --project /path -o proj.dcrpack  # Pack by project filter (matches every workspace_dirs entry)
./scripts/dcr-dev unpack archive.dcrpack       # Import conversations into this DB
./scripts/dcr-dev unpack archive.dcrpack --dry-run  # Preview without writing
./scripts/dcr-dev backup                            # Backup DB (timestamped filename by default)
./scripts/dcr-dev backup -o /path/to/backup.db      # Backup to specific path
./scripts/dcr-dev restore /path/to/backup.db        # Restore from backup (safety check)
./scripts/dcr-dev restore /path/to/backup.db --force  # Restore overriding safety check
```

> **Database precedence**: `--db` > `$DCR_DB_PATH` > `~/.local/share/dcr/dcr.db`.
> `scripts/dcr-dev` sets `DCR_DB_PATH` to `<repo>/.dcr-dev/dcr.db` unless it is
> already defined (ADR-0015).

> **Windows**: replace `.venv/bin/` with `.venv\Scripts\` (e.g. `.venv\Scripts\dcr sync`).
> DB location: `%LOCALAPPDATA%\dcr\dcr.db` (Windows) vs `~/.local/share/dcr/dcr.db` (Linux/macOS).
> Devin Local `sessions.db`: `%APPDATA%\devin\cli\sessions.db` (Windows) vs `~/.local/share/devin/cli/sessions.db` (Linux/macOS).
