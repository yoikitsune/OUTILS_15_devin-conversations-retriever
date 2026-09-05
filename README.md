# Devin Conversations Retriever (DCR)

Decrypt, index, and permanently archive your local Windsurf Cascade conversation histories.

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

## Quick Start

### Linux / macOS

```bash
# Install
git clone <repo-url> && cd devin-conversations-retriever
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"

# (optional) expose dcr globally + install the @conversation skill
./scripts/install-skills.sh

# Sync database with your conversations
.venv/bin/dcr sync

# Search
.venv/bin/dcr search "protobuf parsing"

# List conversations
.venv/bin/dcr list -l 10

# Show a specific conversation (prefix matching works)
.venv/bin/dcr show 04a36d38

# Generate static HTML overview
.venv/bin/dcr html

# Launch interactive local HTTP server (refresh + side drawer)
.venv/bin/dcr serve --open

# Check database status
.venv/bin/dcr status
```

### Windows

```powershell
# 1. Install Python 3.10+ (if not already present)
winget install Python.Python.3.12

# 2. Clone and install
git clone <repo-url> && cd devin-conversations-retriever
python -m venv .venv
.venv\Scripts\pip install -e ".[dev]"

# 3. (optional) expose dcr globally + install the @conversation skill
powershell -ExecutionPolicy Bypass -File .\scripts\install-skills.ps1
#   → creates %APPDATA%\devin\skills\dcr-conversation (junction)
#   → creates %USERPROFILE%\.local\bin\dcr.cmd (wrapper to the venv binary)
#   → you may need to open a new terminal for the PATH change to take effect

# 4. Sync + use (same commands as Linux, just .venv\Scripts\ instead of .venv/bin/)
.venv\Scripts\dcr sync
.venv\Scripts\dcr status
.venv\Scripts\dcr search "protobuf parsing"
.venv\Scripts\dcr list -l 10
.venv\Scripts\dcr serve --open
```

> **Windows notes:**
> - Avoid the Microsoft Store Python stub (`WindowsApps\python.exe`) — use the
>   official python.org build (via `winget` or downloaded directly).
> - If `install-skills.ps1` fails with an execution policy error, run it with
>   `powershell -ExecutionPolicy Bypass -File .\scripts\install-skills.ps1`.
> - The database is stored at `%LOCALAPPDATA%\dcr\dcr.db` on Windows
>   (vs `~/.local/share/dcr/dcr.db` on Linux/macOS).
> - Devin Local `sessions.db` is expected at `%APPDATA%\devin\cli\sessions.db`
>   on Windows (vs `~/.local/share/devin/cli/sessions.db` on Linux/macOS).

## CLI Reference

```
dcr [--db DB_PATH] <command> [options]

Commands:
  sync       Sync database with cascade .pb files (archives stale, never deletes)
  search     Full-text search conversations
  list       List indexed conversations
  show       Show a specific conversation (supports ID prefix)
  export     Export a conversation as markdown
  status     Show database statistics
  html       Generate sortable HTML overview (static)
  serve      Launch local HTTP server (interactive overview + refresh + side drawer)

Search options:
  -l, --limit N        Max results (default: 20)
  -p, --project PATH   Filter by project path
  -s, --source TABLE   Restrict to rounds|steps|checkpoints
  --no-sync            Skip auto-sync before search

Serve options:
  --port N             Port (default: 8765)
  --host ADDR          Bind address (default: 127.0.0.1, non-loopback refused
                       without --allow-network)
  --allow-network      Allow non-loopback bind (with warning — no auth)
  --no-sync            Skip initial sync
  --open               Open the default browser at startup

Global:
  --db PATH            Override database location (default: ~/.local/share/dcr/dcr.db)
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
```

> **The SQLite database is a permanent archive.** Once a conversation is indexed,
> it is never deleted — even if the source `.pb` file is removed by Windsurf.

| Module | Purpose | Tests |
|---|---|---|
| `decrypt.py` | AES-256-GCM decryption | 10 |
| `parser.py` | Protobuf wire-format parsing | 23 |
| `indexer.py` | SQLite + FTS5 indexing + sync + archival | 44 |
| `search.py` | FTS5 search with filters + auto-sync | 26 |
| `cli.py` | CLI with 8 subcommands | 58 |
| `html_render.py` | Shared HTML rendering (dcr html + dcr serve) | — |
| `serve.py` | Local HTTP server (dcr serve) — refresh + side drawer | 19 |
| **Total** | | **267** |

## Database Schema

**Tables**: `conversations`, `rounds`, `steps`, `checkpoints`
**FTS5**: `rounds_fts` (prompt), `steps_fts` (content_text), `checkpoints_fts` (user_intent, session_summary, ...)
**Triggers**: 9 auto-sync triggers (insert/delete/update per FTS5 table)
**Location**: `~/.local/share/dcr/dcr.db` (Linux/macOS) · `%LOCALAPPDATA%\dcr\dcr.db` (Windows)

## Development

```bash
# Run tests (Linux/macOS)
.venv/bin/pytest tests/ -v

# Run tests (Windows)
.venv\Scripts\pytest tests/ -v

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
- **Testing**: `pytest` (267 tests)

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
│   ├── indexer.py       # SQLite + FTS5 indexer with sync()
│   ├── search.py        # FTS5 search engine
│   ├── cli.py           # CLI interface (dcr) — 8 subcommands
│   ├── html_render.py   # Shared HTML rendering (dcr html + dcr serve)
│   └── serve.py         # Local HTTP server (dcr serve) — ADR-0010
├── tests/            # 267 tests
├── docs/             # Architecture, ADRs, index
├── progress.md       # Living status board
└── pyproject.toml    # Dependencies + entry points
```

## License

MIT
