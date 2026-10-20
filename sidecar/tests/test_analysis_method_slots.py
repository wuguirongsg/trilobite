import json

import pytest

from tlb_agent.analysis.checkpoint import (
    build_analysis_checkpoint,
    build_analysis_tools,
)
from tlb_agent.analysis.method_slots import (
    COMPLEXITY_DEEP,
    COMPLEXITY_MODERATE,
    COMPLEXITY_SIMPLE,
    max_complexity,
    parse_slots,
    signal_floor,
    slots_for,
)
from tlb_agent.analysis.outline import AnalysisOutlineStore


def _tools(conversation_id: str, user_text: str = ""):
    AnalysisOutlineStore.reset()
    return {tool.name: tool for tool in build_analysis_tools(conversation_id, user_text=user_text)}


def _outline(tools, method: str = "systems_thinking"):
    return json.loads(tools["submit_analysis_outline"].invoke({
        "method": method,
        "title": "延迟放大",
        "steps": [
            {"id": "s1", "title": "界定系统", "purpose": "边界与变量"},
            {"id": "s2", "title": "对打假设", "purpose": "竞争性解释"},
        ],
    }))


def test_signal_floor_reads_user_wording() -> None:
    assert signal_floor("帮我做个根因分析") == COMPLEXITY_DEEP
    assert signal_floor("这个功能要不要保留，帮我评估一下") == COMPLEXITY_MODERATE
    assert signal_floor("帮我把这个文件转成 csv") == COMPLEXITY_SIMPLE


def test_max_complexity_is_monotonic() -> None:
    assert max_complexity(COMPLEXITY_SIMPLE, COMPLEXITY_DEEP) == COMPLEXITY_DEEP
    assert max_complexity(COMPLEXITY_DEEP, COMPLEXITY_SIMPLE) == COMPLEXITY_DEEP
    assert max_complexity(None, COMPLEXITY_MODERATE) == COMPLEXITY_MODERATE


def test_method_slots_have_unique_ids() -> None:
    for method in ("systems_thinking", "first_principles", "critical_thinking"):
        ids = [slot.id for slot in slots_for(method)]
        assert ids
        assert len(ids) == len(set(ids))


def test_parse_slots_rejects_unknown_and_empty_skip_note() -> None:
    with pytest.raises(ValueError, match="未知槽位"):
        parse_slots([{"id": "not_a_slot"}], "systems_thinking")

    with pytest.raises(ValueError, match="必须写 note"):
        parse_slots([{"id": "possible_delays", "status": "skipped"}], "systems_thinking")


def test_parse_slots_rejects_filler_note() -> None:
    with pytest.raises(ValueError, match="不是可复核的判断"):
        build_analysis_checkpoint(
            method="systems_thinking",
            slots=[{"id": "possible_delays", "status": "skipped", "note": "不适用"}],
            complexity=COMPLEXITY_SIMPLE,
            judgement="这是一条有实质内容的判据，说明为什么不展开这些维度。",
        )


def test_simple_level_requires_judgement() -> None:
    with pytest.raises(ValueError, match="judgement"):
        build_analysis_checkpoint(
            method="systems_thinking",
            slots=[],
            complexity=COMPLEXITY_SIMPLE,
        )

    payload = build_analysis_checkpoint(
        method="systems_thinking",
        slots=[],
        complexity=COMPLEXITY_SIMPLE,
        judgement="单一已验证的直接原因，无需展开竞争解释与反馈回路。",
    )
    assert payload["coverage"]["ok"] is True
    assert payload["complexity"] == COMPLEXITY_SIMPLE


def test_moderate_level_requires_two_done_and_objection() -> None:
    with pytest.raises(ValueError, match="2 个槽位 done"):
        build_analysis_checkpoint(
            method="systems_thinking",
            slots=[{"id": "system_boundary", "status": "done", "note": "边界是重试链路"}],
            objections=["也可能只是上游抖动"],
            complexity=COMPLEXITY_MODERATE,
        )

    with pytest.raises(ValueError, match="objections"):
        build_analysis_checkpoint(
            method="systems_thinking",
            slots=[
                {"id": "system_boundary", "status": "done", "note": "边界是重试链路"},
                {"id": "key_factors", "status": "done", "note": "重试次数与队列深度"},
            ],
            complexity=COMPLEXITY_MODERATE,
        )

    payload = build_analysis_checkpoint(
        method="systems_thinking",
        slots=[
            {"id": "system_boundary", "status": "done", "note": "边界是重试链路"},
            {"id": "key_factors", "status": "done", "note": "重试次数与队列深度"},
        ],
        objections=["也可能只是上游配额抖动"],
        complexity=COMPLEXITY_MODERATE,
    )
    assert payload["coverage"]["ok"] is True
    assert payload["coverage"]["done"] == ["system_boundary", "key_factors"]


def test_deep_level_requires_almost_all_slots() -> None:
    contract = slots_for("systems_thinking")
    with pytest.raises(ValueError, match="deep 档至少"):
        build_analysis_checkpoint(
            method="systems_thinking",
            slots=[{"id": contract[0].id, "status": "done", "note": "只写了一条"}],
            objections=["一条反例"],
            complexity=COMPLEXITY_DEEP,
        )

    full = [
        {"id": slot.id, "status": "done", "note": f"{slot.label}已检验并写下结论"}
        for slot in contract[:-1]
    ]
    full.append({
        "id": contract[-1].id,
        "status": "skipped",
        "note": "这次没有跨周期数据，无法判断杠杆点",
    })
    payload = build_analysis_checkpoint(
        method="systems_thinking",
        slots=full,
        objections=["也可能只是上游配额抖动"],
        complexity=COMPLEXITY_DEEP,
    )
    assert payload["coverage"]["ok"] is True
    assert payload["coverage"]["missing"] == []


def test_outline_returns_method_slot_contract() -> None:
    tools = _tools("conv-slots", user_text="帮我做根因分析")
    created = _outline(tools)
    assert created["complexity"] == COMPLEXITY_DEEP
    assert [slot["id"] for slot in created["method_slots"]] == [
        slot.id for slot in slots_for("systems_thinking")
    ]
    assert "skipped 必须写清为什么不需要" in created["next"]


def test_checkpoint_cannot_downgrade_recorded_level() -> None:
    tools = _tools("conv-ratchet", user_text="帮我做根因分析")
    created = _outline(tools)
    rejected = json.loads(tools["submit_analysis_checkpoint"].invoke({
        "conclusion": "重试放大了排队",
        "slots": [],
        "complexity": "simple",
        "judgement": "想按简单问题处理",
        "outline_id": created["outline_id"],
    }))
    assert rejected["ok"] is False
    assert "deep 档" in rejected["error"]


def test_checkpoint_accepts_deep_when_slots_are_answered() -> None:
    tools = _tools("conv-deep-ok", user_text="帮我做根因分析")
    created = _outline(tools)
    contract = slots_for("systems_thinking")
    slots = [
        {"id": slot.id, "status": "done", "note": f"{slot.label}：已检验并记录结论"}
        for slot in contract[:-1]
    ]
    slots.append({
        "id": contract[-1].id,
        "status": "skipped",
        "note": "缺少跨周期数据，本次无法判断杠杆点",
    })
    payload = json.loads(tools["submit_analysis_checkpoint"].invoke({
        "conclusion": "重试放大了排队",
        "slots": slots,
        "objections": ["也可能只是上游配额抖动"],
        "outline_id": created["outline_id"],
    }))
    assert payload["ok"] is True
    assert payload["complexity"] == COMPLEXITY_DEEP
    assert len(payload["slots"]) == len(contract)


def test_legacy_checkpoint_without_new_fields_still_passes() -> None:
    """未使用新协议的旧调用不应被硬门挡住（逐步迁移）。"""
    payload = build_analysis_checkpoint(
        conclusion="单点原因，已确认",
        claims=[{"text": "日志只有一条失败路径", "kind": "fact"}],
    )
    assert payload["ok"] is True
    assert payload["strict"] is False
