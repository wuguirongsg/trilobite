"""Tests for the A-layer process guidance (soft step rules)."""

from __future__ import annotations

from tlb_agent.context.process_guidance import (
    STEP_ORDER,
    build_process_section,
    normalize_phase,
    process_event,
)


def test_normalize_phase_maps_aliases_and_free_text() -> None:
    assert normalize_phase("discover") == "discover"
    assert normalize_phase("需求分析") == "discover"
    assert normalize_phase("development") == "build"
    assert normalize_phase("验证测试") == "verify"
    assert normalize_phase("回滚") == ""
    assert normalize_phase("") == ""


def test_build_process_section_lists_all_steps_and_emphasizes_current() -> None:
    section = build_process_section("plan")
    assert "不是门控" in section
    for phase in STEP_ORDER:
        assert phase in section
    assert "当前阶段：plan" in section
    # non-current phases keep their bullet rules; the current one is emphasized
    assert "- build:" in section


def test_build_process_section_without_phase_instructs_self_assessment() -> None:
    section = build_process_section("")
    assert "判断当前处于哪一步" in section
    assert "当前阶段：" not in section
    for phase in STEP_ORDER:
        assert f"- {phase}:" in section


def test_build_process_section_describes_proportional_paths() -> None:
    section = build_process_section("")
    assert "快修路径" in section
    assert "正式路径" in section
    assert "直接改" in section
    assert "登记需求" in section
    assert "拿不准规模" in section


def test_process_event_shape() -> None:
    event = process_event("开发")
    assert event["type"] == "process_guidance_loaded"
    assert event["phase"] == "build"
    assert event["steps"] == list(STEP_ORDER)
    assert event["summary"]
    assert process_event("nonsense")["phase"] == "unknown"
