# Architecture — Devin Conversations Retriever

> Last updated: 2026-12-01 (filtres de sessions Devin Local — kind/origin/workspace_dirs, 309 tests)

## Overview

```
~/.codeium/windsurf/cascade/*.pb     ~/.local/share/devin/cli/sessions.db
%USERPROFILE%\.codeium\windsurf\     %APPDATA%\devin\cli\sessions.db
       │                                       │
        │                                       │
        ▼                                       │
  ┌─────────────┐                               │
  │  decrypt.py  │  AES-256-GCM decryption       │
  │              │  Key: safeCodeiumworldKeYsecretBalloon
  └──────┬───────┘                               │
         │ plaintext protobuf bytes               │
         ▼                                       │
  ┌─────────────┐                               │
  │  parser.py   │  Protobuf wire-format parsing │
  │  (enriched)  │  CortexTrajectory → steps     │
  │              │  + thinking + tool_calls       │
  └──────┬───────┘                               │
         │ TrajectoryInfo (enriched)             │
         │                                       │
         │              ┌────────────────────┐   │
         │              │  devin_local.py     │   │
         │              │  (new module)       │   │
         │              │  SQLite reader      │◄──┘
         │              │  sessions.db →      │
         │              │  TrajectoryInfo     │
         │              └─────────┬──────────┘   │
         │                        │              │
         ▼                        ▼              │
  ┌─────────────────────────────────────────┐    │
  │  indexer.py  — unified schema            │    │
  │  source_type: 'cascade' | 'devin_local'  │    │
  │  conversations (+agent_mode, +costs)     │    │
  │  steps (+role, +thinking, +tool_calls)   │    │
  │  rounds | checkpoints                     │    │
  │  sync(): auto-detects both sources        │    │
  │  missing source → archive (never delete)  │    │
  └──────┬──────────────────────────────────┘    │
         │ reads from DB ◄────────────────────────┘
         ▼
  ┌─────────────┐
  │  search.py   │  FTS5 full-text search (BM25)
  │              │  filters: project, date, source_table
  │              │  auto-sync before search (archives stale)
  └──────┬───────┘
         │ search results
         ▼
  ┌─────────────┐
  │  cli.py      │  Command-line interface
  │              │  sync, search, list, show, export, status, html, serve,
  │              │  pack, unpack, backup, restore
  └──────┬──────┘
         │
         ▼
  ┌─────────────────┐    ┌──────────────────┐
  │  html_render.py  │    │  serve.py         │
  │  (shared render) │    │  (HTTP server)    │
  │  overview table  │◄───│  GET /            │
  │  + sort script   │    │  GET /api/...     │
  │  + refresh JS    │    │  127.0.0.1 only   │
  │  + drawer JS     │    │  (ADR-0010)       │
  └─────────────────┘    └──────────────────┘
  ┌─────────────────┐
  │  pack.py         │  Pack/unpack transfer (ADR-0012)
  │  + backup/restore│  Backup/restore (ADR-0013)
  └─────────────────┘
```

> **Key principle**: The SQLite database is a **permanent archive**. Once a conversation
> is indexed, it is never deleted — even if the source file is removed. Conversations whose
> source disappears are marked `archived=1` but remain fully searchable. This applies to
> **both** Cascade (`.pb` files) and Devin Local (`sessions.db` entries).

## Modules

### `decrypt.py` — Decryption

- **Source**: Adapted from `windsurf-local-user-data-decryption/tools/decrypt_pb.py`
- **Input**: `.pb` file path
- **Output**: Raw protobuf bytes
- **Algorithm**: AES-256-GCM, key = `safeCodeiumworldKeYsecretBalloon`
- **File format**: `[nonce 12B][ciphertext][GCM tag 16B]`

### `parser.py` — Protobuf Parsing (enrichment cancelled — Phase 1B)

- **Source**: Adapted from `windsurf-local-user-data-decryption/tools/scan_trajectory.py`
- **Input**: Decrypted protobuf bytes
- **Output**: Structured `TrajectoryInfo` with:
  - `trajectory_id`: UUID (top-level field 1)
  - `cascade_id`: UUID (top-level field 6, filename stem)
  - `project_path`: Project directory (top-level field 7 → field 1 → field 1, stripped of `file://` prefix)
  - `git_branch`: Git branch name (top-level field 7 → field 1 → field 4)
  - `model`: AI model name (step metadata field 28, e.g. `glm-5-2`)
  - `created_at`: Timestamp of first step (Unix epoch seconds)
  - `updated_at`: Timestamp of last step
  - `title`: Derived from checkpoint `user_intent` first line, fallback to first user prompt
  - `steps`: List of `StepInfo` with `type`, `status`, `variant_field`, `variant_data`, `content_text`, `timestamp`, `model`, **`thinking`**, **`tool_calls_json`**, **`role`** (enriched — see ADR-0005)
  - `checkpoints`: List of `CheckpointInfo` with summaries, edited files, plan snapshots
  - `rounds`: List of `RoundInfo` grouping steps by user input cycles
- **Key variant_fields**:
  - `19` = user_input (user's prompt)
  - `20` = planner_response (field 1 = visible text, field 3 = thinking, field 7 = tool_calls, field 8 = visible text)
  - `28` = run_command (field 23 = command, field 24 = output, field 28 = shell)
  - `30` = checkpoint (compression summary)
  - `37` = command_result (field 24 = output)
- **Enrichment (ADR-0005, Phase 1B — deferred)**: The current parser extracts only `content_text` via naive string extraction. The `.pb` files already contain structured data (thinking in field 3, tool calls in field 7, command strings in field 23, outputs in field 24) that is currently **discarded**. Enriching the parser recovers this data retroactively — a re-index (`dcr sync --force`, new flag) of existing `.pb` files populates `thinking` and `tool_calls_json` for all past Cascade conversations. **Deferred to Phase 1B** (orthogonal to Devin Local MVP; Devin Local captures these fields for free in Phase 1A via JSON keys).
- **Title derivation logic**:
  1. `conversation_title` from any checkpoint (field 10) — usually empty
  2. First line of `user_intent` from first checkpoint (field 4) — e.g. "Merge Conflict Resolution\n..."
  3. First user prompt truncated to 80 chars
  4. `cascade_id` or `trajectory_id` as last resort

### `devin_local.py` — Devin Local SQLite Reader (completed — ADR-0005 Phase 1A)

- **Status**: Completed (M8 / Phase 1A.1)
- **Input**: `~/.local/share/devin/cli/sessions.db` (Linux/macOS) or `%APPDATA%\devin\cli\sessions.db` (Windows) — opened in `mode=ro`
- **Output**: List of `TrajectoryInfo` (reuses existing dataclasses from `parser.py`)
- **Schema**: Devin Local uses `refinery` migrations (21 versions as of 2026-12-01, additive). Tables read by dcr: `sessions`, `message_nodes` (forest with compaction). Other tables present: `tool_call_state` (+ `source_node_ids` since v18), `prompt_history`, `app_state`, `rendered_commits`, `subagent_heads` (v17), `live_row_times` (v20), `session_window_tools` (v21), `message_search` FTS5 (v19, internal to Devin — not read by dcr).
- **Critical**: `message_nodes` has NO SQL columns `role`/`content`/`thinking`/`tool_calls` — those are **keys inside the `chat_message` JSON string**. SQL columns are: `row_id, session_id, node_id, parent_node_id, chat_message (JSON), created_at, metadata (JSON)`. `devin_local.py` must `json.loads(chat_message)` per node.
- **Mapping** (see ADR-0005 for full table):
  - `sessions.id` (slug) → `cascade_id` (universal ID)
  - `message_nodes` (**full tree**, all nodes) → `steps`, ordered by `created_at ASC, node_id ASC` (`node_id` is NOT chronological — 3705 inversions on a 466-node session)
  - `chat_message.role` (user/assistant/system/tool) → `variant_field` + `role` column
  - `chat_message.thinking.thinking` (nested object) → `StepInfo.thinking`
  - `chat_message.tool_calls` (JSON array) → `StepInfo.tool_calls_json`
  - `chat_message.tool_call_id` → `StepInfo.tool_call_id` (tool-role nodes only)
  - `node_id`, `parent_node_id` → new `steps` columns (preserve forest structure)
  - `on_main_chain` (computed via tip→root walk on `sessions.main_chain_id`) → new `steps` column (0/1)
  - `metadata.extensions["compact/prior_node_ids"]` → `checkpoints` (session_summary = compaction node's content)
  - `sessions.metadata.total_credit_cost` → `credit_cost`; `sessions.metadata.total_acu_cost` → `acu_cost` (NO token_input/output/cached — they don't exist at session level)
  - `sessions.metadata.client_meta["x-dcr-session-kind"]` → `session_kind` when present; otherwise heuristic classification: `desktop` if the first system node contains `inside Devin Desktop`, `cli` if a user node carries `chisel/client-message-id` in `chat_message.metadata.extensions` (node-level metadata is also tolerated), `acp` as fallback
  - `sessions.metadata.client_meta["x-dcr-session-origin"]` → `session_origin` (NULL when absent)
  - `sessions.workspace_dirs` (JSON array) → `workspace_dirs`; `sessions.working_directory` is the fallback when the array is empty/absent. `project_path` still stores `working_directory` for display/backward compatibility
- **Full-tree rationale**: 62 % of nodes are lateral branches (regenerations, edited prompts) — valuable signal for `cascade-self-config` diagnosis. `on_main_chain` flag keeps default `dcr show` lean; `dcr show --full-tree` (Phase 2.5) surfaces branches.
- **Schema versioning**: reads `refinery_schema_history` — warns on unknown versions, degrades gracefully (additive schema). `KNOWN_SCHEMA_VERSION = 21` (verified 2026-12-01 — migrations 17–21 are `subagent_heads`, `tool_call_state_source_nodes`, `add_message_search`, `live_row_times`, `window_tools`; all additive, none affect columns read by dcr). See ADR-0006 for compatibility strategy, `scripts/check_devin_schema.py` for deep checks, `tests/test_schema_compat.py` for CI tripwire.
- **Skill observability (known blind spot)**: model-invoked skills are visible — `chat_message.tool_calls` entries with `name="skill"` and `arguments={"skill": "<name>"}`, plus a tool-result node containing `<skill name="..." status="running">`. **Slash-invoked skills leave no trace in `sessions.db`**: the injected content is not stored in `chat_message`, there is no dedicated column/table/metadata extension (only `agent-ext/skills-loaded`, the *catalog* of available skills, exists), and `prompt_history` stores no `/...` commands. Devin Desktop emits `skill-invoked`/`skill-activated` telemetry events but only to an ephemeral spool (`skill_events_spool.jsonl`, drained off-box) — not persisted locally. ATIF `transcripts/*.json` show the same limitation (tool calls only).

### `indexer.py` — SQLite + FTS5 Indexing (unified schema — ADR-0005)

- **Database**: `~/.local/share/dcr/dcr.db` (Linux/macOS) or `%LOCALAPPDATA%\dcr\dcr.db` (Windows) — configurable via `--db`, then `$DCR_DB_PATH`, then the default (`indexer.resolve_db_path()`, ADR-0015). Development uses `scripts/dcr-dev` → `<repo>/.dcr-dev/dcr.db`.
- **Tables**:
  - `conversations`: id, cascade_id, trajectory_id, title, trajectory_type, source, project_path, git_branch, model, created_at, updated_at, step_count, round_count, checkpoint_count, pb_mtime, pb_size, archived, archived_at, indexed_at, **`source_type`** ('cascade'|'devin_local'), **`agent_mode`** (verified: normal/accept-edits/bypass/''), **`credit_cost`**, **`acu_cost`**, **`session_kind`** (desktop/cli/acp for Devin Local; NULL for Cascade), **`session_origin`**, **`workspace_dirs`** (JSON array serialized as TEXT)
  - `rounds`: id, conversation_id, round_number, prompt, start_step, end_step
  - `steps`: id, conversation_id, step_index, type, status, variant_field, content_text, timestamp, model, **`role`** (user/assistant/system/tool), **`thinking`**, **`tool_calls_json`**, **`tool_call_id`**, **`node_id`** (Devin Local), **`parent_node_id`** (Devin Local), **`on_main_chain`** (0/1, Devin Local)
  - `checkpoints`: id, conversation_id, step_index, checkpoint_index, user_intent, session_summary, code_change_summary, memory_summary, conversation_title, plan_snapshot, intent_only, included_step_index_start, included_step_index_end, edited_files
  - `tool_calls` (Phase 2.1): id, conversation_id, step_id, tool_call_id, tool_name, arguments_json, result_step_id, result_text — joins `chat_message.tool_calls` (assistant) with tool-role nodes (results) via `tool_call_id`
- **FTS5 virtual tables**: `rounds_fts` (prompt), `steps_fts` (content_text), `checkpoints_fts` (user_intent, session_summary, code_change_summary, memory_summary, conversation_title), `tool_calls_fts` (arguments_json, result_text)
- **Triggers**: 12 auto-sync triggers (insert/delete/update on each FTS5 table: rounds, steps, checkpoints, tool_calls)
- **Indexes**: cascade_id, project_path, created_at, archived, source_type, conversation_id (rounds/steps/checkpoints)
- **Migrations**: `MIGRATION_SQL` list — `ALTER TABLE` statements run after `SCHEMA_SQL`, with `try/except` for idempotency. ADR-0005 columns added here (source_type, agent_mode, credit_cost, acu_cost, role, thinking, tool_calls_json, tool_call_id, node_id, parent_node_id, on_main_chain). Session-filter columns (`session_kind`, `session_origin`, `workspace_dirs`) are likewise additive migrations; pre-existing Devin Local rows with NULL `session_kind` or `workspace_dirs` are re-read once by the sync backfill logic.
- **Indexing strategy — Cascade**: Incremental — skip files where mtime + size match existing record. Conversations whose `.pb` file no longer exists are **archived** (archived=1), never deleted. (Cascade parser enrichment deferred to Phase 1B — see ADR-0005 D5.)
- **Indexing strategy — Devin Local**: Incremental on three signals (see `_sync_devin_local`): `sessions.last_activity_at` (title/metadata changes), `MAX(message_nodes.created_at)` (nodes newer than last recorded activity), and `message_nodes` row count vs indexed `step_count` (same-second appends and backdated batch inserts — `last_activity_at` is NOT bumped by every `message_nodes` write, e.g. compaction/forest rewrites; verified 2026-12-01, see B10 in progress.md). A fourth signal is schema backfill: rows indexed before `session_kind`/`workspace_dirs` existed are re-read once, even when unchanged. **Full-tree** indexing (all `message_nodes`, not just main chain). Sessions absent from `sessions.db` are **archived** (same principle — never delete). Opened in `mode=ro` to avoid lock contention.
- **sync()**: Auto-detects both sources (`~/.codeium/windsurf/cascade/*.pb` + `~/.local/share/devin/cli/sessions.db` on Linux/macOS; `%USERPROFILE%\.codeium\windsurf\cascade\*.pb` + `%APPDATA%\devin\cli\sessions.db` on Windows). Missing source = silent skip. Dispatches to `_sync_cascade()` + `_sync_devin_local()`.
- **Paginated listing** (ADR-0014): `list_conversations_page(limit, offset, project=None, kind=None, origin=None)` returns `{"rows", "total"}` with deterministic order `created_at DESC, id DESC` (the `id` tie-breaker protects page boundaries on duplicate timestamps). `list_filter_options(project=None, kind=None, origin=None)` computes contextual select options over the filtered archive — each dimension ignores only its own active filter. `list_conversations()` remains the unchanged legacy/CLI primitive.

### `search.py` — Search Engine

- **Query type**: FTS5 full-text (BM25 ranking)
- **Tables searched**: `rounds_fts`, `steps_fts`, `checkpoints_fts`, `tool_calls_fts` (all by default, or restrict via `source_table`)
- **Filters**: `project` (exact + path-prefix match across `project_path` and every `workspace_dirs` entry), `date_from`/`date_to` (on `created_at`), `source_table` (rounds/steps/checkpoints/tool_calls), `source_type` (cascade/devin_local)
- **Snippets**: FTS5 `snippet()` with `>>>match<<<` markers, 20-word window
- **Query escaping**: Tokens wrapped in double quotes to prevent FTS5 syntax injection; `AND`/`OR`/`NOT` preserved
- **Deduplication**: `search_conversations()` returns one result per conversation (best match)
- **Auto-sync**: Calls `sync()` before search if `auto_sync=True` (default)
- **Result format**: `SearchResult` dataclass with conversation metadata, source table, snippet, score
- **Limit**: Configurable, default 50

### `cli.py` — Command-Line Interface

- **Entry point**: `dcr` (declared in `pyproject.toml`)
- **Subcommands**:
  - `dcr sync` — Sync database with **both** cascade `.pb` files and devin_local `sessions.db` (incremental, archives stale conversations — never deletes)
  - `dcr search <query>` — Full-text search with `-p/--project`, `-s/--source` (rounds/steps/checkpoints/tool_calls), `--source-type` (cascade/devin_local), `-l/--limit`, `--date-from/--date-to` filters
  - `dcr list` — List conversations with `-l/--limit`, `-p/--project` (exact or path-prefix match across all workspace dirs), `--source-type` (cascade/devin_local), `--kind` (cascade/desktop/cli/acp), `--origin` (exact `x-dcr-session-origin`), `--no-sync`, shows `source_type` column
  - `dcr show <cascade_id>` — Show conversation details (supports UUID prefix, slug, or numeric DB id). Displays thinking/tool_calls enrichment flags (`{T}`, `{C}`), tool calls summary. `--full-tree` shows lateral branches (`on_main_chain=0`); default = main chain only.
  - `dcr export <cascade_id>` — Export conversation as structured markdown with `--mode dialogue|audit|summary|full` (ADR-0009): `dialogue` = user/assistant text only (default stdout), `audit` = detailed steps with thinking/tool calls/results but only the last checkpoint, `summary` = metadata/structure plus the last checkpoint only, `full` = all steps and all checkpoints (default `-o`). `--full-tree` applies to step-bearing modes (`dialogue`, `audit`, `full`) and is irrelevant to `summary`. A `full` stdout export of more than 100 main-chain steps emits a size warning on stderr. Supports `-o/--output`, UUID prefix, slug, or numeric DB id.
  - `dcr status` — Database statistics (per-source breakdown: cascade vs devin_local, tool_call_count)
  - `dcr html` — Generate sortable HTML overview (`-o/--output`), date columns use `data-sort` attribute with Unix timestamp for correct numeric sorting. Uses `html_render.render_overview_html` (shared with `dcr serve`).
  - `dcr serve` — Launch a local HTTP server (stdlib `http.server`) for interactive paginated overview. `--port` (default 8765), `--host` (default 127.0.0.1, non-loopback refused without `--allow-network`), `--no-sync`, `--open`. See `serve.py`, ADR-0010 and the pagination/sync contract in ADR-0014.
  - `dcr pack [<ids...>]` — Pack devin_local conversations into a compressed `.dcrpack` bundle (SQLite + gzip). Filters: `-o/--output`, `-p/--project`, `--date-from/--date-to`, `--no-sync`. Default: all devin_local conversations. See `pack.py` and ADR-0012.
  - `dcr unpack <bundle>` — Import conversations from a `.dcrpack` bundle. `--dry-run` previews without writing. Update-on-conflict (idempotent via `cascade_id`). Imported conversations marked `imported=1` (exempt from sync archival). See `pack.py` and ADR-0012.
  - `dcr backup [-o file]` — Create a consistent backup via `sqlite3.Connection.backup()` (WAL-safe online backup API). Default filename: `dcr.db.YYYYMMDD-HHMMSS`. See `pack.py` and ADR-0013.
  - `dcr restore <backup>` — Restore from a backup file. Safety check refuses if current DB has more conversations than the backup (use `--force` to override). Cleans up WAL/SHM sidecars. See `pack.py` and ADR-0013.
- **Auto-sync**: Enabled by default for `search`, `list`, `html` and the **startup** of `serve` (disable the serve startup sync with `--no-sync`). Since ADR-0014, `GET /` and pagination/filter navigation in `dcr serve` never sync; only the Refresh button calls `sync=1`.
- **Global option**: `--db <path>` to override database location

### `html_render.py` — Shared HTML Rendering (ADR-0010)

- **Status**: Completed (chantier `dcr-serve`, 2026-08-19)
- **Purpose**: Centralise le rendu HTML de l'overview pour éviter la duplication entre `dcr html` (statique) et `dcr serve` (interactif). Évite l'import circulaire `cli.py` ↔ `serve.py`.
- **Public API**:
  - `render_overview_html(convs, *, with_refresh_button=False, total=None, limit=100, offset=0, page=1, filters=None, options=None) -> str` — fragment HTML (tableau + script de tri page-local ; pagination, filtres serveur, bouton Refresh + JS fetch + drawer si `with_refresh_button=True`)
  - `render_overview_page(convs, *, with_refresh_button=False, title=..., total=None, limit=100, offset=0, page=1, filters=None, options=None) -> str` — document HTML complet encapsulant le fragment
- **Mode statique** (`dcr html`, `with_refresh_button=False`) : tableau + script de tri uniquement
- **Mode interactif** (`dcr serve`, `with_refresh_button=True`) : tableau paginé côté serveur + bouton Refresh (fetch `/api/conversations?sync=1` + re-render `<tbody>`) + filtres serveur Type/Projet/Origin dont les options sont contextuelles (compatibles avec les autres filtres actifs, calculées sur l'archive filtrée). L'URL porte `page`, `project`, `kind`, `origin` ; le tri par clic est conservé mais explicitement libellé « cette page seulement » ; l'ancien bloc de statistiques globales est supprimé. La colonne **Statut** vient des `runs/*/run.json` (voir `status.py`) et ne participe ni au tri ni au filtrage serveur. Drawer latéral inchangé (clic ligne → fetch `/api/conversation/<id>/summary` → render panneau, Échap/overlay ferme, lien « voir la conversation ↗ » vers `/conversation/<id>`, clic autre ligne = remplacement)
- **Page conversation** (`render_conversation_page`, `/conversation/<id>`) : fil de discussion complet en page dédiée — hiérarchie dialogue d'abord : prompts utilisateur et réponses visibles en bulles distinctes, questions `ask_user_question` rendues inline, réponses utilisateur identifiées via les `tool_call_id` des `ask_user_question` puis affichées sans préfixe technique ni JSON brut (`selected` + `custom_text` sont aplaties en texte lisible). Les métadonnées de conversation, steps système/outils/commandes, thinking et tool calls restent disponibles dans des accordéons `<details>` fermés par défaut ; les steps assistant sans texte visible ni question sont groupés avec le contexte technique au lieu de produire des bulles vides. `?full=1` pour inclure les branches latérales (`on_main_chain=0`), main chain par défaut avec exception pour les `ask_user_question` pending stockées sur branche latérale
- **Sécurité** : échappement HTML systématique (`html.escape` côté Python, `_esc` côté JS) sur tous les champs dynamiques

### `serve.py` — Local HTTP Server (ADR-0010, pagination/sync contract ADR-0014)

- **Status**: Completed (chantier `dcr-serve`, 2026-08-19 ; pagination serveur 2026-12-03)
- **Purpose**: Serveur HTTP local pour overview interactif paginé (refresh explicite + panneau latéral). Distinct d'ADR-0004 (MCP rejeté) — ici consommation visuelle humaine via navigateur, pas de coût token.
- **Stack**: stdlib uniquement (`http.server.ThreadingHTTPServer` + `BaseHTTPRequestHandler` + `urllib.parse` + `re`), zéro nouvelle dépendance.
- **Endpoints**:
  - `GET /` — page HTML complète, **read-only sans sync**, rendue depuis la page demandée. Query params honorés : `page` (1-based), `project`, `kind`, `origin` ; `limit` est aussi accepté pour un usage explicite. La navigation pagination/filtres met l'URL à jour côté navigateur.
  - `GET /api/conversations` — JSON paginé, **no-sync par défaut** : `{"rows", "total", "limit", "offset", "page", "filters", "options", "sync_info", "sync_performed", "generated_at"}`. `conversations` reste un alias transitoire de `rows`. Query params : `kind` (`desktop`/`cli`/`acp`/`cascade`), `project` (exact/path-prefix segment-aware sur tous les workspace dirs), `origin` (exact), `limit` (défaut 100, maximum 200 avec clamping explicite), `offset` (≥ 0) ou `page` (≥ 1, mutuellement exclusif avec `offset`). Paramètres invalides → 400. `sync=1` déclenche une sync explicite sous `threading.Lock` (bouton Refresh) ; sans ce flag aucune sync n'est faite.
  - `GET /api/conversation/<id>/summary` — JSON : `{"conversation": {métadonnées}, "last_checkpoint": {...}|None}` (read-only, pas de sync, pas de lock). 400 sur id non-entier, 404 si absent.
  - `GET /conversation/<id>` — page HTML du fil de discussion complet (`render_conversation_page`, main chain par défaut avec exception pour les questions interactives pending, `?full=1` pour l'arbre complet). Read-only, pas de sync. 400/404 comme summary.
- **Statut des runs** (`status.py`) : `load_run_statuses(runs_dir)` scanne `runs/*/run.json` (projet superviseur) et indexe par `session_id` ; `effective_statut` corrige `en-cours` + pid mort → `interrompu` (même règle que `superviseur/attendre.py`). `attach_run_statuses` joint sur `cascade_id` → `run_status`/`run_id` injectés dans les convs servies (`GET /` et `/api/conversations`). `--runs-dir` pour changer le chemin (défaut `~/Projets/Outils/superviseur/runs`).
- **Sécurité** (ADR-0010) : bind `127.0.0.1` par défaut. `validate_host` refuse toute adresse non-loopback (hors `127.0.0.0/8` et `::1`) sans flag `--allow-network` explicite + warning. Les conversations peuvent contenir du code projet/secrets.
- **Primitives partagées** : `Indexer.list_conversations_page` + `Indexer.list_filter_options` alimentent la pagination et les options contextuelles (ADR-0014) ; `Indexer.get_conversation_summary(db_id)` (lue par l'endpoint summary) est une primitive réutilisable ; `dcr export --mode summary` applique la même sémantique de sélection du dernier checkpoint dans le rendu markdown (ADR-0009, implémenté 2026-12-08).

### `server.py` — MCP Server (Rejected)

- **Status**: Rejected — see [ADR-0004](decisions/0004-cli-over-mcp.md)
- **Rationale**: MCP server imposes permanent token cost (~3-5K tokens/turn) for tools used occasionally. CLI (`dcr`) already complete with 12 subcommands and 309 tests. 0/9 decision criteria favor MCP for this use case.
- **Integration path**: DCR integrates with Cascade via CLI calls (`run_command`) and optionally via a dedicated skill. No MCP configuration needed.

### `pack.py` — Pack/Unpack Transfer + Backup/Restore (ADR-0012 + ADR-0013)

- **Status**: Completed (2026-09-05)
- **Purpose**: Two distinct features in one module:
  1. **Pack/unpack** (ADR-0012) — Transfer `devin_local` conversations between DCR databases via a compressed SQLite bundle (`.dcrpack`).
  2. **Backup/restore** (ADR-0013) — Safeguard the DCR database with consistent backups (WAL-safe) and restore with safety checks.
- **Pack format**: SQLite database (no FTS5/triggers — target DB rebuilds via its own triggers) + gzip compression. `_meta` table with `format_version`. `BUNDLE_FORMAT_VERSION = 1`.
- **Pack selection**: By conversation ID/UUID, `--project` filter, `--date-from`/`--date-to` filters, or all `devin_local` by default. Cascade conversations are excluded (re-derivable from `.pb` files).
- **Unpack behavior**: Insert or update by `cascade_id` (idempotent). On update: preserve target conversation row ID, delete/reinsert children (steps, rounds, checkpoints, tool_calls). Step ID remapping: old step ID → new step ID, applied to `tool_calls.step_id` and `tool_calls.result_step_id`. Imported conversations marked `imported=1`.
- **Imported flag**: `conversations.imported INTEGER DEFAULT 0`. Set to `1` by `unpack_bundle()`. `_sync_devin_local()` excludes `imported=1` from stale-session archival (imported conversations don't exist in the target machine's `sessions.db`).
- **Backup**: `sqlite3.Connection.backup()` — the SQLite online backup API. Produces a consistent copy even in WAL mode (handles WAL checkpoint automatically). Default filename: `dcr.db.YYYYMMDD-HHMMSS`.
- **Restore**: Validates backup (readable SQLite + DCR tables), safety check (refuses if current DB has more conversations), overwrites DB file + cleans WAL/SHM sidecars. `--force` overrides safety check.
- **Tests**: 23 (14 pack/unpack + 9 backup/restore) in `tests/test_pack.py`.

## Data Flow

1. **On `dcr sync`**: Scan **both** sources:
   - **Cascade**: `~/.codeium/windsurf/cascade/*.pb` → decrypt → parse → index (incremental on mtime+size). Missing `.pb` → archive (archived=1, never delete). (Parser enrichment — thinking/tool_calls — deferred to Phase 1B; current parser extracts `content_text` only.)
   - **Devin Local**: `~/.local/share/devin/cli/sessions.db` (Linux/macOS) or `%APPDATA%\devin\cli\sessions.db` (Windows), read-only → read sessions + **all** `message_nodes` (full tree, `json.loads(chat_message)` per node) → compute `on_main_chain` via tip→root walk + classify `session_kind` (self-tag → Desktop marker → CLI marker → ACP fallback) + capture `session_origin`/`workspace_dirs` → index (incremental on `last_activity_at` + `MAX(message_nodes.created_at)` + node count + NULL kind/workspace backfill). Compaction nodes → `checkpoints`. Missing sessions → archive (never delete).
2. **On `dcr search`**: Auto-sync (indexes new/modified, archives stale) → FTS5 query across rounds/steps/checkpoints → ranked results with snippets
3. **On `dcr show`**: Fetch conversation from SQLite → display metadata, rounds, steps, checkpoints
4. **On `dcr html`**: Auto-sync → generate sortable HTML table of all conversations (via `html_render.render_overview_page`)
5. **On `dcr export`**: Fetch conversation from SQLite → output structured markdown with rounds, steps (full content text), and checkpoints to stdout or file
6. **On `dcr serve`**: Perform one startup sync unless `--no-sync`, then launch local HTTP server (127.0.0.1). `GET /` is read-only and renders the URL-selected page/filters without syncing. Pagination/filter navigation calls `GET /api/conversations` in no-sync mode. Bouton Refresh → `GET /api/conversations?sync=1` (one explicit sync + JSON) → re-render `<tbody>` sans reload. Clic ligne → `GET /api/conversation/<id>/summary` (read-only, `Indexer.get_conversation_summary`) → drawer latéral. `threading.Lock` serializes explicit syncs only, preventing concurrent Refresh syncs under `ThreadingHTTPServer`.
7. **On `dcr pack`**: Select devin_local conversations (by ID/UUID, project, date filters, or all) → copy conversation + rounds + steps + checkpoints + tool_calls into a temporary SQLite bundle (no FTS5/triggers) → gzip compress → write to file or stdout.
8. **On `dcr unpack`**: Decompress bundle → read `_meta.format_version` (reject if newer than supported) → for each conversation: insert or update by `cascade_id` (idempotent), remap step IDs, mark `imported=1`. FTS5 rebuilt via existing triggers. `--dry-run` lists without writing.
9. **On `dcr backup`**: `sqlite3.Connection.backup()` copies the DB consistently (WAL-safe) to a timestamped file.
10. **On `dcr restore`**: Validate backup → safety check (current DB vs backup conversation count) → close current connection → overwrite DB file + clean WAL/SHM.

## Dependencies

| Package | Version | Purpose |
|---|---|---|
| `mcp` | >=1.27,<2 | MCP server SDK (FastMCP) — for M7 (deferred) |
| `cryptography` | >=43.0 | AES-256-GCM decryption |
| `protobuf` | >=5.0 | Protobuf wire-format parsing |
| `pydantic` | >=2.0 | Data models & validation |

## Performance Considerations

- Decryption: ~0.1s per file (5MB average)
- Parsing: ~0.05s per file
- Indexing: ~0.5s per file (FTS5 insert)
- Full batch (50 files): ~30s total
- Search: <10ms (FTS5 with BM25)
- Database size: ~50-100MB for 50 conversations

## Security

- The AES key is a **known global constant** (not a secret) — see ADR-0001
- All data stays local — no network calls
- `artifacts/` directory is gitignored (contains decrypted user data)
- No authentication needed (local stdio transport only)
