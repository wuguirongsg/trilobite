from __future__ import annotations

import time

from tlb_agent.autonomy.models import PerceptEvent
from tlb_agent.autonomy.reflex import ReflexConfig
from tlb_agent.autonomy.runtime import AutonomyRuntime
from tlb_agent.autonomy.world_context import (
    consult_facts,
    grounding_payload,
    parse_web_events,
    rank_consult_facts,
    select_for_chat,
)
from tlb_agent.tools.world_tools import consult_world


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


def test_parse_web_events_maps_store_rows_to_facts() -> None:
    events = [
        {
            "source": "web",
            "summary": "[ai/HN] Anthropic theorem",
            "payload_ref": "https://example.com/a",
            "observed_at": 200.0,
        },
        {
            "source": "process",
            "summary": "pytest failed",
            "payload_ref": "",
            "observed_at": 100.0,
        },
    ]

    facts = parse_web_events(events)

    assert len(facts) == 1
    assert facts[0]["url"] == "https://example.com/a"
    assert facts[0]["topic_id"] == "ai"


def test_rank_consult_facts_prefers_entity_overlap() -> None:
    facts = parse_web_events(
        [
            {
                "source": "web",
                "summary": "[ai/HN] Anthropic theorem",
                "payload_ref": "https://example.com/a",
                "observed_at": 100.0,
            },
            {
                "source": "web",
                "summary": "[pets] cute cat video",
                "payload_ref": "https://example.com/b",
                "observed_at": 200.0,
            },
        ]
    )

    ranked = rank_consult_facts("Anthropic", facts, ["ai", "pets"])

    assert ranked
    assert "Anthropic" in ranked[0]["summary"]


def test_rank_consult_facts_pages_with_offset() -> None:
    facts = parse_web_events(
        [
            {"source": "web", "summary": "[ai] Anthropic alpha", "payload_ref": "u1", "observed_at": 300.0},
            {"source": "web", "summary": "[ai] Anthropic beta", "payload_ref": "u2", "observed_at": 200.0},
            {"source": "web", "summary": "[ai] Anthropic gamma", "payload_ref": "u3", "observed_at": 100.0},
        ]
    )

    first = rank_consult_facts("Anthropic", facts, ["ai"], limit=1, offset=0)
    second = rank_consult_facts("Anthropic", facts, ["ai"], limit=1, offset=1)

    assert "alpha" in first[0]["summary"]
    assert "beta" in second[0]["summary"]


def test_consult_world_reads_only_the_requested_window(tmp_path, monkeypatch) -> None:
    import tlb_agent.autonomy as autonomy_pkg

    now = time.time()
    runtime = AutonomyRuntime(
        tmp_path,
        config=ReflexConfig(threshold=0.5),
        clock=lambda: now,
    )
    runtime.set_web_interests(["ai"])
    runtime.ingest(
        PerceptEvent(
            source="web",
            kind="new_evidence",
            summary="[ai/HN] Anthropic theorem",
            payload_ref="https://example.com/recent",
            dedupe_key="web:recent",
            observed_at=now - 3600,
        )
    )
    runtime.ingest(
        PerceptEvent(
            source="web",
            kind="new_evidence",
            summary="[ai/HN] old Anthropic bulletin",
            payload_ref="https://example.com/old",
            dedupe_key="web:old",
            observed_at=now - 10 * 86_400,
        )
    )
    monkeypatch.setattr(autonomy_pkg, "get_autonomy_runtime", lambda: runtime)

    result = consult_world.func("Anthropic", days=2, k=5)

    assert "Anthropic theorem" in result
    assert "old Anthropic bulletin" not in result


def test_consult_world_reports_total_and_pages(tmp_path, monkeypatch) -> None:
    import tlb_agent.autonomy as autonomy_pkg

    now = time.time()
    runtime = AutonomyRuntime(
        tmp_path,
        config=ReflexConfig(threshold=0.5),
        clock=lambda: now,
    )
    runtime.set_web_interests(["ai"])
    for index, age in enumerate([100, 200, 300]):
        runtime.ingest(
            PerceptEvent(
                source="web",
                kind="new_evidence",
                summary=f"[ai/HN] Anthropic item {index}",
                payload_ref=f"https://example.com/{index}",
                dedupe_key=f"web:{index}",
                observed_at=now - age,
            )
        )
    monkeypatch.setattr(autonomy_pkg, "get_autonomy_runtime", lambda: runtime)

    first = consult_world.func("Anthropic", days=2, k=1, offset=0)
    second = consult_world.func("Anthropic", days=2, k=1, offset=1)

    assert "命中 3 条" in first
    assert "offset=1" in first
    assert "item 0" in first
    assert "item 1" in second
