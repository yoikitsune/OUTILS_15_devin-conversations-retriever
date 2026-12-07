# docs/index.md — Source-of-Truth Router

> Last updated: 2026-12-03 (pagination serveur + contrat sync explicite — ADR-0014)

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
| [`/docs/export-modes-audit.md`](export-modes-audit.md) | Audit of 24 conversations using `dcr export` — usage patterns, friction, mode derivation | Before implementing ADR-0009 |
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
| [`/src/dcr/cli.py`](../src/dcr/cli.py) | CLI interface (`dcr`) with 12 subcommands (sync, search, list, show, export, status, html, serve, pack, unpack, backup, restore) | Completed (M6 + chantier `dcr-serve` + ADR-0012 + ADR-0013) |
| [`/src/dcr/html_render.py`](../src/dcr/html_render.py) | Shared HTML rendering for `dcr html` (static) + `dcr serve` (interactive) — paginated overview table, page-local sort label, refresh JS, server-side type/project/origin filters, drawer JS | Completed (chantier `dcr-serve`, ADR-0010 + ADR-0014 pagination 2026-12-03) |
| [`/src/dcr/serve.py`](../src/dcr/serve.py) | Local HTTP server (stdlib `http.server`) for interactive overview — paginated/filterable archive API, explicit Refresh sync, side drawer | Completed (chantier `dcr-serve`, ADR-0010 + ADR-0014 pagination 2026-12-03) |
| [`/src/dcr/pack.py`](../src/dcr/pack.py) | Pack/unpack conversations for transfer between DCR databases (compressed SQLite bundle) + backup/restore | Completed (ADR-0012 + ADR-0013) |
| [`/.devin/skills/dcr-conversation/SKILL.md`](../.devin/skills/dcr-conversation/SKILL.md) | `@conversation` skill — retrieve & inject past conversation context | Completed (M8 Phase 4) — globally distributed via symlink (ADR-0007, path migrated to XDG by ADR-0008) |
| [`/scripts/install-skills.sh`](../scripts/install-skills.sh) | Skill installation script (Linux/macOS, symlinks) | Completed (ADR-0007, amended by ADR-0008) |
| [`/scripts/install-skills.ps1`](../scripts/install-skills.ps1) | Skill installation script (Windows, junctions) | Completed (ADR-0007, amended by ADR-0008) |

## Decision Records

| ADR | Title | Status |
|---|---|---|
| [ADR-0001](decisions/0001-use-python-mcp-sdk.md) | Use Python + MCP SDK (FastMCP) | Accepted (MCP rationale superseded by ADR-0004) |
| [ADR-0002](decisions/0002-sqlite-fts5-for-search.md) | SQLite + FTS5 for full-text search | Accepted |
| [ADR-0003](decisions/0003-reuse-windsurf-decrypt-tools.md) | Reuse windsurf-local-user-data-decryption tools | Accepted |
| [ADR-0004](decisions/0004-cli-over-mcp.md) | CLI + Skill over MCP server | Accepted |
| [ADR-0005](decisions/0005-unified-schema-devin-local.md) | Unified schema for Devin Local + Cascade | Accepted |
| [ADR-0006](decisions/0006-devin-local-schema-compat.md) | Devin Local schema compatibility strategy | Accepted |
| [ADR-0007](decisions/0007-skill-distribution-symlinks.md) | Skill distribution via symlinks (global rule removal) | Accepted (path amended by ADR-0008) |
| [ADR-0008](decisions/0008-migrate-xdg-skill-paths.md) | Migration to XDG-convention skill paths | Accepted |
| [ADR-0009](decisions/0009-export-modes.md) | Export modes based on usage audit | Accepted (implementation pending) |
| [ADR-0010](decisions/0010-local-http-server.md) | Local HTTP server for interactive overview (`dcr serve`) | Accepted (implemented 2026-08-19) |
| [ADR-0011](decisions/0011-windows-support.md) | Windows support — platform-aware paths + UTF-8 encoding | Accepted (implemented 2026-09-05) |
| [ADR-0012](decisions/0012-pack-unpack-transfer.md) | `dcr pack` / `dcr unpack` — transfer conversations between DCR databases | Accepted (implemented 2026-09-05) |
| [ADR-0013](decisions/0013-backup-restore.md) | `dcr backup` / `dcr restore` — database backup and restore | Accepted (implemented 2026-09-05) |
| [ADR-0014](decisions/0014-serve-pagination-sync-contract.md) | `dcr serve` server-side pagination and explicit sync contract | Accepted (implemented 2026-12-03) |

## Verification

```bash
# Run the deterministic test lane (real-data tests are skipped by default)
.venv/bin/python -m pytest tests/ -v

# Run the real-data smoke lane explicitly (local Cascade/Devin data, opt-in)
.venv/bin/python -m pytest tests/ -v --run-real -m real

# Schema compatibility check
python scripts/check_devin_schema.py         # human-readable
python scripts/check_devin_schema.py --json  # JSON for CI

# CLI usage
.venv/bin/dcr sync       # Sync DB with both cascade .pb + devin_local sessions.db
.venv/bin/dcr status     # Show DB stats (active + archived, per source, tool_calls count)
.venv/bin/dcr list -l 5  # List 5 most recent conversations
.venv/bin/dcr list -p /path/to/project  # Filter by project path
.venv/bin/dcr list --source-type devin_local  # Filter by source type
.venv/bin/dcr list --kind acp                # Filter by detected/self-tagged session kind
.venv/bin/dcr list --origin superviseur-worker  # Filter by x-dcr-session-origin
.venv/bin/dcr search "protobuf"  # Full-text search (includes archived)
.venv/bin/dcr search "read" --source-type devin_local  # Filter by source type
.venv/bin/dcr search "file_path" -s tool_calls  # Search tool_calls table
.venv/bin/dcr show 04a36d38       # Show conversation (main chain only)
.venv/bin/dcr show 04a36d38 --full-tree  # Show all steps incl. lateral branches
.venv/bin/dcr export 04a36d38     # Export conversation as markdown (thinking in <details>)
.venv/bin/dcr export 04a36d38 --full-tree  # Export all steps incl. branches
.venv/bin/dcr html                # Generate static HTML overview
.venv/bin/dcr serve               # Launch local HTTP server (paginated overview + explicit refresh sync + drawer)
.venv/bin/dcr serve --port 9000 --open   # Custom port + open browser
.venv/bin/dcr serve --no-sync             # Skip initial sync (click Refresh to sync later)
.venv/bin/dcr pack -o archive.dcrpack      # Pack all devin_local conversations
.venv/bin/dcr pack 42 -o one.dcrpack       # Pack a single conversation by id
.venv/bin/dcr pack --project /path -o proj.dcrpack  # Pack by project filter (matches every workspace_dirs entry)
.venv/bin/dcr unpack archive.dcrpack       # Import conversations into this DB
.venv/bin/dcr unpack archive.dcrpack --dry-run  # Preview without writing
.venv/bin/dcr backup                            # Backup DB (timestamped filename by default)
.venv/bin/dcr backup -o /path/to/backup.db      # Backup to specific path
.venv/bin/dcr restore /path/to/backup.db        # Restore from backup (safety check)
.venv/bin/dcr restore /path/to/backup.db --force  # Restore overriding safety check
```

> **Windows**: replace `.venv/bin/` with `.venv\Scripts\` (e.g. `.venv\Scripts\dcr sync`).
> DB location: `%LOCALAPPDATA%\dcr\dcr.db` (Windows) vs `~/.local/share/dcr/dcr.db` (Linux/macOS).
> Devin Local `sessions.db`: `%APPDATA%\devin\cli\sessions.db` (Windows) vs `~/.local/share/devin/cli/sessions.db` (Linux/macOS).
