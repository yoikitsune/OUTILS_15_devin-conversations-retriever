# ADR-0009: Export Modes Based on Usage Audit

> Status: Accepted (implemented 2026-12-08)
> Date: 2026-08-09

## Context

`dcr export` produces a single full markdown export of a conversation — all steps (thinking, content, tool calls), all checkpoints (session_summary, code_change_summary, memory_summary, edited_files), all rounds. This export can reach 1.5–2.9 MB for large conversations (see `docs/export-modes-audit.md`).

An audit of 24 conversations that used `dcr` reveals that **88% of exports are filtered by the agent** with shell pipes (`head`, `sed -n`, `grep`, `wc`) after the fact. The agent never injects a full export into its context for conversations over ~100 steps. Instead, it either:

1. Pipes through `head -N` to get only the beginning (118 occurrences)
2. Paginates with `sed -n 'X,Yp'` to read sections (66 occurrences)
3. Greps for `role=user` or specific step numbers (10+ occurrences)
4. Writes to a file with `-o` or `>` then greps/awks the file (22+ occurrences)
5. Measures with `wc` before deciding what to read (33 occurrences)

The two most active conversations (361 with 89 exports, 371 with 63 exports) account for **60% of all export calls** — all manual pagination of the same conversation with `sed -n`.

The root cause is twofold:

1. **`session_summary` in checkpoints** represents 70–90% of export size. Despite its name, this field is not a summary — it's a full context snapshot at that point, growing O(N²) with conversation length.
2. **No granularity control** — `dcr export` has only `--full-tree` (include lateral branches) and `--no-sync`. There is no way to select what content to include.

The user explicitly requested this in conversation 357 (step 90):
> "tu ne devrais recuperer autre chose que mes prompts et les reponses de l'agent pas toute l'utilisation des outils, c'est prevu par dcr non ?"

The agent responded: "Pas d'option native pour filtrer" and resorted to `awk` to exclude `<details>` blocks.

Full audit data: [`docs/export-modes-audit.md`](../export-modes-audit.md)

## Decision

**Introduce four export modes via a `--mode` flag. The default changes from `full` to `dialogue` for stdout; `full` remains available and is the default for `-o` (file output).**

### The four modes

| Mode | Flag | Content | Target use case |
|------|------|---------|-----------------|
| `dialogue` | `--mode dialogue` (default for stdout) | `user_input` + `planner_response` steps, content text only — no thinking, no tool calls, no checkpoints | Patterns 1, 2, 4: resume work, compare conversations, retrieve context |
| `audit` | `--mode audit` | All steps with thinking + tool calls + tool call results, but **no `session_summary`** — only the last checkpoint's summaries | Pattern 3: analyze/audit a conversation's procedure |
| `summary` | `--mode summary` | Metadata header + structure (step count, round count, checkpoint count) + last checkpoint only (session_summary, code_change_summary, memory_summary, edited_files) | Pattern 5: meta-analysis, explain the tool, quick overview |
| `full` | `--mode full` (default for `-o`) | Everything, as currently implemented | Rare: small conversations, or export-to-file for external processing |

### Default behavior

- **`dcr export <ID>`** (stdout, no `-o`) → defaults to `--mode dialogue`
- **`dcr export <ID> -o file.md`** → defaults to `--mode full`
- **`dcr export <ID> --mode audit`** → explicit mode, works with or without `-o`

This reflects the observed usage: stdout exports are injected into agent context (need to be compact), file exports are post-processed externally (need to be complete).

### Size warning

When exporting to stdout in `full` mode on a conversation with > 100 main-chain steps, print a warning to stderr:

```
Warning: full export is 1.5 MB (32404 lines). Consider --mode dialogue or -o file.
```

### What is excluded in each mode

| Content | dialogue | audit | summary | full |
|---------|----------|-------|---------|------|
| Step content text (user_input, planner_response) | Yes | Yes | No | Yes |
| Thinking blocks | No | Yes | No | Yes |
| Tool calls (name + arguments) | No | Yes | No | Yes |
| Tool call results | No | Yes | No | Yes |
| Run command / command result steps | No | Yes | No | Yes |
| Checkpoint session_summary | No | No (last only) | Last only | Yes |
| Checkpoint code_change_summary | No | No (last only) | Last only | Yes |
| Checkpoint memory_summary | No | No (last only) | Last only | Yes |
| Checkpoint edited_files | No | No (last only) | Last only | Yes |
| Metadata header | Yes | Yes | Yes | Yes |
| Round prompts | Yes | Yes | No | Yes |
| Lateral branches (--full-tree) | Optional | Optional | No | Optional |

### Backward compatibility

- `--full-tree` continues to work as a flag, applicable to `dialogue` and `audit` modes (not `summary`)
- Existing scripts using `dcr export <ID>` without `--mode` will get `dialogue` instead of `full` — this is a **breaking change** for stdout usage, but matches what agents already do (88% filter to dialogue-level content anyway)
- `dcr export <ID> -o file.md` without `--mode` continues to produce `full` — no breaking change for file usage

## Consequences

- **Positives**:
  - Eliminates 88% of post-hoc shell filtering — the agent gets the right content directly
  - Eliminates the pagination friction (60% of exports) — `audit` mode removes the O(N²) session_summary bloat
  - Responds to explicit user request (conv 357) for a dialogue-only view
  - `full` mode preserved for file export — no loss of capability
  - Size warning prevents accidental context overflow

- **Breaking**:
  - `dcr export <ID>` to stdout now produces `dialogue` instead of `full`. Scripts relying on full stdout output must add `--mode full`
  - The `dcr-conversation` skill must be updated to document the modes and recommend the appropriate one per use case

- **Necessary**:
  - `cmd_export` in `cli.py` must be refactored to support mode-based content selection
  - Tests must cover all four modes
  - SKILL.md for `dcr-conversation` must be updated with mode guidance

## Evidence

- **Full audit**: [`docs/export-modes-audit.md`](../export-modes-audit.md) — 24 conversations analyzed, 5 usage patterns identified, friction quantified
- **User testimony**: conversation 357, step 90 — explicit request for dialogue-only export
- **Agent testimony**: conversation 371, steps 121/123 — "overflow" and missing steps due to export size
- **Size analysis**: conversation 331 — 1.6 MB export, 70% from session_summary; conversation 344 — 2.9 MB export, 90% from session_summary

## Implementation phasing

This ADR was implemented incrementally:

1. **Phase 1 (implemented)**: `dialogue` mode — the most urgent fix, addressing 88% of the friction. Default for stdout. `full` remains the behavior when `--mode` is not specified and output is to `-o` file.
2. **Phase 2 (implemented 2026-12-08)**: `audit` and `summary` modes. `audit` renders the selected detailed steps (including thinking, tool calls, and tool-result steps) but only the last checkpoint; `summary` renders metadata, structure, and the last checkpoint only, without steps/rounds or lateral branches.
3. **Phase 3 (implemented 2026-12-08)**: size warning for explicit `full` exports to stdout when the conversation has more than 100 main-chain steps. The warning is stderr-only and is not emitted for `-o` file exports.

Implementation note (2026-12-08): `summary` is intentionally strict — the pending-questions section used by step-bearing modes is omitted because the mode is limited to metadata, structure, and the last checkpoint.

## Future direction: `show`/`export` fusion

Once all export modes are implemented, `dcr show` becomes largely redundant. The distinction today is "terminal preview with `--steps N`" vs "full markdown export", but the agent uses both the same way — injecting text into context. With modes, the real axis becomes "what level of detail" not "terminal vs file".

Future plan (not yet decided — requires a global dcr usage audit):
- `show` could be deprecated or merged into `export` with a `--limit N` flag
- `export --mode summary --limit 20` would replace `show --steps 20`
- A global audit of all dcr commands (not just export) would inform the final decision

This is tracked as a future direction, not a commitment. The global usage audit should cover all commands (`search`, `list`, `show`, `export`, `status`, `html`, `sync`) to identify other redundancies and granularity gaps.

## Relations

- **Builds on**: M6 (CLI interface), M8 Phase 2 (thinking/tool_calls display)
- **Does not amend**: any prior ADR — this is a new feature
- **Requires update to**: `dcr-conversation` SKILL.md (mode guidance for the `@conversation` skill)
- **Future**: may lead to `show`/`export` fusion (requires separate ADR)
