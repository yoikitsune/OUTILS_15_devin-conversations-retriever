"""CLI interface for Devin Conversations Retriever (dcr).

Subcommands:
  sync     — Sync database with cascade .pb files
  search   — Full-text search conversations
  list     — List indexed conversations
  show     — Show a specific conversation
  export   — Export a conversation as structured markdown
  status   — Show database status
  html     — Generate HTML overview
"""

from __future__ import annotations

import argparse
import datetime
import html as html_mod
import sys
import time
from datetime import datetime as dt
from pathlib import Path
from typing import Any, Sequence

from dcr.indexer import Indexer, resolve_db_path
from dcr.parser import (
    VARIANT_USER_INPUT,
    VARIANT_PLANNER_RESPONSE,
    VARIANT_RUN_COMMAND,
    VARIANT_CHECKPOINT,
    VARIANT_COMMAND_RESULT,
)
from dcr.search import SearchEngine


_VARIANT_LABELS: dict[int, str] = {
    VARIANT_USER_INPUT: "user_input",
    VARIANT_PLANNER_RESPONSE: "planner_response",
    VARIANT_RUN_COMMAND: "run_command",
    VARIANT_CHECKPOINT: "checkpoint",
    VARIANT_COMMAND_RESULT: "command_result",
}


def _parse_date(s: str) -> float:
    """Parse a date string (YYYY-MM-DD or YYYY-MM-DD HH:MM) to Unix timestamp."""
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d", "%Y-%m-%dT%H:%M", "%Y-%m-%dT%H:%M:%S"):
        try:
            return dt.strptime(s, fmt).timestamp()
        except ValueError:
            continue
    raise argparse.ArgumentTypeError(f"Invalid date format: '{s}'. Use YYYY-MM-DD or YYYY-MM-DD HH:MM")


# --- Helpers ---


def _fmt_ts(ts: float | None) -> str:
    """Format a Unix timestamp as YYYY-MM-DD HH:MM."""
    if ts is None:
        return "—"
    return datetime.datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M")


def _truncate(text: str, max_len: int = 60) -> str:
    """Truncate text with ellipsis."""
    text = text.replace("\n", " ").strip()
    if len(text) <= max_len:
        return text
    return text[: max_len - 3] + "..."


def _strip_ansi(text: str) -> str:
    """Remove ANSI escape sequences for clean output."""
    import re
    return re.sub(r"\x1b\[[0-9;]*m", "", text)


def _extract_ask_user_questions(tool_calls_json: str | None) -> list[dict[str, Any]]:
    """Extract ask_user_question questions from a step's tool_calls_json.

    Returns a list of dicts with keys: ``question``, ``header``, ``options``
    (list of label strings). Returns empty list if no ask_user_question found.
    """
    if not tool_calls_json:
        return []
    import json as _json
    try:
        calls = _json.loads(tool_calls_json)
    except (ValueError, TypeError):
        return []
    if not isinstance(calls, list):
        return []
    questions: list[dict[str, Any]] = []
    for call in calls:
        if not isinstance(call, dict):
            continue
        if call.get("name") != "ask_user_question":
            continue
        args = call.get("arguments") or {}
        for q in args.get("questions") or []:
            if not isinstance(q, dict):
                continue
            opts = [o.get("label", "?") for o in (q.get("options") or []) if isinstance(o, dict)]
            questions.append({
                "question": q.get("question") or "",
                "header": q.get("header") or "",
                "options": opts,
            })
    return questions


def _extract_pending_questions(conv: dict[str, Any]) -> list[dict[str, Any]]:
    """Extract ask_user_question calls that have no result yet (pending).

    Scans ALL steps (main chain + lateral branches) via ``conv["tool_calls"]``,
    cross-referenced with ``conv["steps"]`` to recover step_index and
    on_main_chain. A question is "pending" when its ``result_text`` is empty
    or indicates rejection/cancellation.

    Returns a list of dicts with keys: ``step_index``, ``on_main_chain``,
    ``questions`` (list from :func:`_extract_ask_user_questions`).
    """
    steps_by_id: dict[int, dict[str, Any]] = {}
    for s in conv.get("steps") or []:
        sid = s.get("id")
        if sid is not None:
            steps_by_id[sid] = s
    pending: list[dict[str, Any]] = []
    for tc in conv.get("tool_calls") or []:
        if tc.get("tool_name") != "ask_user_question":
            continue
        result = (tc.get("result_text") or "").strip()
        # Pending = no result at all. Rejections ("Tool execution was
        # rejected", "User canceled") are NOT pending — the user explicitly
        # declined, so the agent is no longer waiting.
        if result:
            continue
        step = steps_by_id.get(tc.get("step_id"))
        if step is None:
            continue
        questions = _extract_ask_user_questions(step.get("tool_calls_json"))
        if not questions:
            # Fallback: parse arguments_json from the tool_calls row.
            import json as _json
            try:
                args = _json.loads(tc.get("arguments_json") or "{}")
            except (ValueError, TypeError):
                args = {}
            questions = []
            for q in args.get("questions") or []:
                if not isinstance(q, dict):
                    continue
                opts = [o.get("label", "?") for o in (q.get("options") or []) if isinstance(o, dict)]
                questions.append({
                    "question": q.get("question") or "",
                    "header": q.get("header") or "",
                    "options": opts,
                })
        if not questions:
            continue
        pending.append({
            "step_index": step.get("step_index"),
            "on_main_chain": step.get("on_main_chain"),
            "questions": questions,
        })
    pending.sort(key=lambda p: p["step_index"] or 0)
    return pending


# --- Subcommands ---


def _step_has_answered_question(step: dict[str, Any], tool_calls: list[dict[str, Any]]) -> bool:
    """Check if a step's ask_user_question tool call has a non-pending result.

    Used to decide whether a lateral-branch step holding an ask_user_question
    should be surfaced in the default main-chain view. If the question has been
    answered (result_text present and not a rejection), the main-chain twin
    already shows it and the lateral branch can stay hidden.
    """
    sid = step.get("id")
    if sid is None:
        return False
    for tc in tool_calls:
        if tc.get("step_id") != sid:
            continue
        if tc.get("tool_name") != "ask_user_question":
            continue
        result = (tc.get("result_text") or "").strip()
        # Any non-empty result (answer OR rejection) means the question was
        # processed — the main-chain twin exists and the lateral branch can
        # stay hidden. Only truly empty results (pending) need surfacing.
        if result:
            return True
    return False


def _auto_sync(idx: Indexer) -> None:
    """Synchronize the index with stderr visibility.

    Read commands auto-sync implicitly; a full sync on a fresh database can
    take minutes and write gigabytes. Silence was the trap — nothing explained
    why the command was blocking.
    """
    print("syncing index… (--no-sync to skip)", file=sys.stderr)
    started = time.time()
    result = idx.sync()
    elapsed = time.time() - started
    n = result.get("new", 0)
    u = result.get("updated", 0)
    a = result.get("archived", 0)
    if n or u or a or elapsed > 2:
        print(
            f"sync: +{n} new, {u} updated, {a} archived ({elapsed:.1f} s)",
            file=sys.stderr,
        )


def cmd_sync(args: argparse.Namespace) -> int:
    """Sync database with Cascade .pb files and Devin Local sessions.db."""
    idx = Indexer(db_path=args.db_path)
    result = idx.sync(recent=args.recent)
    idx.close()

    print(f"Sync complete:")
    print(f"  New:       {result['new']}")
    print(f"  Updated:   {result['updated']}")
    print(f"  Unchanged: {result['unchanged']}")
    print(f"  Archived:  {result['archived']}")
    # Per-source breakdown (ADR-0005).
    sources = result.get("sources") or {}
    if sources:
        parts = []
        for src in ("cascade", "devin_local"):
            s = sources.get(src, {})
            n = s.get("new", 0)
            u = s.get("updated", 0)
            if n or u:
                parts.append(f"{src}: +{n} new, {u} updated")
        if parts:
            print(f"  Sources:   {'; '.join(parts)}")
    if result["failed"]:
        print(f"  Failed:    {result['failed']}")
        for err in result["errors"][:10]:
            print(f"    {err}")
        if len(result["errors"]) > 10:
            print(f"    ... and {len(result['errors']) - 10} more")
    return 0 if result["failed"] == 0 else 1


def cmd_search(args: argparse.Namespace) -> int:
    """Full-text search conversations."""
    if not args.no_sync:
        print("syncing index… (--no-sync to skip)", file=sys.stderr)
    engine = SearchEngine(db_path=args.db_path, auto_sync=not args.no_sync)
    results = engine.search(
        query=args.query,
        limit=args.limit,
        project=args.project,
        date_from=args.date_from,
        date_to=args.date_to,
        source_table=args.source,
        source_type=args.source_type,
    )
    engine.close()

    if results.sync_info:
        s = results.sync_info
        if s["new"] or s["updated"] or s["archived"]:
            print(f"Synced: +{s['new']} new, {s['updated']} updated, {s['archived']} archived")
            print()

    if results.total == 0:
        print("No results found.")
        return 0

    print(f"Found {results.total} match(es), showing {len(results.results)}:\n")

    for i, r in enumerate(results.results, 1):
        project = _truncate(r.project_path, 40) if r.project_path else "—"
        location = ""
        if r.round_number is not None:
            location = f"round {r.round_number}"
        elif r.step_index is not None:
            location = f"step {r.step_index}"

        print(f"{i:3d}. [{r.source_table}] {r.title}")
        print(f"     Project: {project} | {location} | score: {r.score:.3f}")
        snippet = _strip_ansi(r.snippet).strip()
        if snippet:
            print(f"     {snippet}")
        print()

    return 0


def cmd_list(args: argparse.Namespace) -> int:
    """List indexed conversations."""
    idx = Indexer(db_path=args.db_path)
    idx.init_schema()
    if not args.no_sync:
        _auto_sync(idx)
    convs = idx.list_conversations(
        limit=args.limit,
        project=args.project,
        source_type=args.source_type,
        kind=args.kind,
        origin=args.origin,
    )
    idx.close()

    if not convs:
        print("No conversations indexed. Run 'dcr sync' first.")
        return 0

    # Table header
    print(f"{'ID':>3}  {'Src':4s}  {'Created':12s}  {'Updated':12s}  {'Project':30s}  {'Branch':25s}  {'Model':15s}  Title")
    print("-" * 136)

    for c in convs:
        project = _truncate(c["project_path"].replace("/home/julien/Sources/", "~/Sources/") if c["project_path"] else "—", 30)
        branch = _truncate(c["git_branch"] or "—", 25)
        model = _truncate(c["model"] or "—", 15)
        title = _truncate(c["title"] or "—", 40)
        created = _fmt_ts(c["created_at"])
        updated = _fmt_ts(c["updated_at"])
        src = (c.get("source_type") or "cascade")[:4]
        print(f"{c['id']:3d}  {src:4s}  {created:12s}  {updated:12s}  {project:30s}  {branch:25s}  {model:15s}  {title}")

    print(f"\nTotal: {len(convs)} conversation(s)")
    return 0


def cmd_show(args: argparse.Namespace) -> int:
    """Show a specific conversation."""
    idx = Indexer(db_path=args.db_path)
    idx.init_schema()
    if not args.no_sync:
        _auto_sync(idx)
    conv = idx.get_conversation(args.cascade_id)
    idx.close()

    if conv is None:
        print(f"Conversation '{args.cascade_id}' not found.")
        return 1

    # Header
    src = conv.get("source_type") or "cascade"
    print(f"Conversation: {conv['title']}")
    print(f"  ID:          {conv['cascade_id']}  (source: {src})")
    if src == "devin_local":
        mode = conv.get("agent_mode") or "—"
        credit = conv.get("credit_cost")
        acu = conv.get("acu_cost")
        costs = []
        if credit is not None:
            costs.append(f"credit={credit}")
        if acu is not None:
            costs.append(f"acu={acu}")
        cost_str = f"  | costs: {', '.join(costs)}" if costs else ""
        print(f"  Agent mode:  {mode}{cost_str}")
    print(f"  Project:     {conv['project_path'] or '—'}")
    print(f"  Branch:      {conv['git_branch'] or '—'}")
    print(f"  Model:       {conv['model'] or '—'}")
    print(f"  Created:     {_fmt_ts(conv['created_at'])}")
    print(f"  Updated:     {_fmt_ts(conv['updated_at'])}")
    print(f"  Steps:       {conv['step_count']}")
    print(f"  Rounds:      {conv['round_count']}")
    print(f"  Checkpoints: {conv['checkpoint_count']}")
    print()

    # Rounds
    if conv.get("rounds"):
        print("Rounds:")
        for rnd in conv["rounds"]:
            prompt = _truncate(rnd["prompt"] or "(no prompt)", 70)
            print(f"  #{rnd['round_number']:3d}  steps {rnd['start_step']}-{rnd['end_step']}  {prompt}")
        print()

    # Steps (show first N)
    if conv.get("steps"):
        max_show = args.steps if args.steps else 20
        all_steps = conv["steps"]
        # By default, only show main-chain steps. --full-tree shows everything.
        # Exception: steps holding a pending ask_user_question (no result yet)
        # are always included even on a lateral branch, because that is the
        # exact moment the agent is waiting for the user.
        pending_step_ids = {
            s.get("id")
            for s in all_steps
            if _extract_ask_user_questions(s.get("tool_calls_json"))
            and not _step_has_answered_question(s, conv.get("tool_calls") or [])
        }
        if not getattr(args, "full_tree", False):
            displayed = [
                s for s in all_steps
                if s.get("on_main_chain") is None
                or s.get("on_main_chain") == 1
                or s.get("id") in pending_step_ids
            ]
        else:
            displayed = list(all_steps)
        steps = displayed[:max_show]
        tree_note = "" if getattr(args, "full_tree", False) else " (main chain only — use --full-tree for branches)"
        print(f"Steps (showing {len(steps)} of {len(displayed)} displayed, {len(all_steps)} total){tree_note}:")
        for s in steps:
            text = _truncate(s["content_text"] or "(empty)", 60)
            ts = _fmt_ts(s["timestamp"]) if s.get("timestamp") else ""
            model = s.get("model") or ""
            role = s.get("role") or ""
            role_tag = f" [{role}]" if role else ""
            on_main = s.get("on_main_chain")
            branch_tag = "" if on_main is None else ("  " if on_main else "  ~")
            # Enrichment indicators
            flags = []
            if s.get("thinking"):
                flags.append("T")
            if s.get("tool_calls_json"):
                flags.append("C")
            flag_str = f" {{{''.join(flags)}}}" if flags else ""
            vf = s["variant_field"]
            vf_str = "?" if vf is None else str(vf)
            print(f"  #{s['step_index']:3d}  v={vf_str:>3}  {ts:12s}  {model:10s}  {text}{role_tag}{branch_tag}{flag_str}")
            # Show ask_user_question questions inline (they live in tool_calls_json)
            questions = _extract_ask_user_questions(s.get("tool_calls_json"))
            for q in questions:
                header = q["header"] or "?"
                qtext = _truncate(q["question"], 70)
                nopts = len(q["options"])
                opt_labels = ", ".join(q["options"][:3])
                if len(q["options"]) > 3:
                    opt_labels += ", ..."
                print(f"         ? [{header}] {qtext} ({nopts} opts: {opt_labels})")
        if len(displayed) > max_show:
            print(f"  ... and {len(displayed) - max_show} more steps")
        print()

    # Pending questions (scan ALL steps, main chain + lateral branches).
    # ask_user_question calls without a result are invisible in the default
    # main-chain view because Devin Local stores them on a lateral branch
    # (the "twin" node with the result becomes the main-chain tip).
    pending = _extract_pending_questions(conv)
    if pending:
        print(f"Pending questions ({len(pending)}):")
        for p in pending:
            si = p["step_index"]
            on_main = p["on_main_chain"]
            branch = "" if on_main is None else ("" if on_main else " ~")
            for q in p["questions"]:
                header = q["header"] or "?"
                qtext = _truncate(q["question"], 70)
                nopts = len(q["options"])
                opt_labels = ", ".join(q["options"][:3])
                if len(q["options"]) > 3:
                    opt_labels += ", ..."
                print(
                    f"  step {si:3d}{branch}  ? [{header}] {qtext} "
                    f"({nopts} opts: {opt_labels})"
                )
        print()

    # Tool calls summary
    if conv.get("tool_calls"):
        tcs = conv["tool_calls"]
        max_tc = 10
        print(f"Tool calls ({len(tcs)} total, showing {min(len(tcs), max_tc)}):")
        for tc in tcs[:max_tc]:
            name = tc.get("tool_name") or "?"
            tcid = (tc.get("tool_call_id") or "")[:20]
            has_result = "✓" if tc.get("result_text") else "✗"
            print(f"  {name:15s}  {tcid:20s}  result: {has_result}")
        if len(tcs) > max_tc:
            print(f"  ... and {len(tcs) - max_tc} more tool calls")
        print()

    # Checkpoints
    if conv.get("checkpoints"):
        print("Checkpoints:")
        for cp in conv["checkpoints"]:
            intent = _truncate(cp["user_intent"] or "—", 70)
            print(f"  step {cp['step_index']:3d}  intent: {intent}")
        print()

    return 0


def _export_step(s: dict, add: callable) -> None:
    """Export a single step as markdown, including thinking and tool calls.

    Renders thinking in a collapsible ``<details>`` block (Phase 2.2),
    and tool calls (name + arguments + result) after the content (Phase 2.2).
    """
    vlabel = _VARIANT_LABELS.get(s["variant_field"], f"variant_{s['variant_field']}")
    ts = _fmt_ts(s["timestamp"]) if s.get("timestamp") else ""
    model = s.get("model") or ""
    role = s.get("role") or ""
    meta_parts = [f"step {s['step_index']}", vlabel]
    if role:
        meta_parts.append(f"role={role}")
    if ts:
        meta_parts.append(ts)
    if model:
        meta_parts.append(model)
    on_main = s.get("on_main_chain")
    if on_main is not None and on_main == 0:
        meta_parts.append("~branch")
    add(f"### {' | '.join(meta_parts)}")
    add()

    # Thinking (collapsible)
    thinking = (s.get("thinking") or "").strip()
    if thinking:
        add("<details><summary>Thinking</summary>")
        add()
        add("```")
        add(thinking)
        add("```")
        add()
        add("</details>")
        add()

    # Content
    text = (s["content_text"] or "").strip()
    if text:
        add("```")
        add(text)
        add("```")
    else:
        add("*(empty)*")
    add()

    # Tool calls
    tc_json = s.get("tool_calls_json")
    if tc_json:
        import json as _json
        try:
            calls = _json.loads(tc_json)
        except (ValueError, TypeError):
            calls = []
        for call in calls:
            if not isinstance(call, dict):
                continue
            name = call.get("name") or "?"
            args = call.get("arguments")
            add(f"<details><summary>Tool call: {name}</summary>")
            add()
            if args is not None:
                add("```json")
                add(_json.dumps(args, indent=2, ensure_ascii=False))
                add("```")
            add()
            add("</details>")
            add()


# Steps included in dialogue mode: user prompts and assistant responses only.
_DIALOGUE_VARIANTS = frozenset({VARIANT_USER_INPUT, VARIANT_PLANNER_RESPONSE})


def _export_step_dialogue(s: dict, add: callable) -> None:
    """Export a single step in dialogue mode — content text only, no thinking or tool calls.

    Only ``user_input`` and ``planner_response`` steps are included (ADR-0009).
    """
    role = s.get("role") or ""
    if role == "user":
        label = "User"
    elif role == "assistant":
        label = "Assistant"
    else:
        vlabel = _VARIANT_LABELS.get(s["variant_field"], f"variant_{s['variant_field']}")
        label = vlabel
    add(f"### {label} (step {s['step_index']})")
    add()

    text = (s["content_text"] or "").strip()
    if text:
        add(text)
    else:
        add("*(empty)*")
    add()


def cmd_export(args: argparse.Namespace) -> int:
    """Export a conversation as structured markdown."""
    idx = Indexer(db_path=args.db_path)
    idx.init_schema()
    if not args.no_sync:
        _auto_sync(idx)
    conv = idx.get_conversation(args.cascade_id)
    idx.close()

    if conv is None:
        print(f"Conversation '{args.cascade_id}' not found.")
        return 1

    # Resolve mode: explicit --mode wins; otherwise dialogue for stdout, full for -o (ADR-0009)
    mode = getattr(args, "mode", None) or ("full" if args.output else "dialogue")

    lines: list[str] = []

    def _add(text: str = "") -> None:
        lines.append(text)

    # Header (shared across all modes)
    src = conv.get("source_type") or "cascade"
    _add(f"# {conv['title'] or conv['cascade_id']}")
    _add()
    _add(f"- **ID**: `{conv['cascade_id']}` (source: {src})")
    if src == "devin_local":
        agent_mode = conv.get("agent_mode") or "—"
        _add(f"- **Agent mode**: {agent_mode}")
        credit = conv.get("credit_cost")
        acu = conv.get("acu_cost")
        if credit is not None or acu is not None:
            _add(f"- **Costs**: credit={credit}, acu={acu}")
    _add(f"- **Project**: {conv['project_path'] or '—'}")
    _add(f"- **Branch**: {conv['git_branch'] or '—'}")
    _add(f"- **Model**: {conv['model'] or '—'}")
    _add(f"- **Created**: {_fmt_ts(conv['created_at'])}")
    _add(f"- **Updated**: {_fmt_ts(conv['updated_at'])}")
    _add(f"- **Steps**: {conv['step_count']} | **Rounds**: {conv['round_count']} | **Checkpoints**: {conv['checkpoint_count']}")
    if mode != "full":
        _add(f"- **Mode**: {mode}")
    _add()
    _add("---")
    _add()

    # Build step lookup — filter lateral branches unless --full-tree.
    # Exception (mirrors cmd_show): steps holding a pending ask_user_question
    # (no result yet) are always included even on a lateral branch, because
    # that is the exact moment the agent is waiting for the user. Without this,
    # `dcr export` silently drops the question — see conversation 393/394
    # where the agent could not find a pending question via export while
    # `dcr show` displayed it correctly.
    full_tree = getattr(args, "full_tree", False)
    all_steps = conv.get("steps", [])
    all_tool_calls = conv.get("tool_calls") or []
    pending_step_ids = {
        s.get("id")
        for s in all_steps
        if _extract_ask_user_questions(s.get("tool_calls_json"))
        and not _step_has_answered_question(s, all_tool_calls)
    }
    if not full_tree:
        exported_steps = [
            s for s in all_steps
            if s.get("on_main_chain") is None
            or s.get("on_main_chain") == 1
            or s.get("id") in pending_step_ids
        ]
    else:
        exported_steps = list(all_steps)
    steps_by_index = {s["step_index"]: s for s in exported_steps}

    if mode == "dialogue":
        _export_dialogue(conv, exported_steps, steps_by_index, _add)
    elif mode == "audit":
        _export_audit(conv, exported_steps, steps_by_index, _add)
    elif mode == "summary":
        _export_summary(conv, _add)
    else:
        _export_full(conv, exported_steps, steps_by_index, _add)

    # Pending questions section (mirrors cmd_show). ask_user_question calls
    # without a result are easy to miss in the main flow because Devin Local
    # stores them on a lateral branch — surface them explicitly at the end.
    pending = [] if mode == "summary" else _extract_pending_questions(conv)
    if pending:
        _add("---")
        _add()
        _add(f"## Pending questions ({len(pending)})")
        _add()
        for p in pending:
            si = p["step_index"]
            on_main = p["on_main_chain"]
            branch = "" if on_main is None else ("" if on_main else " ~")
            for q in p["questions"]:
                header = q["header"] or "?"
                qtext = q["question"]
                nopts = len(q["options"])
                opt_labels = ", ".join(q["options"][:3])
                if len(q["options"]) > 3:
                    opt_labels += ", ..."
                _add(f"### step {si}{branch} — [{header}]")
                _add()
                _add(qtext)
                _add()
                _add(f"**Options ({nopts}):** {opt_labels}")
                _add()

    output = "\n".join(lines)

    if not args.output and mode == "full":
        main_chain_steps = sum(
            1
            for s in all_steps
            if s.get("on_main_chain") is None or s.get("on_main_chain") == 1
        )
        if main_chain_steps > 100:
            size_mb = len(output.encode("utf-8")) / (1024 * 1024)
            line_count = output.count("\n") + 1
            print(
                f"Warning: full export is {size_mb:.1f} MB ({line_count} lines). "
                "Consider --mode dialogue or -o file.",
                file=sys.stderr,
            )

    if args.output:
        out_path = Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(output, encoding="utf-8")
        print(f"Exported to {out_path}")
    else:
        print(output)

    return 0


def _export_dialogue(
    conv: dict,
    exported_steps: list[dict],
    steps_by_index: dict[int, dict],
    add: callable,
) -> None:
    """Export conversation in dialogue mode — user prompts and assistant responses only.

    No thinking, no tool calls, no checkpoints (ADR-0009).
    """
    dialogue_steps = [s for s in exported_steps if s["variant_field"] in _DIALOGUE_VARIANTS]

    rounds = conv.get("rounds", [])
    if rounds:
        for rnd in rounds:
            add(f"## Round {rnd['round_number']}")
            add()
            prompt = (rnd["prompt"] or "").strip()
            if prompt:
                add(f"**User prompt:**")
                add()
                add(prompt)
                add()

            start = rnd["start_step"]
            end = rnd["end_step"]
            round_steps = [
                steps_by_index[i]
                for i in range(start, end + 1)
                if i in steps_by_index and steps_by_index[i]["variant_field"] in _DIALOGUE_VARIANTS
            ]

            if round_steps:
                for s in round_steps:
                    _export_step_dialogue(s, add)
    else:
        # No rounds — just dump dialogue steps
        add("## Dialogue")
        add()
        for s in dialogue_steps:
            _export_step_dialogue(s, add)


def _last_checkpoint(checkpoints: list[dict]) -> dict | None:
    """Return the checkpoint with the highest step index, tie-broken by checkpoint index."""
    if not checkpoints:
        return None
    return max(
        checkpoints,
        key=lambda cp: (
            cp.get("step_index") if cp.get("step_index") is not None else -1,
            cp.get("checkpoint_index") if cp.get("checkpoint_index") is not None else -1,
        ),
    )


def _checkpoint_edited_files(cp: dict) -> list[str]:
    """Normalize checkpoint edited files from the DB string or summary-primitive list."""
    edited = cp.get("edited_files")
    if isinstance(edited, str):
        return [f.strip() for f in edited.splitlines() if f.strip()]
    if isinstance(edited, list):
        return [str(f).strip() for f in edited if str(f).strip()]
    return []


def _export_checkpoint(cp: dict, add: callable) -> None:
    """Export one checkpoint as markdown."""
    add(f"### Checkpoint at step {cp['step_index']}")
    add()
    if cp.get("user_intent"):
        add(f"**User intent:**")
        add()
        add(cp["user_intent"])
        add()
    if cp.get("session_summary"):
        add(f"**Session summary:**")
        add()
        add(cp["session_summary"])
        add()
    if cp.get("code_change_summary"):
        add(f"**Code changes:**")
        add()
        add(cp["code_change_summary"])
        add()
    if cp.get("memory_summary"):
        add(f"**Memory:**")
        add()
        add(cp["memory_summary"])
        add()
    edited_files = _checkpoint_edited_files(cp)
    if edited_files:
        add(f"**Edited files:**")
        add()
        for f in edited_files:
            add(f"- `{f}`")
        add()


def _export_checkpoints(checkpoints: list[dict], add: callable) -> None:
    """Export a checkpoint section as markdown."""
    if not checkpoints:
        return
    add("---")
    add()
    add("## Checkpoints")
    add()
    for cp in checkpoints:
        _export_checkpoint(cp, add)


def _export_detailed_steps(
    conv: dict,
    exported_steps: list[dict],
    steps_by_index: dict[int, dict],
    add: callable,
) -> None:
    """Export rounds and detailed steps shared by full and audit modes."""
    rounds = conv.get("rounds", [])
    if rounds:
        for rnd in rounds:
            add(f"## Round {rnd['round_number']}")
            add()
            prompt = (rnd["prompt"] or "").strip()
            if prompt:
                add(f"**User prompt:**")
                add()
                add(prompt)
                add()

            start = rnd["start_step"]
            end = rnd["end_step"]
            round_steps = [
                steps_by_index[i]
                for i in range(start, end + 1)
                if i in steps_by_index
            ]

            if round_steps:
                for s in round_steps:
                    _export_step(s, add)
    else:
        # No rounds — just dump all (filtered) steps
        add("## Steps")
        add()
        for s in exported_steps:
            _export_step(s, add)


def _export_full(
    conv: dict,
    exported_steps: list[dict],
    steps_by_index: dict[int, dict],
    add: callable,
) -> None:
    """Export conversation in full mode — all steps, thinking, tool calls, checkpoints.

    This is the original export behaviour (pre-ADR-0009).
    """
    _export_detailed_steps(conv, exported_steps, steps_by_index, add)
    _export_checkpoints(conv.get("checkpoints", []), add)


def _export_audit(
    conv: dict,
    exported_steps: list[dict],
    steps_by_index: dict[int, dict],
    add: callable,
) -> None:
    """Export conversation in audit mode — detailed steps plus only the last checkpoint.

    Thinking, tool calls, command results, and lateral branches follow the same
    step-selection rules as full mode (ADR-0009 phase 2).
    """
    _export_detailed_steps(conv, exported_steps, steps_by_index, add)
    last = _last_checkpoint(conv.get("checkpoints", []))
    _export_checkpoints([last] if last else [], add)


def _export_summary(conv: dict, add: callable) -> None:
    """Export metadata, structure, and the last checkpoint only (ADR-0009)."""
    add("## Structure")
    add()
    add(f"- **Steps**: {conv['step_count']}")
    add(f"- **Rounds**: {conv['round_count']}")
    add(f"- **Checkpoints**: {conv['checkpoint_count']}")
    add()

    last = _last_checkpoint(conv.get("checkpoints", []))
    if last is not None:
        add("---")
        add()
        add("## Last checkpoint")
        add()
        _export_checkpoint(last, add)


def cmd_status(args: argparse.Namespace) -> int:
    """Show database status."""
    idx = Indexer(db_path=args.db_path)
    idx.init_schema()
    if not args.no_sync:
        _auto_sync(idx)
    status = idx.get_status()
    idx.close()

    print(f"Database:     {status['db_path']}")
    print(f"Size:         {status['db_size'] / 1024:.1f} KB")
    print(f"Conversations: {status['conversation_count']} ({status['active_count']} active, {status['archived_count']} archived)")
    print(f"Steps:         {status['step_count']}")
    print(f"Rounds:        {status['round_count']}")
    print(f"Checkpoints:   {status['checkpoint_count']}")
    tc = status.get("tool_call_count", 0)
    if tc:
        print(f"Tool calls:    {tc}")
    # Per-source breakdown (ADR-0005).
    sources = status.get("sources") or {}
    for src in ("cascade", "devin_local"):
        s = sources.get(src)
        if not s:
            continue
        print(f"  {src:12s}: {s['conversation_count']} convs ({s['active_count']} active), "
              f"{s['step_count']} steps, {s['checkpoint_count']} checkpoints")
    # Devin Local schema version (Phase 3.1)
    ds = status.get("devin_schema") or {}
    if ds.get("known_version") is not None:
        detected = ds.get("detected_version")
        known = ds.get("known_version")
        st = ds.get("status", "?")
        if detected is not None:
            marker = "✓" if st == "ok" else "⚠"
            print(f"Devin schema: detected v{detected}, known v{known} {marker}")
            if st == "ahead":
                print(f"  ⚠ sessions.db schema is newer than dcr supports — sync may miss new fields")
        else:
            print(f"Devin schema: sessions.db not found (known v{known})")
    return 0


def cmd_html(args: argparse.Namespace) -> int:
    """Generate HTML overview of conversations.

    The HTML rendering is delegated to :mod:`dcr.html_render` (shared with
    ``dcr serve``, ADR-0010). This command produces the static variant (no
    refresh button).
    """
    from dcr.html_render import render_overview_page

    idx = Indexer(db_path=args.db_path)
    idx.init_schema()
    if not args.no_sync:
        _auto_sync(idx)
    convs = idx.list_conversations(limit=500)
    idx.close()

    if not convs:
        print("No conversations indexed.")
        return 0

    html_content = render_overview_page(convs, with_refresh_button=False)

    out_path = Path(args.output) if args.output else resolve_db_path(args.db_path).parent / "conversations.html"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(html_content, encoding="utf-8")
    print(f"HTML overview written to {out_path}")
    print(f"Open with: file://{out_path}")
    return 0


def cmd_serve(args: argparse.Namespace) -> int:
    """Start a local HTTP server serving the interactive overview (ADR-0010).

    Binds to ``127.0.0.1`` by default. Non-loopback hosts require
    ``--allow-network``. ``GET /`` re-renders the requested page from the DB
    (read-only, no sync), honoring the URL pagination/filter state. The
    Refresh button hits ``/api/conversations?sync=1`` to re-sync and update
    the table without reloading the page (ADR-0014).

    An initial sync is performed at startup (unless ``--no-sync``) so the
    first page load reflects the latest sources; subsequent syncs are
    triggered by the Refresh button.
    """
    import webbrowser

    from dcr.serve import build_initial_page, create_server, validate_host
    from dcr.status import DEFAULT_RUNS_DIR

    validate_host(args.host, allow_network=args.allow_network)

    # Initial sync (unless --no-sync) so the first page load is up to date.
    # The page itself is re-rendered from the DB on every GET /, so we only
    # need the conversation count here for the startup message.
    _, initial_data = build_initial_page(
        args.db_path, skip_sync=args.no_sync, recent=args.recent
    )
    n_convs = initial_data["total"]

    server = create_server(
        host=args.host,
        port=args.port,
        db_path=args.db_path,
        runs_dir=args.runs_dir or DEFAULT_RUNS_DIR,
        recent=args.recent,
    )
    effective_port = server.server_address[1]
    url = f"http://{args.host}:{effective_port}/"
    print(f"dcr serve listening on {url} ({n_convs} conversations)", flush=True)
    if args.no_sync:
        print("  (initial sync skipped — click Refresh to sync)", flush=True)

    if args.open:
        try:
            webbrowser.open(url)
        except Exception:
            # Browser open is best-effort; never fatal.
            pass

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping dcr serve...", flush=True)
    finally:
        server.server_close()
    return 0


# --- Main ---


def cmd_pack(args: argparse.Namespace) -> int:
    """Pack devin_local conversations into a compressed SQLite bundle (ADR-0012)."""
    import sys as _sys

    from dcr.pack import pack_conversations

    idx = Indexer(db_path=args.db_path)
    idx.init_schema()
    if not args.no_sync:
        _auto_sync(idx)

    cascade_ids = args.cascade_ids if args.cascade_ids else None
    bundle = pack_conversations(
        idx,
        cascade_ids=cascade_ids,
        project=args.project,
        date_from=args.date_from,
        date_to=args.date_to,
    )
    idx.close()

    # Count conversations in the bundle (decompress header is overkill —
    # pack_conversations already counted, but we don't return it. Quick parse.)
    import gzip as _gzip
    import sqlite3 as _sqlite3
    import tempfile as _tempfile
    with _tempfile.NamedTemporaryFile(suffix=".db", delete=False) as tmp:
        tmp.write(_gzip.decompress(bundle))
        tmp_path = Path(tmp.name)
    try:
        _conn = _sqlite3.connect(str(tmp_path))
        count = _conn.execute("SELECT value FROM _meta WHERE key = 'conversation_count'").fetchone()[0]
        _conn.close()
    finally:
        tmp_path.unlink(missing_ok=True)

    if args.output:
        out_path = Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(bundle)
        print(f"Packed {count} conversation(s) to {out_path}")
    else:
        # Write binary to stdout
        _sys.stdout.buffer.write(bundle)
        _sys.stdout.buffer.flush()

    return 0


def cmd_unpack(args: argparse.Namespace) -> int:
    """Import conversations from a compressed SQLite bundle (ADR-0012)."""
    from dcr.pack import unpack_bundle

    bundle_path = Path(args.bundle)
    if not bundle_path.exists():
        print(f"Bundle file not found: {bundle_path}")
        return 1

    bundle = bundle_path.read_bytes()

    idx = Indexer(db_path=args.db_path)
    idx.init_schema()

    result = unpack_bundle(idx, bundle, dry_run=args.dry_run)
    idx.close()

    if args.dry_run:
        print(f"Dry run — {len(result['conversations'])} conversation(s) would be imported:")
        for c in result["conversations"]:
            action = "+" if c["action"] == "new" else "~"
            title = _truncate(c["title"] or c["cascade_id"], 60)
            print(f"  {action} {c['cascade_id']}  {title}")
        print(f"\n  {result['imported']} new, {result['updated']} update(s)")
        return 0

    print(f"Import complete: {result['imported']} new, {result['updated']} updated")
    for c in result["conversations"]:
        action = "+" if c["action"] == "new" else "~"
        title = _truncate(c["title"] or c["cascade_id"], 60)
        print(f"  {action} {c['cascade_id']}  {title}")

    return 0


def cmd_backup(args: argparse.Namespace) -> int:
    """Create a consistent backup of the DCR database (ADR-0013)."""
    from dcr.pack import backup_database

    idx = Indexer(db_path=args.db_path)
    idx.init_schema()
    backup_path = backup_database(idx, output_path=args.output)
    idx.close()

    size = backup_path.stat().st_size
    print(f"Backup created: {backup_path} ({size / 1024:.1f} KB)")
    return 0


def cmd_restore(args: argparse.Namespace) -> int:
    """Restore the DCR database from a backup file (ADR-0013)."""
    from dcr.pack import restore_database

    idx = Indexer(db_path=args.db_path)
    idx.init_schema()
    try:
        result = restore_database(idx, args.backup, force=args.force)
    except ValueError as exc:
        idx.close()
        print(f"Error: {exc}")
        return 1
    # idx is closed by restore_database on success

    print(f"Restored from: {result['backup_path']}")
    print(f"  Backup had:      {result['backup_conversations']} conversations")
    print(f"  Current DB had:  {result['current_conversations']} conversations")
    print(f"  Database:        {resolve_db_path(args.db_path)}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    """Build the argument parser."""
    parser = argparse.ArgumentParser(
        prog="dcr",
        description="Devin Conversations Retriever — search Cascade & Devin Local conversations",
    )
    parser.add_argument(
        "--db",
        dest="db_path",
        default=None,
        help="Path to SQLite database (default: $DCR_DB_PATH, else ~/.local/share/dcr/dcr.db)",
    )

    subparsers = parser.add_subparsers(dest="command", help="Available commands")

    # sync
    p_sync = subparsers.add_parser("sync", help="Sync database with Cascade .pb files and Devin Local sessions.db")
    p_sync.add_argument("--recent", type=int, default=None, metavar="N",
                        help="Only sync the N most recent conversations per source "
                             "(stale archival disabled — dev use)")
    p_sync.set_defaults(func=cmd_sync)

    # search
    p_search = subparsers.add_parser("search", help="Full-text search conversations")
    p_search.add_argument("query", help="Search query")
    p_search.add_argument("-l", "--limit", type=int, default=20, help="Max results (default: 20)")
    p_search.add_argument("-p", "--project", default=None, help="Filter by project path (exact or prefix)")
    p_search.add_argument("--date-from", dest="date_from", type=_parse_date, default=None,
                          help="Only conversations created after this date (YYYY-MM-DD)")
    p_search.add_argument("--date-to", dest="date_to", type=_parse_date, default=None,
                          help="Only conversations created before this date (YYYY-MM-DD)")
    p_search.add_argument("-s", "--source", default=None, choices=["rounds", "steps", "checkpoints", "tool_calls"],
                          help="Restrict search to one table")
    p_search.add_argument("--source-type", dest="source_type", default=None,
                          choices=["cascade", "devin_local"],
                          help="Restrict search to one source type")
    p_search.add_argument("--no-sync", action="store_true", help="Skip auto-sync before search")
    p_search.set_defaults(func=cmd_search)

    # list
    p_list = subparsers.add_parser("list", help="List indexed conversations")
    p_list.add_argument("-l", "--limit", type=int, default=50, help="Max conversations (default: 50)")
    p_list.add_argument("-p", "--project", default=None, help="Filter by project path (exact or prefix)")
    p_list.add_argument("--source-type", dest="source_type", default=None,
                        choices=["cascade", "devin_local"],
                        help="Filter by source type")
    p_list.add_argument("--kind", default=None,
                        choices=["cascade", "desktop", "cli", "acp"],
                        help="Filter by session kind (cascade/desktop/cli/acp)")
    p_list.add_argument("--origin", default=None,
                        help="Filter by exact session origin (x-dcr-session-origin)")
    p_list.add_argument("--no-sync", action="store_true", help="Skip auto-sync before listing")
    p_list.set_defaults(func=cmd_list)

    # show
    p_show = subparsers.add_parser(
        "show",
        help="Show a specific conversation",
        epilog="Note: numeric dcr IDs (e.g. 145) are for dcr only. "
               "trajectory_search expects a Cascade UUID (e.g. 586311a4-...), not a numeric id.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p_show.add_argument("cascade_id", help="Cascade UUID, prefix, or numeric DB id")
    p_show.add_argument("--steps", type=int, default=20, help="Max steps to display (default: 20)")
    p_show.add_argument("--full-tree", dest="full_tree", action="store_true",
                        help="Show all steps including lateral branches (on_main_chain=0)")
    p_show.add_argument("--no-sync", action="store_true", help="Skip auto-sync before showing")
    p_show.set_defaults(func=cmd_show)

    # export
    p_export = subparsers.add_parser(
        "export",
        help="Export a conversation as structured markdown",
        epilog="Note: numeric dcr IDs (e.g. 145) are for dcr only. "
               "trajectory_search expects a Cascade UUID (e.g. 586311a4-...), not a numeric id.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p_export.add_argument("cascade_id", help="Cascade UUID, prefix, or numeric DB id")
    p_export.add_argument("-o", "--output", default=None, help="Output file path (default: stdout)")
    p_export.add_argument("--mode", default=None, choices=["dialogue", "audit", "summary", "full"],
                          help="Export mode: dialogue (user+assistant text only, default for stdout), "
                               "audit (thinking+tools, no session_summary), "
                               "summary (metadata+last checkpoint), "
                               "full (everything, default for -o). See ADR-0009.")
    p_export.add_argument("--full-tree", dest="full_tree", action="store_true",
                          help="Export all steps including lateral branches (on_main_chain=0)")
    p_export.add_argument("--no-sync", action="store_true", help="Skip auto-sync before exporting")
    p_export.set_defaults(func=cmd_export)

    # status
    p_status = subparsers.add_parser("status", help="Show database status")
    p_status.add_argument("--no-sync", action="store_true", help="Skip auto-sync before showing status")
    p_status.set_defaults(func=cmd_status)

    # html
    p_html = subparsers.add_parser("html", help="Generate HTML overview")
    p_html.add_argument("-o", "--output", default=None, help="Output file path")
    p_html.add_argument("--no-sync", action="store_true", help="Skip auto-sync before generating")
    p_html.set_defaults(func=cmd_html)

    # serve (ADR-0010)
    p_serve = subparsers.add_parser(
        "serve",
        help="Start a local HTTP server for the interactive overview (refresh + side drawer)",
    )
    p_serve.add_argument("--port", type=int, default=8765, help="Port to listen on (default: 8765)")
    p_serve.add_argument("--host", default="127.0.0.1",
                         help="Bind address (default: 127.0.0.1; non-loopback requires --allow-network)")
    p_serve.add_argument("--allow-network", dest="allow_network", action="store_true",
                         help="Allow binding on a non-loopback address (LAN-exposed, no auth — use with care)")
    p_serve.add_argument("--no-sync", action="store_true", help="Skip the initial sync at startup")
    p_serve.add_argument("--recent", type=int, default=None, metavar="N",
                         help="Limit syncs (startup + Refresh) to the N most recent "
                              "conversations per source — dev use, disables stale archival")
    p_serve.add_argument("--open", action="store_true", help="Open the page in the default browser at startup")
    p_serve.add_argument("--runs-dir", default=None,
                         help="Directory of superviseur run.json files for the Statut column "
                              "(default: ~/Projets/Outils/superviseur/runs)")
    p_serve.set_defaults(func=cmd_serve)

    # pack (ADR-0012)
    p_pack = subparsers.add_parser(
        "pack",
        help="Pack devin_local conversations into a compressed SQLite bundle (.dcrpack)",
        epilog="Only devin_local conversations are packed. Cascade conversations "
               "are excluded (re-derivable from .pb files). By default packs all "
               "devin_local conversations; use positional ids or filters to select.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p_pack.add_argument("cascade_ids", nargs="*", default=None,
                        help="Conversation ids/UUIDs to pack (default: all devin_local)")
    p_pack.add_argument("-o", "--output", default=None,
                        help="Output file path (default: stdout, binary gzip)")
    p_pack.add_argument("-p", "--project", default=None, help="Filter by project path (exact or prefix)")
    p_pack.add_argument("--date-from", dest="date_from", type=_parse_date, default=None,
                        help="Only conversations created after this date (YYYY-MM-DD)")
    p_pack.add_argument("--date-to", dest="date_to", type=_parse_date, default=None,
                        help="Only conversations created before this date (YYYY-MM-DD)")
    p_pack.add_argument("--no-sync", action="store_true", help="Skip auto-sync before packing")
    p_pack.set_defaults(func=cmd_pack)

    # unpack (ADR-0012)
    p_unpack = subparsers.add_parser(
        "unpack",
        help="Import conversations from a .dcrpack bundle into this database",
    )
    p_unpack.add_argument("bundle", help="Path to the .dcrpack bundle file")
    p_unpack.add_argument("--dry-run", dest="dry_run", action="store_true",
                          help="List conversations that would be imported without writing")
    p_unpack.set_defaults(func=cmd_unpack)

    # backup (ADR-0013)
    p_backup = subparsers.add_parser(
        "backup",
        help="Create a consistent backup of the DCR database (ADR-0013)",
    )
    p_backup.add_argument("-o", "--output", default=None,
                          help="Output path (default: dcr.db.YYYYMMDD-HHMMSS next to the DB)")
    p_backup.set_defaults(func=cmd_backup)

    # restore (ADR-0013)
    p_restore = subparsers.add_parser(
        "restore",
        help="Restore the DCR database from a backup file (ADR-0013)",
    )
    p_restore.add_argument("backup", help="Path to the backup database file")
    p_restore.add_argument("--force", action="store_true",
                           help="Override safety check (restore even if current DB has more conversations)")
    p_restore.set_defaults(func=cmd_restore)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point."""
    # Force UTF-8 on stdout/stderr — Windows console defaults to cp1252 which
    # can't encode characters like ✓, ⚠, — used throughout the CLI output.
    if sys.platform == "win32":
        for stream in (sys.stdout, sys.stderr):
            if hasattr(stream, "reconfigure"):
                stream.reconfigure(encoding="utf-8")

    parser = build_parser()
    args = parser.parse_args(argv)

    if not args.command:
        parser.print_help()
        return 0

    # Resolve cascade_id for show/export commands
    if args.command in ("show", "export"):
        idx = Indexer(db_path=args.db_path)
        idx.init_schema()
        if not args.no_sync:
            _auto_sync(idx)
            # Le sync est fait : la commande ne doit pas le rejouer une
            # seconde fois (double sync systématique sur show/export).
            args.no_sync = True
        # Try numeric DB id first
        if args.cascade_id.isdigit():
            conv = idx.get_conversation_by_db_id(int(args.cascade_id))
            if conv:
                args.cascade_id = conv["cascade_id"]
                idx.close()
            else:
                idx.close()
                print(f"Conversation with DB id '{args.cascade_id}' not found.")
                return 1
        elif not idx.get_conversation(args.cascade_id):
            # Try prefix match on cascade_id
            cur = idx.conn.execute(
                "SELECT cascade_id FROM conversations WHERE cascade_id LIKE ?",
                (args.cascade_id + "%",),
            )
            row = cur.fetchone()
            idx.close()
            if row:
                args.cascade_id = row[0]

    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
