# Devin Conversations Retriever (DCR)

Decrypt, index, and permanently archive your local Windsurf Cascade and Devin Local conversation histories.

## Why?

DCR supports two conversation sources:

- **Windsurf Cascade** — AES-256-GCM encrypted protobuf `.pb` files in
  `~/.codeium/windsurf/cascade/` (Linux/macOS) or
  `%USERPROFILE%\.codeium\windsurf\cascade\` (Windows). The built-in
  `trajectory_search` is limited to 50 chunks per query and can't search
  across conversations.
- **Devin Local** — plaintext SQLite `sessions.db` in
  `~/.local/share/devin/cli/sessions.db` (Linux/macOS) or
  `%APPDATA%\devin\cli\sessions.db` (Windows). No built-in cross-session
  search exists.

DCR solves this by:

- **Decrypting** all `.pb` files using the known AES key (Cascade)
- **Reading** `sessions.db` in read-only mode (Devin Local)
- **Parsing** the protobuf wire format without compiled schemas (Cascade)
- **Indexing** conversations in a permanent SQLite archive with FTS5 full-text search
- **Archiving** conversations whose source file/row is later removed — they are never deleted from the database
- **Searching** across all conversations (active and archived) with BM25 ranking and filters
- **Transferring** conversations between DCR databases via compressed SQLite bundles (`dcr pack` / `dcr unpack`)
- **Backing up** and restoring the database safely (`dcr backup` / `dcr restore`)

## Quick Start

> **Development only.** `dcr` no longer installs anything system-wide (wrapper,
> skill symlink, systemd unit) — that belongs to the integrator (ADR-0015).
> The development launcher is `scripts/dcr-dev`; it points `DCR_DB_PATH` at
> `<repo>/.dcr-dev/dcr.db` so the canonical archive is never touched by default.

### Linux / macOS

```bash
# Install
git clone <repo-url> && cd devin-conversations-retriever
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"

# Sync the development database with your conversations
./scripts/dcr-dev sync

# Search
./scripts/dcr-dev search "protobuf parsing"

# List conversations
./scripts/dcr-dev list -l 10

# Show a specific conversation (prefix matching works)
./scripts/dcr-dev show 04a36d38

# Export a conversation (dialogue mode by default on stdout)
./scripts/dcr-dev export 04a36d38
./scripts/dcr-dev export 04a36d38 --mode audit
./scripts/dcr-dev export 04a36d38 --mode summary

# Generate static HTML overview
./scripts/dcr-dev html

# Launch interactive local HTTP server (refresh + side drawer)
./scripts/dcr-dev serve --open

# Check database status
./scripts/dcr-dev status

# Pack conversations for transfer to another machine
./scripts/dcr-dev pack -o archive.dcrpack              # all devin_local conversations
./scripts/dcr-dev pack 42 -o one.dcrpack               # single conversation by ID
./scripts/dcr-dev pack --project /path -o proj.dcrpack # by project filter

# Import conversations from a bundle
./scripts/dcr-dev unpack archive.dcrpack
./scripts/dcr-dev unpack archive.dcrpack --dry-run     # preview without writing

# Backup and restore the database
./scripts/dcr-dev backup                                # timestamped backup
./scripts/dcr-dev restore backup.db                     # restore (safety check)
./scripts/dcr-dev restore backup.db --force             # restore (override safety check)
```

### Windows

```powershell
# 1. Install Python 3.10+ (if not already present)
winget install Python.Python.3.12

# 2. Clone and install
git clone <repo-url> && cd devin-conversations-retriever
python -m venv .venv
.venv\Scripts\pip install -e ".[dev]"

# 3. Set the development database (scripts/dcr-dev is Bash-only)
$env:DCR_DB_PATH = ".dcr-dev\dcr.db"

# 4. Sync + use (same commands as Linux, just .venv\Scripts\ instead of .venv/bin/)
.venv\Scripts\dcr sync
.venv\Scripts\dcr status
.venv\Scripts\dcr search "protobuf parsing"
.venv\Scripts\dcr list -l 10
.venv\Scripts\dcr serve --open

# Pack / unpack / backup / restore (same as Linux, just .venv\Scripts\)
.venv\Scripts\dcr pack -o archive.dcrpack
.venv\Scripts\dcr unpack archive.dcrpack
.venv\Scripts\dcr backup
.venv\Scripts\dcr restore backup.db
```

> **Windows notes:**
> - Avoid the Microsoft Store Python stub (`WindowsApps\python.exe`) — use the
>   official python.org build (via `winget` or downloaded directly).
> - `scripts/dcr-dev` is a Bash launcher; on Windows, set `DCR_DB_PATH` to
>   `.dcr-dev\dcr.db` manually before running `.venv\Scripts\dcr` (shown above).
> - The database is stored at `%LOCALAPPDATA%\dcr\dcr.db` on Windows
>   (vs `~/.local/share/dcr/dcr.db` on Linux/macOS).
> - Devin Local `sessions.db` is expected at `%APPDATA%\devin\cli\sessions.db`
>   on Windows (vs `~/.local/share/devin/cli/sessions.db` on Linux/macOS).

## CLI Reference

```
dcr [--db DB_PATH] <command> [options]

Commands:
  sync       Sync database with cascade .pb files + devin_local sessions.db (archives stale, never deletes)
  search     Full-text search conversations
  list       List indexed conversations
  show       Show a specific conversation (supports ID prefix)
  export     Export a conversation as markdown
  status     Show database statistics
  html       Generate sortable HTML overview (static; written next to the resolved database)
  serve      Launch local HTTP server (interactive overview + refresh + side drawer)
  pack       Pack devin_local conversations into a compressed .dcrpack bundle for transfer
  unpack     Import conversations from a .dcrpack bundle into this database
  backup     Create a consistent backup of the DCR database (WAL-safe)
  restore    Restore the DCR database from a backup file

Search options:
  -l, --limit N        Max results (default: 20)
  -p, --project PATH   Filter by project path
  -s, --source TABLE   Restrict to rounds|steps|checkpoints|tool_calls
  --source-type TYPE   Filter by source type (cascade|devin_local)
  --date-from DATE     Filter conversations created after DATE
  --date-to DATE       Filter conversations created before DATE
  --no-sync            Skip auto-sync before search

Export options:
  -o, --output FILE    Write markdown to FILE (default: stdout)
  --mode MODE          dialogue|audit|summary|full. Defaults: dialogue on
                       stdout, full with -o. dialogue = user/assistant text;
                       audit = detailed steps + last checkpoint only;
                       summary = metadata/structure + last checkpoint only;
                       full = all steps and all checkpoints.
  --full-tree          Include lateral branches (dialogue/audit/full;
                       summary has no steps and is unchanged)
  --no-sync            Skip auto-sync before exporting

Pack options:
  <ids...>             Optional conversation IDs/UUIDs (default: all devin_local)
  -o, --output FILE    Output path (default: stdout)
  -p, --project PATH   Filter by project path
  --date-from DATE     Pack conversations created after DATE
  --date-to DATE       Pack conversations created before DATE
  --no-sync            Skip auto-sync before packing

Unpack options:
  <bundle>             Path to .dcrpack bundle file
  --dry-run            List conversations that would be imported without writing

Backup options:
  -o, --output FILE    Output path (default: dcr.db.YYYYMMDD-HHMMSS next to DB)

Restore options:
  <backup>             Path to backup database file
  --force              Override safety check (restore even if current DB has more conversations)

Serve options:
  --port N             Port (default: 8765)
  --host ADDR          Bind address (default: 127.0.0.1, non-loopback refused
                       without --allow-network)
  --allow-network      Allow non-loopback bind (with warning — no auth)
  --no-sync            Skip initial sync
  --open               Open the default browser at startup

Global:
  --db PATH            Override database location (precedence: --db, then
                       $DCR_DB_PATH, then ~/.local/share/dcr/dcr.db)
```

## What Gets Extracted

Each conversation is indexed with:

| Field | Source | Example |
|---|---|---|
| `title` | First line of checkpoint `user_intent` | "Merge Conflict Resolution" |
| `project_path` | Protobuf field 7 → 1 → 1 | `/home/user/projects/myapp` |
| `git_branch` | Protobuf field 7 → 1 → 4 | `main`, `features/auth` |
| `model` | Step metadata field 28 | `glm-5-2` |
| `created_at` | First step timestamp | `1721900000.0` |
| `updated_at` | Last step timestamp | `1721980000.0` |
| `steps` | Each step with content, timestamp, model | — |
| `rounds` | Grouped by user input cycles | — |
| `checkpoints` | Summaries, edited files, plan snapshots | — |

## Architecture

```
.pb files → decrypt.py → parser.py → indexer.py → search.py → cli.py
              AES-256     protobuf     SQLite+FTS5    BM25       argparse
              GCM         wire-format  permanent      filters
                                         archive
                                                            ↓
                                              html_render.py (shared render)
                                              serve.py (local HTTP server)
                                              ADR-0010 — interactive overview

sessions.db → devin_local.py → indexer.py (same unified schema)
              SQLite reader     source_type='devin_local'

                                              pack.py (transfer + backup/restore)
                                              ADR-0012 + ADR-0013
```

> **The SQLite database is a permanent archive.** Once a conversation is indexed,
> it is never deleted — even if the source `.pb` file is removed by Windsurf or
> the session is removed from `sessions.db`.

| Module | Purpose | Tests |
|---|---|---|
| `decrypt.py` | AES-256-GCM decryption | 10 |
| `parser.py` | Protobuf wire-format parsing | 23 |
| `devin_local.py` | Devin Local SQLite reader (sessions.db → TrajectoryInfo) | 32 |
| `indexer.py` | SQLite + FTS5 indexing + sync + archival | 44 |
| `search.py` | FTS5 search with filters + auto-sync | 26 |
| `cli.py` | CLI with 12 subcommands | 66 |
| `html_render.py` | Shared HTML rendering (dcr html + dcr serve) | — |
| `serve.py` | Local HTTP server (dcr serve) — refresh + side drawer | 19 |
| `pack.py` | Pack/unpack transfer + backup/restore (ADR-0012 + ADR-0013) | 23 |
| **Total** | | **373** |

## Database Schema

**Tables**: `conversations`, `rounds`, `steps`, `checkpoints`
**FTS5**: `rounds_fts` (prompt), `steps_fts` (content_text), `checkpoints_fts` (user_intent, session_summary, ...)
**Triggers**: 9 auto-sync triggers (insert/delete/update per FTS5 table)
**Location**: `~/.local/share/dcr/dcr.db` (Linux/macOS) · `%LOCALAPPDATA%\dcr\dcr.db` (Windows)

## Development

```bash
# Development launcher — uses <repo>/.dcr-dev/dcr.db (never the canonical archive)
./scripts/dcr-dev status

# Run deterministic tests (Linux/macOS; real-data tests are skipped)
.venv/bin/pytest tests/ -v

# Run deterministic tests (Windows)
.venv\Scripts\pytest tests/ -v

# Run real-data smoke tests explicitly (local Cascade/Devin data)
.venv/bin/python -m pytest tests/ -v --run-real -m real        # Linux/macOS
.venv\Scripts\python -m pytest tests/ -v --run-real -m real  # Windows

# Run specific module tests
.venv/bin/pytest tests/test_search.py -v        # Linux/macOS
.venv\Scripts\pytest tests/test_search.py -v    # Windows
```

## Tech Stack

- **Language**: Python 3.10+
- **Encryption**: `cryptography` (AES-256-GCM)
- **Parsing**: `protobuf` (wire-format, no schema compilation)
- **Search**: SQLite + FTS5 (BM25 ranking)
- **CLI**: `argparse`
- **HTTP server**: stdlib `http.server` (interactive overview — ADR-0010, no new dependency)
- **Backup**: `sqlite3.Connection.backup()` (online backup API — ADR-0013, WAL-safe)
- **Testing**: `pytest` (deterministic default lane + opt-in real-data smoke lane)

## Sources

- Decryption and parsing logic adapted from [windsurf-local-user-data-decryption](https://github.com/dayearleo/windsurf-local-user-data-decryption) (MIT)
- The AES key (`safeCodeiumworldKeYsecretBalloon`) is a known global constant — see [ADR-0003](docs/decisions/0003-reuse-windsurf-decrypt-tools.md)
- MCP server rejected in favor of CLI + Rule + cascade-self-config integration — see [ADR-0004](docs/decisions/0004-cli-over-mcp.md)

## Project Structure

```
.
├── src/dcr/
│   ├── decrypt.py       # AES-256-GCM decryption
│   ├── parser.py        # Protobuf wire-format parser
│   ├── devin_local.py   # Devin Local SQLite reader (sessions.db → TrajectoryInfo)
│   ├── indexer.py       # SQLite + FTS5 indexer with sync()
│   ├── search.py        # FTS5 search engine
│   ├── cli.py           # CLI interface (dcr) — 12 subcommands
│   ├── html_render.py   # Shared HTML rendering (dcr html + dcr serve)
│   ├── serve.py         # Local HTTP server (dcr serve) — ADR-0010
│   └── pack.py          # Pack/unpack transfer + backup/restore — ADR-0012 + ADR-0013
├── tests/            # 373 tests
├── scripts/
│   ├── dcr-dev       # Development launcher (DCR_DB_PATH → .dcr-dev/dcr.db)
│   └── check_devin_schema.py
├── integration.json  # Integration contract (integrator consumes it — ADR-0015)
├── docs/             # Architecture, ADRs, index
├── progress.md       # Living status board
└── pyproject.toml    # Dependencies + entry points
```

## License

MIT
