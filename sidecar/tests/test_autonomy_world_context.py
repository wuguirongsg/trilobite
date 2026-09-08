from __future__ import annotations

from inknote_agent.autonomy.world_context import consult_facts, grounding_payload, select_for_chat


def _snapshot(facts: list[dict], selected: list[str]) -> dict:
    return {
        "web_world": {"selected_topics": selected},
        "situation": {"facts": facts},
    }


def _fact(summary: str, url: str, observed_at: float = 100.0) -> dict:
    return {
        "channel": "web",
        "summary": summary,
        "evidence_ref": url,
        "observed_at": observed_at,
    }


def test_local_coding_task_does_not_inject_world_news() -> None:
    snapshot = _snapshot(
        [_fact("[ai/Hacker News AI] Anthropic proves theorems", "https://example.com/a")],
        ["ai"],
    )
    assert select_for_chat("帮我改这段代码的 list_dir 类型错误", snapshot) == []


def test_entity_overlap_injects_matching_observation() -> None:
    snapshot = _snapshot(
        [
            _fact("[ai/Hacker News AI] Anthropic proves theorems", "https://example.com/a"),
            _fact("[pets/search] cute cat video", "https://example.com/c"),
        ],
        ["ai", "pets"],
    )
    facts = select_for_chat("Anthropic 最近在做什么？", snapshot)
    assert len(facts) == 1
    assert "Anthropic" in facts[0]["summary"]


def test_selected_topic_can_surface_structurally_related_fact() -> None:
    snapshot = _snapshot(
        [_fact("[hardware/AnandTech] chip shortage hits GPU supply", "https://example.com/h")],
        ["hardware", "ai"],
    )
    facts = select_for_chat("实验室该买哪张 GPU？", snapshot)
    assert facts
    assert "chip shortage" in facts[0]["summary"]


def test_local_task_with_entity_still_stays_silent() -> None:
    snapshot = _snapshot(
        [_fact("[ai/Hacker News AI] Anthropic proves theorems", "https://example.com/a")],
        ["ai"],
    )
    assert select_for_chat("帮我改这段调用 Anthropic API 的代码", snapshot) == []


def test_consult_world_bypasses_local_task_gate() -> None:
    snapshot = _snapshot(
        [_fact("[ai/Hacker News AI] Anthropic proves theorems", "https://example.com/a")],
        ["ai"],
    )
    facts = consult_facts("Anthropic", snapshot)
    assert facts
    assert "Anthropic" in facts[0]["summary"]


def test_agent_software_does_not_match_ai_alias() -> None:
    snapshot = _snapshot(
        [_fact("[ai/Hacker News AI] Anthropic proves theorems", "https://example.com/a")],
        ["ai", "tech"],
    )
    assert select_for_chat("现在opc公司做agent软件方向发展的机会大不大？", snapshot) == []


def test_generic_news_question_offers_selected_topics() -> None:
    snapshot = _snapshot(
        [_fact("[ai/Hacker News AI] Anthropic proves theorems", "https://example.com/a")],
        ["ai"],
    )
    facts = select_for_chat("今天有什么新闻", snapshot)
    assert facts
    assert "Anthropic" in facts[0]["summary"]


def test_grounding_payload_exposes_miss_for_world_question() -> None:
    snapshot = _snapshot(
        [_fact("[ai/Hacker News AI] Anthropic proves theorems", "https://example.com/a")],
        ["ai"],
    )
    payload = grounding_payload("现在opc公司做agent软件方向发展的机会大不大？", snapshot)
    assert payload["type"] == "world_grounding"
    assert payload["offered"] is False
    assert payload["silent"] is False
    assert payload["facts"] == []


def test_grounding_payload_stays_silent_for_local_tasks() -> None:
    snapshot = _snapshot(
        [_fact("[ai/Hacker News AI] Anthropic proves theorems", "https://example.com/a")],
        ["ai"],
    )
    payload = grounding_payload("帮我改这段代码的 list_dir 类型错误", snapshot)
    assert payload["silent"] is True
    assert payload["offered"] is False
