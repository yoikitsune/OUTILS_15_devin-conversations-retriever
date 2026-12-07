"""Tests for conversation-detail HTML rendering."""

from __future__ import annotations

import json

from dcr.html_render import render_conversation_page


def _conv(steps: list[dict], tool_calls: list[dict] | None = None) -> dict:
    return {
        "id": 1,
        "title": "Conversation de test",
        "project_path": "/home/julien/Sources/projet",
        "model": "test-model",
        "created_at": 1_700_000_000,
        "updated_at": 1_700_000_100,
        "steps": steps,
        "tool_calls": tool_calls or [],
    }


def test_dialogue_steps_are_primary_and_context_is_collapsed() -> None:
    """User/assistant text is primary; system/tool context lives in accordions."""
    steps = [
        {"step_index": 0, "role": "system", "content_text": "instructions système"},
        {"step_index": 1, "role": "user", "content_text": "Montre-moi les prompts"},
        {
            "step_index": 2,
            "role": "assistant",
            "content_text": "Voici la réponse visible",
            "thinking": "raisonnement interne",
            "tool_calls_json": json.dumps([
                {"name": "exec", "arguments": {"command": "ls"}}
            ]),
        },
        {"step_index": 3, "role": "tool", "content_text": "sortie outil"},
    ]

    page = render_conversation_page(_conv(steps))

    assert 'class="msg dialogue role-user"' in page
    assert 'class="msg dialogue role-assistant"' in page
    assert '<div class="body">Montre-moi les prompts</div>' in page
    assert '<div class="body">Voici la réponse visible</div>' in page

    # System and tool steps remain available, but only inside closed accordions.
    assert page.count('class="aux-group"') == 2
    assert 'class="aux-item role-system"' in page
    assert 'class="aux-item role-tool"' in page
    assert "instructions système" in page
    assert "sortie outil" in page

    # Assistant internals are likewise collapsed instead of competing with the answer.
    assert '<details class="step-extra thinking">' in page
    assert '<details class="step-extra toolcalls">' in page
    assert '<details class="step-extra thinking" open' not in page
    assert '<details class="step-extra toolcalls" open' not in page

    # Conversation metadata is available without occupying the top of the thread.
    assert '<details class="conv-meta">' in page
    assert '<summary>Métadonnées</summary>' in page


def test_cascade_variants_are_mapped_to_dialogue_roles() -> None:
    """Cascade rows without explicit roles still foreground prompts/responses."""
    steps = [
        {"step_index": 0, "variant_field": 19, "content_text": "prompt cascade"},
        {"step_index": 1, "variant_field": 20, "content_text": "réponse cascade"},
        {"step_index": 2, "variant_field": 28, "content_text": "commande"},
    ]

    page = render_conversation_page(_conv(steps))

    assert 'class="msg dialogue role-user"' in page
    assert 'class="msg dialogue role-assistant"' in page
    assert 'class="aux-group"' in page
    assert "commande" in page


def test_invalid_tool_calls_json_does_not_break_rendering() -> None:
    """Malformed enrichment data is ignored rather than failing the page."""
    steps = [
        {
            "step_index": 0,
            "role": "assistant",
            "content_text": "réponse malgré JSON invalide",
            "tool_calls_json": "{not-json",
        }
    ]

    page = render_conversation_page(_conv(steps))

    assert "réponse malgré JSON invalide" in page
    assert 'class="msg dialogue role-assistant"' in page


def test_tool_only_assistant_steps_are_grouped_and_questions_stay_visible() -> None:
    """Tool-only agent turns do not create empty dialogue bubbles."""
    ask_question = json.dumps([
        {
            "name": "ask_user_question",
            "arguments": {
                "questions": [
                    {
                        "header": "Choix",
                        "question": "Quelle option veux-tu ?",
                        "options": [{"label": "A"}, {"label": "B"}],
                    }
                ]
            },
        }
    ])
    steps = [
        {"step_index": 0, "role": "user", "content_text": "Fais le travail"},
        {
            "step_index": 1,
            "role": "assistant",
            "content_text": "",
            "tool_calls_json": json.dumps([{"name": "exec", "arguments": {"command": "ls"}}]),
        },
        {"step_index": 2, "role": "tool", "content_text": "fichiers"},
        {
            "step_index": 3,
            "role": "assistant",
            "content_text": "",
            "tool_calls_json": ask_question,
        },
        {
            "step_index": 4,
            "role": "tool",
            "content_text": "User answered your questions: A",
        },
        {"step_index": 5, "role": "assistant", "content_text": "Terminé."},
    ]

    page = render_conversation_page(_conv(steps))

    # The exec-only assistant turn is grouped with its tool result instead of
    # consuming a primary bubble with no visible response.
    assert page.count('class="msg dialogue role-assistant"') == 2
    assert page.count('class="msg dialogue role-user"') == 2
    assert "Quelle option veux-tu ?" in page
    assert 'class="user-question"' in page
    assert '<div class="body">A</div>' in page
    assert "User answered your questions:" not in page
    assert "Terminé." in page


def test_question_answer_is_dialogue_when_linked_by_tool_call_id() -> None:
    """The tool_calls table is enough to classify answers without text prefix."""
    steps = [
        {"step_index": 0, "role": "user", "content_text": "Question initiale"},
        {
            "step_index": 1,
            "role": "tool",
            "tool_call_id": "tc-question",
            "content_text": "Option A",
        },
    ]
    tool_calls = [
        {
            "tool_name": "ask_user_question",
            "tool_call_id": "tc-question",
            "result_text": "Option A",
        }
    ]

    page = render_conversation_page(_conv(steps, tool_calls))

    assert page.count('class="msg dialogue role-user"') == 2
    assert '<div class="body">Option A</div>' in page


def test_pending_question_on_lateral_branch_is_visible_by_default() -> None:
    """A pending interactive question is dialogue even when stored off-main-chain."""
    ask_question = json.dumps([
        {
            "name": "ask_user_question",
            "arguments": {
                "questions": [
                    {"header": "Choix", "question": "Question en attente ?", "options": []}
                ]
            },
        }
    ])
    steps = [
        {"id": 10, "step_index": 0, "role": "user", "content_text": "Prompt", "on_main_chain": 1},
        {
            "id": 11,
            "step_index": 1,
            "role": "assistant",
            "content_text": "",
            "tool_calls_json": ask_question,
            "on_main_chain": 0,
        },
    ]
    tool_calls = [
        {
            "step_id": 11,
            "tool_name": "ask_user_question",
            "tool_call_id": "tc-pending",
            "result_text": "",
        }
    ]

    page = render_conversation_page(_conv(steps, tool_calls))

    assert "Question en attente ?" in page
    assert '<span>#1</span>' in page


def test_answered_lateral_question_twin_stays_hidden_by_default() -> None:
    """Once answered, the main-chain twin is enough — no duplicate question."""
    ask_question = json.dumps([
        {
            "name": "ask_user_question",
            "arguments": {
                "questions": [
                    {"header": "Choix", "question": "Question déjà répondue ?", "options": []}
                ]
            },
        }
    ])
    steps = [
        {"id": 10, "step_index": 0, "role": "user", "content_text": "Prompt", "on_main_chain": 1},
        {
            "id": 11,
            "step_index": 1,
            "role": "assistant",
            "content_text": "",
            "tool_calls_json": ask_question,
            "on_main_chain": 0,
        },
        {
            "id": 12,
            "step_index": 2,
            "role": "assistant",
            "content_text": "",
            "tool_calls_json": ask_question,
            "on_main_chain": 1,
        },
        {
            "id": 13,
            "step_index": 3,
            "role": "tool",
            "tool_call_id": "tc-answered",
            "content_text": "User answered your questions: A",
            "on_main_chain": 1,
        },
    ]
    tool_calls = [
        {
            "step_id": 11,
            "tool_name": "ask_user_question",
            "tool_call_id": "tc-answered",
            "result_text": "User answered your questions: A",
        },
        {
            "step_id": 12,
            "tool_name": "ask_user_question",
            "tool_call_id": "tc-answered",
            "result_text": "User answered your questions: A",
        },
    ]

    page = render_conversation_page(_conv(steps, tool_calls))

    assert '<span>#1</span>' not in page
    assert '<span>#2</span>' in page
    assert page.count('class="user-question"') == 1


def test_full_tree_marks_lateral_dialogue_branch() -> None:
    """Lateral dialogue steps keep their branch marker in full-tree mode."""
    steps = [
        {"step_index": 0, "role": "user", "content_text": "Prompt", "on_main_chain": 1},
        {"step_index": 1, "role": "assistant", "content_text": "Variante", "on_main_chain": 0},
    ]

    page = render_conversation_page(_conv(steps), full=True)

    assert 'class="msg dialogue role-assistant branch"' in page
    assert "· branche" in page


def test_structured_question_answer_is_rendered_as_readable_text() -> None:
    """Structured ask_user_question results become concise user answers."""
    answer = (
        "User answered your questions: "
        + json.dumps({
            "Quelle forme ?": {
                "selected": ["Other"],
                "custom_text": "arrête le serveur et donne la commande",
                "skipped": False,
            }
        })
    )
    steps = [
        {
            "step_index": 0,
            "role": "tool",
            "tool_call_id": "tc-question",
            "content_text": answer,
        }
    ]
    tool_calls = [
        {
            "tool_name": "ask_user_question",
            "tool_call_id": "tc-question",
            "result_text": answer,
        }
    ]

    page = render_conversation_page(_conv(steps, tool_calls))

    assert "Other — arrête le serveur et donne la commande" in page
    assert "&quot;selected&quot;" not in page
