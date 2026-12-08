# progress.md — Living Status Board

> Last updated: 2026-12-08 (M9 export modes completed)

## Current Phase: Post-M9 — Export Modes completed

M2–M6 complete. M7 (MCP server) rejected (ADR-0004). M8 complete (all phases). ADR-0007 + ADR-0008 (skill distribution + XDG paths) done. **Chantier `dcr-serve` complet (2026-08-19)** : serveur HTTP local (`dcr serve`) avec refresh du tableau + panneau latéral de détail au clic sur une ligne (ADR-0010). **Support Windows (2026-09-05)** : chemins par défaut plateforme-aware (`%APPDATA%\devin\cli\sessions.db`, `%LOCALAPPDATA%\dcr\dcr.db`), encodage UTF-8 forcé dans le CLI (cp1252 ne supporte pas `✓`/`⚠`/`—`), BOM UTF-8 ajouté à `install-skills.ps1`, validation empirique complète (Python 3.12 via winget → venv → pip → install-skills.ps1 → 13 conversations Devin Local indexées, 255 tests passent).

**Page conversation + statut run (2026-12-02)** : `GET /conversation/<id>` sert le fil de discussion complet (`render_conversation_page` — bulles par rôle, thinking replié, tool calls inline, main chain par défaut, `?full=1` pour les branches). Colonne **Statut** dans le tableau : `dcr/status.py` scanne `runs/*/run.json` du projet superviseur, joint sur `session_id`/`cascade_id`, applique la règle « `en-cours` + pid mort = `interrompu` » (alignée sur `attendre.py`). `--runs-dir` pour changer le chemin (défaut `~/Projets/Outils/superviseur/runs`). Lien « voir la conversation ↗ » dans le drawer. 8 tests `test_status.py` + 6 tests serve ajoutés.

**Pagination serveur + contrat sync explicite (2026-12-03)** : `dcr serve` navigue désormais dans toute l'archive au lieu du lot historique de 500 rows. `Indexer.list_conversations_page` retourne `rows` + `total` avec ordre déterministe `created_at DESC, id DESC` (boundary stable malgré les doublons de timestamps) ; `list_filter_options` calcule les options de chaque select sur l'archive filtrée par les autres filtres. `/api/conversations` est no-sync par défaut (`sync=1` seulement pour Refresh), valide strictement `limit` (défaut 100, clamp documenté à 200), `offset` et `page`. `GET /` honore `page/project/kind/origin` sans sync ; l'URL est mise à jour pendant la navigation. Le tri par clic est explicitement « cette page seulement », le bloc de statistiques trompeur est supprimé, et les conversations `imported=1` restent comptées et filtrables. ADR-0014. `dcr html` reste hors scope ; sa dépréciation/suppression est un reste à arbitrer séparément.

**Nettoyage pp + lanes de tests (2026-12-07)** : le plugin pair-programming local est retiré du projet (skills `pp-*`, agents, règles de gates, templates et artefacts `.pp` — copies locales non trackées, sources intactes dans le plugin). Les fossiles trackés `PLAN_serve.md` et `docs/handoffs/HANDOFF_phase2.md` sont retirés du `main` mais restent dans l'historique git. La suite pytest est séparée en lane déterministe par défaut (`tests/conftest.py`, isolation automatique des vraies sources Cascade/Devin) et lane réelle opt-in (`--run-real -m real`). Les tests réels sont bornés à de petits échantillons `.pb` ; les deux tests qui indexaient le vrai `sessions.db` de 6 GB sont supprimés car leur couverture est déjà synthétique. Résultat mesuré : `319 passed, 16 skipped` en 13,83 s sur la lane normale ; `16 passed` en 1,18 s sur la lane réelle.

**Séparation dev/prod — ADR-0015 (2026-12-07)** : `dcr` reste dans son périmètre de développement ; l'installation système (wrapper `~/.local/bin/dcr`, symlink global du skill, unité systemd) appartient à l'intégrateur (`~/Projets/Outils/integrateur`). `DCR_DB_PATH` est implémenté avec la précédence `--db` > `DCR_DB_PATH` > défaut stable, résolu par `indexer.resolve_db_path()` (utilisé par `Indexer` et `SearchEngine`). Nouveau lanceur `scripts/dcr-dev` (base `.dcr-dev/dcr.db`, gitignorée, jamais la canonique). Garde-fou non bloquant : warning stderr unique quand la base par défaut est résolue depuis un checkout ; l'artefact figé (site-packages) n'est pas affecté. `scripts/install-skills.{sh,ps1}` supprimés ; le skill `dcr-conversation` ne retombe plus sur le binaire du checkout. `integration.json` déclare le contrat d'intégration. `dcr html` écrit son overview par défaut à côté de la base résolue (`.dcr-dev/conversations.html` en dev) — cohérent avec `DCR_DB_PATH`. 14 nouveaux tests (`tests/test_dev_perimeter.py`) ; suite déterministe : `334 passed, 16 skipped` en 14,07 s.

**Hiérarchie dialogue de la page conversation (2026-12-07)** : `/conversation/<id>` met désormais les prompts utilisateur et les réponses visibles en avant dans des bulles distinctes. Les métadonnées de conversation, steps système/outils/commandes, thinking et tool calls restent disponibles dans des accordéons `<details>` fermés par défaut ; les steps assistant sans texte visible ni question utilisateur sont groupés avec leurs résultats techniques au lieu de produire des bulles vides. Les questions `ask_user_question` sont rendues comme contenu dialogue (y compris les questions pending stockées sur branche latérale), et les réponses associées aux `ask_user_question` sont traitées comme des tours utilisateur, avec suppression du préfixe technique et aplatissement des résultats JSON (`selected` + `custom_text`) en réponse lisible. Nouveau `tests/test_html_render.py` ; suite déterministe : `343 passed, 16 skipped` en 14,95 s.

**Modes export audit/summary — M9 complet (2026-12-08)** : ADR-0009 phases 2–3 implémentées dans `cmd_export`. `--mode audit` rend les steps retenues avec contenu, thinking, tool calls et steps de résultats, mais ne conserve que le dernier checkpoint ; `--mode summary` rend uniquement métadonnées, structure (compteurs steps/rounds/checkpoints) et dernier checkpoint, sans steps/rounds ni branches latérales. `--full-tree` conserve le même comportement que `full` pour les modes à steps (`dialogue`, `audit`, `full`) et est sans effet en `summary` par construction. Un export explicite `--mode full` vers stdout d'une conversation de plus de 100 steps main-chain émet maintenant un warning stderr avec taille/lignes ; aucun warning pour `-o`. 9 tests ajoutés dans `tests/test_cli.py` (fixture multi-checkpoints, audit vs full, dernier checkpoint seul, summary strict, warning stderr, interactions `--full-tree`). Suite déterministe : `357 passed, 16 skipped` en 15,05 s.

**Filtres de sessions Devin Local (2026-12-01)** : capture de `session_kind` (self-tag `x-dcr-session-kind` → marker Desktop → marker CLI → fallback ACP), `session_origin` (`x-dcr-session-origin`) et `workspace_dirs` (JSON array, fallback `working_directory`) à l'indexation. Migrations additives + réindexation unique des rows `devin_local` dont `session_kind` ou `workspace_dirs` est NULL. Filtre projet unifié exact/path-prefix sur tous les workspace dirs (list/search/pack/serve). `dcr list --kind/--origin`, query params `kind/project/origin` sur `/api/conversations`, et filtres Type/Projet/Origin dans la page `dcr serve`. Pack/unpack préserve les nouveaux champs (bundle additif rétrocompatible). Validation lecture seule sur `sessions.db` réelle : la session supervisée `panoramic-marigold` est lue comme `acp` / `superviseur-worker` avec le workspace du projet. 297 tests passent hors tests `real_*` (12 désélectionnés), dont 17 nouveaux tests synthétiques dans `tests/test_session_filters.py`.

**ADR-0009** (2026-08-09): export modes based on usage audit — audit of 24 conversations using `dcr` revealed 88% of exports are filtered by the agent with shell pipes (`head`, `sed -n`, `grep`, `wc`). Four modes introduced: `dialogue` (default for stdout), `audit`, `summary`, `full` (default for `-o`). Root cause: `session_summary` in checkpoints represents 70–90% of export size (O(N²) growth). Full audit: `docs/export-modes-audit.md`. **Implemented 2026-12-08 (M9 complete).**

M2–M6 complete. M7 (MCP server) rejected (ADR-0004). M8 complete (all phases). **ADR-0007** (2026-08-02): skill distribution via symlinks — `scripts/install-skills.sh` (Linux/macOS) and `scripts/install-skills.ps1` (Windows junctions) created, `dcr-conversation` skill globally installed via symlink, `global_rules.md` deleted (project-specific awareness replaced by skill tier-1 description), ID confusion warning added to `dcr show/export --help`. 35 CLI tests passing.

**ADR-0007 amendment** (2026-08-02, same day): bug caught by conversation `marked-cotton` — the skill was discoverable globally but the `dcr` CLI was not on PATH outside the DCR repo, causing a `find /` panic from the model. Amendment extends the unit of distribution from "skill alone" to "skill + CLI companion". `install-skills.sh`/`.ps1` now have a second phase that creates a wrapper script in `~/.local/bin/dcr` (Linux/macOS) or `~/.local/bin/dcr.cmd` (Windows) that `exec`s the repo's venv binary — live edits preserved, `pipx` rejected (breaks live edits). SKILL.md updated with Étape 0 (verify `dcr` on PATH, fallback to absolute path, explicit "never `find /`" rule). End-to-end validated: `dcr search "test"` from `/tmp` works.

**ADR-0008** (2026-08-03): migration to XDG-convention skill paths — `~/.codeium/windsurf/skills/` (Cascade-era legacy) → `~/.config/devin/skills/` (Linux/macOS) / `%APPDATA%\devin\skills\` (Windows). Scripts updated with `cleanup_legacy_skill` / `Cleanup-Legacy-Skill` for automatic removal of stale installations at the old path. Aligns DCR with `devin-self-config` (which migrated via its ADR-0002). CLI wrapper at `~/.local/bin/dcr` unaffected.

## Milestones

| # | Milestone | Status | Notes |
|---|---|---|---|
| M1 | Project documentation & structure | Completed | 2026-07-24 — AGENTS.md, docs, progress.md, architecture, 3 ADRs, .devin/ config, pyproject.toml |
| M2 | Decryption module (`decrypt.py`) + tests | Completed | 2026-07-26 — 3 functions (decrypt_bytes, decrypt_file, decrypt_batch), 10 tests, validated on real .pb |
| M3 | Protobuf parser (`parser.py`) + tests | Completed | 2026-07-26 — wire-format parser, 4 dataclasses, text extraction, round grouping, 23 tests, validated on real .bin |
| M4 | SQLite FTS5 indexer (`indexer.py`) + tests | Completed | 2026-07-26 — 4 tables + 3 FTS5 + 9 triggers, enriched fields (project, branch, model, timestamps, title), sync() for incremental updates, 32 tests, validated on real .pb |
| M5 | Search engine (`search.py`) + tests | Completed | 2026-07-26 — FTS5 BM25 search, filters (project, date, source_table), snippets, auto-sync, search_conversations dedup, 24 tests |
| M6 | CLI interface (`dcr`) + tests | Completed | 2026-07-26 — 7 subcommands (sync, search, list, show, export, status, html), auto-sync, prefix resolution, numeric DB id, --project filter on list, 31 tests |
| M7 | MCP server (`server.py`) + tests | Rejected | CLI over MCP — voir ADR-0004. Coût token permanent pour usage occasionnel, 0/9 critères favorables au MCP |
| M8 | Devin Local integration (Phase 1A) + Cascade enrichment (Phase 1B, cancelled) + Enrichment (Phase 2) + Schema resilience (Phase 3) + @conversation skill (Phase 4) | **Completed** | 2026-07-31 — Phase 1A: `devin_local.py`, schéma unifié, sync() auto-dispatch, 53 tests. Phase 2: `tool_calls` table + FTS5, `--source-type`, `--full-tree`, thinking/tool_calls display, 14 tests. Phase 3: `dcr status` schema version, `check_devin_schema.py`, `test_schema_compat.py` (17 tests, CI tripwire), ADR-0006. Phase 4: `@conversation` skill (`dcr-conversation/SKILL.md`), `global_rules.md` update, 12 tests. **220 tests total**. Phase 1B **annulée**. **M8 complet.** |
| M9 | Export modes (ADR-0009) | **Completed** | 2026-12-08 — Four modes implemented: `dialogue` (default stdout), `audit` (detailed steps + last checkpoint only), `summary` (metadata/structure + last checkpoint only), `full` (default `-o`). Size warning on stderr for explicit `full` stdout exports over 100 main-chain steps. `--full-tree` honored by step-bearing modes; `summary` stays step-free. 9 targeted tests added; deterministic lane `357 passed, 16 skipped`. |
| — | `dcr serve` — serveur HTTP local (ADR-0010) | **Completed** | 2026-08-19 — Chantier `features/dcr-serve` mergé dans main. Phase 1 : serveur HTTP stdlib (`http.server`), commande `dcr serve` (--port/--host/--allow-network/--no-sync/--open), bouton Refresh avec sync + re-render sans reload, bind 127.0.0.1 par défaut. Phase 2 : panneau latéral (drawer) au clic sur une ligne, endpoint `/api/conversation/<id>/summary`, `Indexer.get_conversation_summary`, event delegation JS (survit au refresh), Échap/overlay ferme. Modules : `src/dcr/serve.py`, `src/dcr/html_render.py` (rendu partagé avec `cmd_html`). 267 tests (38 nouveaux : 19 test_serve + 6 test_indexer summary + 13 CLI serve). ADR-0010. |
| — | `dcr pack` / `dcr unpack` — transfert de conversations (ADR-0012) | **Completed** | 2026-09-05 — Transfert de conversations `devin_local` entre bases DCR via bundle SQLite compressé gzip (`.dcrpack`). `dcr pack` : sélection par id/uuid, `--project`, `--date-from`/`--date-to`, ou toutes les devin_local par défaut. `dcr unpack` : import avec `update` par défaut (idempotent), `--dry-run`. Colonne `imported=1` + exemption sync (`_sync_devin_local` skip l'archivage des importées). Remapping d'IDs (conversation_id, step_id, result_step_id). FTS5 reconstruit via triggers existants. Module : `src/dcr/pack.py`. 283 tests (14 nouveaux : test_pack). ADR-0012. |
| — | `dcr backup` / `dcr restore` — sauvegarde et restauration (ADR-0013) | **Completed** | 2026-09-05 — Sauvegarde consistante de la DB via `sqlite3.Connection.backup()` (API online backup de SQLite — gère le WAL mode, copie consistante même en cours d'utilisation). `dcr backup [-o file]` : nom par défaut timestampé `dcr.db.YYYYMMDD-HHMMSS`. `dcr restore <backup.db> [--force]` : valide la backup, safety check (refuse si DB courante a plus de conversations), écrase la DB + nettoie WAL/SHM. Test de bout en bout sur DB réelle (14 conversations, 381 steps, 212 tool_calls) : backup → restore dans copie → pack d'une conversation → unpack dans DB vide → vérification intégrité (counts identiques, contenu identique, FTS5 fonctionnel, exemption sync validée). 292 tests (9 nouveaux : backup/restore). ADR-0013. |
| — | Filtres de sessions Devin Local (`kind`/`origin`/`workspace_dirs`) | **Completed** | 2026-12-01 — Détection `session_kind` (self-tag superviseur prioritaire, puis Desktop, CLI, fallback ACP), capture `session_origin`, indexation multi-workspace. Filtres projet/kind/origin exposés en CLI et API/UI `dcr serve`. Réindexation backfill NULL kind/workspace. 309 tests collectés — 297 passés hors `real_*`, 12 désélectionnés, dont 17 tests `test_session_filters.py`. |
| — | Page conversation + statut run superviseur (`dcr serve`) | **Completed** | 2026-12-02 — `GET /conversation/<id>` (fil complet, `?full=1` arbre entier) + colonne Statut adossée aux `runs/*/run.json` du superviseur (`dcr/status.py`, correction pid-mort → `interrompu`). `--runs-dir` configurable. 14 nouveaux tests (8 status + 6 serve). |
| — | Pagination serveur + filtres contextuels (`dcr serve`) | **Completed** | 2026-12-03 — `Indexer.list_conversations_page` (`created_at DESC, id DESC`, rows+total), API `/api/conversations` paginée no-sync par défaut (`sync=1` explicite pour Refresh), options de filtres contextuelles calculées sur l'archive filtrée, état `page/project/kind/origin` dans l'URL, tri client explicitement limité à la page, bloc stats supprimé. `dcr html` non investi (dépréciation éventuelle à traiter séparément). ADR-0014. 14 nouveaux tests ciblés (7 indexer + 7 serve). |
| — | Séparation dev/prod (`DCR_DB_PATH` + `scripts/dcr-dev` + `integration.json`) | **Completed** | 2026-12-07 — `dcr` reste un projet de développement ; l'installation système appartient à l'intégrateur. `DCR_DB_PATH` implémenté (`--db` > env > défaut), warning stderr depuis un checkout, lanceur `scripts/dcr-dev` (`.dcr-dev/dcr.db`), `install-skills.{sh,ps1}` supprimés, fallback du skill retiré, `integration.json` ajouté. ADR-0015 supersède l'amendement CLI d'ADR-0007. 14 nouveaux tests (`test_dev_perimeter.py`). |

> Tests are integrated into each milestone (M2–M7), not a separate milestone.

## What's Done

- [x] Research: evaluated existing projects (windsurf-decrypt, lore, deja, RepoChatMCP, cursor-chat-history-mcp)
- [x] Research: confirmed no existing MCP server for Windsurf `.pb` search
- [x] Research: vibe coding project management best practices
- [x] Research: MCP server design guidelines (Python SDK, FastMCP)
- [x] Validated: decryption works on local `.pb` files (tested on `155522f6...`)
- [x] Validated: Markdown export produces complete conversation archives
- [x] Validated: `trajectory_search` content matches decrypted content
- [x] Created: `AGENTS.md` (root)
- [x] Created: `docs/index.md`
- [x] Created: `progress.md` (this file)
- [x] Created: `docs/architecture.md` — 6 modules, data flow, schemas, perfs
- [x] Created: `docs/decisions/` — 3 ADRs (Python+MCP, SQLite FTS5, reuse decrypt tools)
- [x] Created: `.devin/AGENTS.md` — Cascade config
- [x] Created: `.devin/skills/cascade-self-config/references/` — project-tooling.md, diagnostic-catalog.md
- [x] Created: `pyproject.toml` — dependencies, scripts
- [x] Created: `.gitignore` — artifacts, venv, DB
- [x] Git init + initial commit (e38f42d)
- [x] Auto-config: 3 rules (update-docs, definition-of-done, test-with-code)
- [x] Auto-config: 1 workflow (/end-session)
- [x] M2: `src/dcr/decrypt.py` — AES-256-GCM decryption (decrypt_bytes, decrypt_file, decrypt_batch)
- [x] M2: `tests/test_decrypt.py` — 10 tests (5 nominal, 5 error), all passing
- [x] M2: Validated on real .pb file (04a36d38... → 499KB plaintext)
- [x] M2: Dependencies installed (mcp, pydantic, pytest via `pip install -e ".[dev]"`)
- [x] M3: `src/dcr/parser.py` — wire-format parser (read_varint, iter_fields, parse_trajectory, parse_step, parse_checkpoint, group_rounds, extract_step_text)
- [x] M3: 4 dataclasses (TrajectoryInfo, StepInfo, CheckpointInfo, RoundInfo)
- [x] M3: `tests/test_parser.py` — 23 tests (synthetic + real data), all passing
- [x] M3: Validated on real .pb file (04a36d38... → 20 steps, 1 round, 2 checkpoints, variant distribution extracted)
- [x] M4: `src/dcr/indexer.py` — Indexer class with schema (4 tables + 3 FTS5 + 9 triggers), index_trajectory, index_file, index_directory (incremental), get_status, list_conversations, get_conversation
- [x] M4: `tests/test_indexer.py` — 24 tests (schema, CRUD, FTS5 search, incremental, real data), all passing
- [x] M4: Validated on real .pb files (index_file + index_directory with incremental skip)
- [x] Fields update: Added project_path, git_branch, model, created_at, updated_at to parser + indexer
- [x] Fields update: Added timestamp, model to StepInfo and steps table
- [x] Fields update: Title derivation from checkpoint user_intent first line (Windsurf pattern)
- [x] Fields update: Updated docs/architecture.md with new schema
- [x] Fields update: Re-indexed 50 conversations with enriched fields (titles, dates, projects, branches, models)
- [x] Sync: Added `sync()` method — detects new/modified/deleted .pb files, uses DEFAULT_CASCADE_DIR
- [x] Sync: 8 new tests (new, unchanged, modified, stale deletion, stale keep, new file detection, default dir, real data)
- [x] HTML overview: `conversations.html` generated at `~/.local/share/dcr/`
- [x] M5: `src/dcr/search.py` — SearchEngine class with FTS5 BM25 search across rounds/steps/checkpoints
- [x] M5: Filters: project (exact + prefix), date_from/date_to, source_table restriction
- [x] M5: Snippet extraction with >>> <<< markers, FTS5 query escaping
- [x] M5: search_conversations() — deduplicated one-per-conversation results
- [x] M5: Auto-sync before search (configurable via auto_sync param)
- [x] M5: `tests/test_search.py` — 24 tests (basic, filters, source table, dedup, auto-sync, escaping, real data)
- [x] M6: `src/dcr/cli.py` — argparse CLI with 7 subcommands (sync, search, list, show, export, status, html)
- [x] M6: Auto-sync before search/list/html (configurable via --no-sync)
- [x] M6: Cascade ID prefix resolution for show command
- [x] M6: HTML generation with sortable table
- [x] M6: Entry point `dcr` declared in pyproject.toml
- [x] M6: `tests/test_cli.py` — 31 tests (all subcommands, filters, prefix, numeric DB id, export, empty DB, real data)
- [x] M6 fix: `dcr list -p/--project` filter (exact + prefix match on project_path)
- [x] M6 fix: `dcr show/export` accept numeric DB id (resolves to cascade_id internally)
- [x] M6 fix: `Indexer.list_conversations(project=)` and `Indexer.get_conversation_by_db_id()` added
- [x] ADR-0007: `scripts/install-skills.sh` (Linux/macOS symlinks) + `scripts/install-skills.ps1` (Windows junctions)
- [x] ADR-0007: `dcr-conversation` skill globally installed via symlink at `~/.codeium/windsurf/skills/dcr-conversation/`
- [x] ADR-0007: `global_rules.md` deleted (project-specific awareness replaced by skill tier-1 description)
- [x] ADR-0007: ID confusion warning added to `dcr show --help` and `dcr export --help` (epilog)
- [x] ADR-0007: ADR-0004 "discovery layer = global Rule" superseded by "discovery layer = skill description tier-1"
- [x] ADR-0007 amendment: unit of distribution extended from "skill alone" to "skill + CLI companion" (bug caught by conversation `marked-cotton`)
- [x] ADR-0007 amendment: `install-skills.sh` second phase — wrapper `~/.local/bin/dcr` that `exec`s the repo venv binary (live edits preserved, `pipx` rejected)
- [x] ADR-0007 amendment: `install-skills.ps1` second phase — wrapper `~/.local/bin/dcr.cmd` (Windows)
- [x] ADR-0007 amendment: `dcr-conversation/SKILL.md` Étape 0 — verify `dcr` on PATH, fallback to absolute path, explicit "never `find /`" rule
- [x] ADR-0007 amendment: end-to-end validation extended — `dcr search "test"` from `/tmp` (not just `devin skills list`)

## What's In Progress

Nothing in progress. M9 export modes completed (2026-12-08) — see ADR-0009.

## What's Blocked

Nothing currently blocked.

## Évolutions futures (backlog)

Idées identifiées mais hors périmètre des chantiers en cours. Inscrites ici
pour mémoire — à prioriser dans une session dédiée si le besoin se manifeste.

- **Multi-sélection + export depuis `dcr serve`** : amélioration de l'UI web
  (`dcr serve`, ADR-0010) avec checkboxes dans le tableau, bouton "Pack
  selected", pour exporter directement depuis le navigateur sans connaître les
  ids. Complète `dcr pack` (ADR-0012) côté UI.
- **Suppression de conversations** : commande `dcr delete <id>` (ou via
  `dcr serve` multi-sélection) pour effacer des conversations de la base. La
  philosophie actuelle est "archive permanente, jamais de delete" (AGENTS.md) —
  à revisiter si le besoin de nettoyage se manifeste.
- **`--on-conflict skip|fail` pour `dcr unpack`** : si des cas de conflit réels
  apparaissent (même compte Devin sur deux machines avec sessions répliquées).
  ADR-0012 couvre le cas par `update` (idempotent) ; les modes `skip`/`fail`
  sont en réserve.

## TODO (out of session)

- [ ] **`PRAGMA user_version` pour versionnage du schéma** : remplacer le système actuel (exécution aveugle de tous les `MIGRATION_SQL` à chaque `init_schema`) par `PRAGMA user_version` (natif SQLite, zéro dépendance). Stocker un entier version dans la DB, ne jouer que les migrations dont le numéro > version actuelle. Permet aussi de comparer la version d'un bundle `.dcrpack` (ADR-0012) avec la base cible. Léger, dans l'esprit du projet (stdlib, pas de Alembic).
- [x] **Windows empirical test** (ADR-0007): ✅ validé 2026-09-05 — `install-skills.ps1` exécuté sur Windows 11, junction créée dans `%APPDATA%\devin\skills\dcr-conversation`, skill détecté par Devin (visible dans `available_skills`), wrapper `dcr.cmd` fonctionnel depuis n'importe quel répertoire. Node.js `fs.realpath` suit bien les junctions.

## M8 — Devin Local Integration (planned)

**Decision**: ADR-0005 (revised 2026-07-31 after verifying real `sessions.db`) — unified schema with `source_type` discriminator + full-tree indexing. See `docs/decisions/0005-unified-schema-devin-local.md` for full rationale.

> **Schema reality check** (verified 2026-07-31 against `~/.local/share/devin/cli/sessions.db`):
> 102 sessions, 6056 `message_nodes`. `message_nodes` has NO SQL columns `role`/`content`/`thinking`/`tool_calls` — those are keys inside the `chat_message` JSON string. `sessions.metadata` has `total_credit_cost`/`total_acu_cost` (NOT `token_input/output/cached`). `agent_mode` values: `normal`/`accept-edits`/`bypass`/`''`. `node_id` is NOT chronological (3705 inversions on 466 nodes) — order by `created_at`. 62 % of nodes are off main chain (lateral branches: regenerations, edited prompts).

### Phase 1A: Devin Local MVP — full-tree indexing (priority)

Small, self-contained. Does NOT touch the Cascade parser — zero risk to the 124 existing tests. `thinking`/`tool_calls` captured for free from `chat_message` JSON keys.

| Task | Module | Status |
|---|---|---|
| 1A.1 | `devin_local.py` (new) — SQLite reader: `sessions.db` → `TrajectoryInfo`. Full-tree (all nodes), `json.loads(chat_message)`, `on_main_chain` via tip→root walk, compaction → `checkpoints` | Done |
| 1A.2 | `indexer.py` — schema migration: `source_type`, `agent_mode`, `credit_cost`, `acu_cost` (conversations) + `role`, `thinking`, `tool_calls_json`, `tool_call_id`, `node_id`, `parent_node_id`, `on_main_chain` (steps). Idempotent `ALTER TABLE` | Done |
| 1A.3 | `indexer.py` — `sync()` auto-dispatch to `_sync_cascade()` + `_sync_devin_local()` | Done |
| 1A.4 | `indexer.py` — `_sync_devin_local()`: incremental on `last_activity_at`, archive deleted, `mode=ro` | Done |
| 1A.5 | `cli.py` — `dcr status` shows both sources, `dcr list` shows `source_type` | Done |
| 1A.6 | `tests/` — `test_devin_local.py` (32 tests), `test_indexer_devin_local.py` (21 tests) — full-tree, compaction, main-chain flag, incremental, archive, schema migration, FTS5 search | Done |
| 1A.7 | `docs/` — ADR-0005 + architecture.md + progress.md + index.md | Done |

### Phase 1B: Cascade parser enrichment (CANCELLED 2026-07-31)

**Annulé** — Cascade va être abandonné dans Devin Desktop, Devin Local sera bientôt la seule source. Enrichir le parser Cascade n'a pas d'intérêt : les conversations existantes restent recherchables (texte déjà indexé), et le diagnostic `cascade-self-config` porte désormais sur Devin Local (où thinking/tool_calls sont déjà capturés gratuitement en Phase 1A). Le code Cascade (`decrypt.py`, `parser.py`, `_sync_cascade`) reste en place pour l'archive — il n'est juste plus enrichi.

| Task | Module | Status |
|---|---|---|
| 1B.1 | `parser.py` — enrich Cascade extraction: thinking (field 3), tool_calls (field 7), command (field 23), result (field 24) | Cancelled |
| 1B.2 | `cli.py` — add `dcr sync --force` flag (does not exist yet) to bypass mtime+size incremental skip | Cancelled |
| 1B.3 | `tests/` — parser enrichment tests + `--force` flag tests | Cancelled |

### Phase 2: Enrichment — exploit structured data (completed 2026-07-31)

| Task | Status |
|---|---|
| 2.1 Dedicated `tool_calls` table + FTS5 (join `chat_message.tool_calls` + tool-role nodes via `tool_call_id`) | Done |
| 2.2 `dcr export` renders thinking in collapsible `<details>` + tool calls with arguments | Done |
| 2.3 `dcr search --source-type cascade\|devin_local` filter + `dcr list --source-type` filter | Done |
| 2.4 `dcr show` displays tool calls summary + thinking/tool_calls enrichment flags (`{T}`, `{C}`) | Done |
| 2.5 `dcr show --full-tree` + `dcr export --full-tree`: render lateral branches (`on_main_chain=0`), default = main chain only | Done |

### Phase 3: Resilience — track Devin Local evolution (completed 2026-07-31)

| Task | Status |
|---|---|
| 3.1 `dcr status` displays detected vs supported schema version (✓/⚠) | Done |
| 3.2 `scripts/check_devin_schema.py` — standalone checker (tables, columns, JSON keys, exit 0/1/2, --json) | Done |
| 3.3 `tests/test_schema_compat.py` — 17 tests, CI tripwire `test_real_schema_version_matches_known` | Done |
| 3.4 ADR-0006: compatibility strategy (additive = bump constant, breaking = update code) | Done |

### Phase 4: `@conversation` skill (completed 2026-07-31)

| Task | Status |
|---|---|
| 4.1 `.devin/skills/dcr-conversation/SKILL.md` — procédure de retrieval + injection (4 étapes, exemples, commandes, limites) | Done |
| 4.2 `global_rules.md` — référence au skill + filtres Phase 2 (`--source-type`, `--full-tree`, `-s tool_calls`) | Done |
| 4.3 `tests/test_skill_conversation.py` — 12 tests de cohérence documentation (frontmatter, commandes, filtres, exemples) | Done |

## AI Handoff Notes

If you're picking up this project in a new session:

1. Read `AGENTS.md` first for project overview
2. Read this file (`progress.md`) for current state
3. Read `docs/architecture.md` for technical design
4. Check `docs/decisions/` for rationale on design choices
5. The `.venv` has all dependencies installed (`pip install -e ".[dev]"` — mcp, cryptography, protobuf, pydantic, pytest)
6. `src/dcr/decrypt.py` is done — use `from dcr.decrypt import decrypt_file` to decrypt .pb files
7. `src/dcr/parser.py` is done — use `from dcr.parser import parse, parse_file` to parse decrypted protobuf
8. `src/dcr/indexer.py` is done — use `from dcr.indexer import Indexer` to store/search conversations in SQLite. `sync()` auto-detects **both** sources (Cascade `.pb` + Devin Local `sessions.db`) and **archives** (never deletes) conversations whose source disappeared.
9. A test conversation is already decrypted at `artifacts/decrypted/155522f6.bin`
10. Markdown export is at `artifacts/markdown/155522f6/` (31 rounds, 697 steps)
11. `/tmp/windsurf-decrypt/` is gone (ephemeral) — reference code is in git history and in `src/dcr/`
12. Source repo for reference: https://github.com/dayearleo/windsurf-local-user-data-decryption (MIT)
13. DB location: `~/.local/share/dcr/dcr.db` — 216 conversations (112 cascade + 104 devin_local), 25917 steps, 1141 rounds, 3075 checkpoints
14. HTML overview: `~/.local/share/dcr/conversations.html`
15. **M8 Phase 1A completed** — `devin_local.py` reader (full-tree, `on_main_chain`, compaction checkpoints), unified schema (`source_type` + tree columns), `sync()` auto-dispatch, CLI per-source display. See M8 section above and `docs/decisions/0005-unified-schema-devin-local.md`.
16. Deterministic test lane: 357 passed, 16 skipped (2026-12-08), including M9 export-mode coverage in `tests/test_cli.py`
17. CLI usage: `dcr sync`, `dcr search <query>`, `dcr list [-p <project>]`, `dcr show <id_or_uuid>`, `dcr export <id_or_uuid> [--mode dialogue|audit|summary|full] [-o file]`, `dcr status`, `dcr html`, **`dcr serve [--port 8765] [--host 127.0.0.1] [--allow-network] [--no-sync] [--open]`** (serveur HTTP local — ADR-0010), **`dcr pack [<ids...>] [-o file] [--project <path>] [--date-from --date-to]`** + **`dcr unpack <bundle.dcrpack> [--dry-run]`** (transfert — ADR-0012), **`dcr backup [-o file]`** + **`dcr restore <backup.db> [--force]`** (sauvegarde/restauration — ADR-0013)
18. **Devin Local source**: `~/.local/share/devin/cli/sessions.db` — SQLite plaintext, 877 sessions, schema version 21 (refinery migrations — v17 `subagent_heads`, v18 `tool_call_state.source_node_ids`, v19 `message_search` FTS5 interne, v20 `live_row_times`, v21 `session_window_tools`; toutes additives, aucune lue par dcr). No encryption. Opened in `mode=ro`. Full-tree indexing (all nodes incl. lateral branches), `on_main_chain` via tip→root walk, `thinking`/`tool_calls` captured from `chat_message` JSON. **Angle mort connu** : les skills invoqués par slash (injectés dans le prompt) ne laissent aucune trace dans `sessions.db` — seuls les skills invoqués par le modèle sont visibles (`tool_calls` `name="skill"`). Voir `docs/architecture.md` § devin_local.py.
19. **Cascade source**: `~/.codeium/windsurf/cascade/*.pb` — encrypted protobuf, last file 2026-07-29. Parser currently discards thinking (field 3) and tool_calls (field 7) — **enrichissement annulé (Phase 1B)**, Cascade va être abandonné. Le code reste pour l'archive.
20. **Next steps**: **M8 and M9 are complete.** No pending phases. Possible future work: CI integration of `check_devin_schema.py` (nightly), performance optimization for large archives, and the undecided `show`/`export` fusion mentioned as a non-committed future direction in ADR-0009.

## Bug History

| # | Date | Description | Fix | File |
|---|---|---|---|---|
| B1 | 2026-07-26 | HTML overview: sorting by date columns didn't work (`parseFloat("2026-07-25")` returned `2026`, all dates sorted equally) | Added `data-sort` attribute with raw Unix timestamp on date `<td>` elements; JS sort logic checks `data-sort` first | `src/dcr/cli.py` |
| B2 | 2026-07-26 | **Perte de données** : `sync()` supprimait les conversations dont le .pb n'existait plus sur le disque (`remove_stale=True` par défaut). L'auto-sync avant chaque recherche déclenchait cette suppression. | Ajout colonnes `archived` + `archived_at` au schéma. `sync()` fait maintenant un `UPDATE archived=1` au lieu de `DELETE`. Le paramètre `remove_stale` est déprécié (ignoré). Migration automatique des BDD existantes via `ALTER TABLE`. | `src/dcr/indexer.py` |
| B3 | 2026-07-26 | **Migration cassée** : `CREATE INDEX idx_conversations_archived ON conversations(archived)` dans `SCHEMA_SQL` s'exécutait avant les `ALTER TABLE` de `MIGRATION_SQL`, échouant sur les DB existantes sans la colonne `archived`. | Déplacé la création de l'index `idx_conversations_archived` de `SCHEMA_SQL` vers `MIGRATION_SQL` (après les `ALTER TABLE`). | `src/dcr/indexer.py` |
| B4 | 2026-07-26 | **IDs numériques non stables** : `index_trajectory` utilisait `DELETE` + `INSERT` pour l'upsert, ce qui changeait l'ID autoincrement à chaque re-index. Conséquence : `dcr show 145` échouait après un sync car l'ID devenait 147. Cascade tentait alors `trajectory_search` avec l'ID numérique (qui attend un UUID) → échec. | Remplacé `DELETE` + `INSERT` par `SELECT` + `UPDATE` (préserve l'ID) ou `INSERT` (si nouveau). Les lignes enfants (rounds, steps, checkpoints) sont supprimées et ré-insérées manuellement. Test de régression `test_index_trajectory_id_stable_across_reindex` ajouté. | `src/dcr/indexer.py` |
| B5 | 2026-08-09 | **Pending questions invisibles** : `ask_user_question` en cours (pas encore répondue) n'apparaissait pas dans `dcr show` par défaut. Cause : Devin Local crée deux nodes jumeaux — le node sans résultat va sur branche latérale (`on_main_chain=0`), le node avec résultat va sur main chain. Le filtre main-chain du `show` masque donc les questions en cours, qui sont précisément les plus importantes à voir (l'agent attend l'utilisateur). 4 conversations affectées dans l'archive. | Deux fixes dans `cli.py` : (1) section dédiée "Pending questions" dans `dcr show` qui scanne **tous** les steps (main + branches) via `tool_calls` pour les `ask_user_question` sans `result_text` ; (2) quick fix inline — les steps latéraux avec question pending sont inclus dans la liste des steps même sans `--full-tree`. 10 tests ajoutés (unitaires + intégration). | `src/dcr/cli.py` |
| B6 | 2026-08-18 | **Pending questions invisibles dans `dcr export`** : même root cause que B5, mais dans `cmd_export`. Le filtre `exported_steps` (lignes 602-603) exclait toutes les branches latérales sans exception pour les questions pending, contrairement à `cmd_show` qui avait l'exception `pending_step_ids`. Conséquence : `dcr export <ID>` (modes `dialogue` et `full`) ne montrait jamais les `ask_user_question` en cours, tandis que `dcr show <ID>` les affichait correctement. Détecté par la conversation 393 où l'agent a fait 4 `dcr export 394` successifs sans trouver la question que `show` affichait. | Porté l'exception `pending_step_ids` de `cmd_show` vers `cmd_export` (filtre `exported_steps`), et ajouté une section "Pending questions" à la fin de l'export (après `_export_dialogue`/`_export_full`). 3 tests ajoutés (`test_cli_export_pending_question_section`, `test_cli_export_pending_question_step_included`, `test_cli_export_no_pending_section_when_answered`). | `src/dcr/cli.py` |
| B7 | 2026-09-05 | **Chemins hardcodés Linux** : `DEFAULT_DEVIN_LOCAL_DB` (`~/.local/share/devin/cli/sessions.db`) et `DEFAULT_DB_PATH` (`~/.local/share/dcr/dcr.db`) utilisent `Path.home()` qui sous Windows donne `C:\Users\...\.local\share\...` — Devin Desktop stocke `sessions.db` dans `%APPDATA%\devin\cli\`, pas dans `~/.local/share/`. Conséquence : `dcr sync` trouvait 0 conversation sous Windows. | Rendu plateforme-aware via `sys.platform == "win32"` : `DEFAULT_DEVIN_LOCAL_DB` → `%APPDATA%\devin\cli\sessions.db`, `DEFAULT_DB_PATH` → `%LOCALAPPDATA%\dcr\dcr.db`. Imports `os`/`sys` ajoutés. | `src/dcr/devin_local.py`, `src/dcr/indexer.py` |
| B8 | 2026-09-05 | **Encodage console Windows** : `dcr status` crash avec `UnicodeEncodeError: 'charmap' codec can't encode character '\u2713'` — la console Windows utilise cp1252 par défaut, qui ne supporte pas `✓` (U+2713), `⚠` (U+26A0), `—` (U+2014) utilisés dans le CLI. | Forçage de l'UTF-8 sur `sys.stdout`/`sys.stderr` au démarrage de `main()` via `stream.reconfigure(encoding="utf-8")` (Windows uniquement, guard `sys.platform == "win32"`). | `src/dcr/cli.py` |
| B9 | 2026-09-05 | **`install-skills.ps1` illisible** : PowerShell 5.x lit les fichiers sans BOM en cp1252 par défaut, corrompant les `—` (em dash) dans le script → erreurs de parsing (`Jeton inattendu`). | BOM UTF-8 ajouté au fichier (`\xEF\xBB\xBF` en tête). | `scripts/install-skills.ps1` |
| B10 | 2026-12-01 | **Perte de données à la synchro incrémentale Devin Local** : `_sync_devin_local` ne ré-indexait que si `sessions.last_activity_at` augmentait. Or `last_activity_at` n'est PAS bumpé par toutes les écritures `message_nodes` (compaction, réécriture de forêt, insertions système rétroactives). Constat sur la vraie base : 47 sessions avec des nœuds plus récents que `updated_at` indexé mais `last_activity_at` inchangé → jamais re-syncées ; 22 sessions avec écart de comptage, dont `right-marquis` avec **1396 nœuds manquants** (batch `system` inséré ~8 jours après `last_activity_at`). Granularité secondes → les appends dans la même seconde étaient aussi invisibles. | Critère incrémental à trois signaux dans `_sync_devin_local` : `last_activity_at > updated_at` (changements titre/métadonnées) **OU** `MAX(message_nodes.created_at) > updated_at` **OU** `COUNT(message_nodes) != step_count` indexé (un `GROUP BY session_id` par sync). `KNOWN_SCHEMA_VERSION` bumpé 16 → 21 (migrations v17–v21 additives, aucune colonne lue impactée). Test de régression `test_sync_devin_local_detects_nodes_without_activity_bump`. | `src/dcr/indexer.py`, `src/dcr/devin_local.py`, `tests/test_indexer_devin_local.py` |
| B11 | 2026-12-01 | **Réindexation perpétuelle** (régression introduite par le fix B10) : le critère comparait `MAX(message_nodes.created_at)` à `conversations.updated_at`, qui ne fait que refléter `last_activity_at` — faux pour les sessions dont les nœuds dépassent `last_activity_at`. Résultat : les ~47 sessions concernées étaient réindexées à **chaque** sync/page load de `dcr serve` (des minutes de CPU, ~27 GB écrits, `dcr.db` passé de 3.4 à 4.7 GB). | Watermark corrigé : comparaison à `MAX(steps.timestamp)` — le `created_at` max réellement indexé (requête `LEFT JOIN steps ... GROUP BY`). Test de non-régression `test_sync_devin_local_stable_after_node_beyond_activity`. | `src/dcr/indexer.py`, `tests/test_indexer_devin_local.py` |
