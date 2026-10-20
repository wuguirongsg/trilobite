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
    followup_complexity,
    max_complexity,
    parse_slots,
    resolve_level,
    signal_hint,
    slots_for,
    wants_simplified,
)
from tlb_agent.analysis.outline import AnalysisOutlineStore


def _tools(conversation_id: str, user_text: str = ""):
    AnalysisOutlineStore.reset()
    return {tool.name: tool for tool in build_analysis_tools(conversation_id, user_text=user_text)}


def _outline(tools, method: str = "systems_thinking", complexity: str = ""):
    request = {
        "method": method,
        "title": "延迟放大",
        "steps": [
            {"id": "s1", "title": "界定系统", "purpose": "边界与变量"},
            {"id": "s2", "title": "对打假设", "purpose": "竞争性解释"},
        ],
    }
    if complexity:
        request["complexity"] = complexity
    return json.loads(tools["submit_analysis_outline"].invoke(request))


def test_signal_hint_reads_wording_without_locking_level() -> None:
    assert signal_hint("帮我做个根因分析") == COMPLEXITY_DEEP
    assert signal_hint("这个功能要不要保留，帮我评估一下") == COMPLEXITY_MODERATE
    assert signal_hint("帮我把这个文件转成 csv") == COMPLEXITY_SIMPLE


def test_wants_simplified_and_followup_are_recognised() -> None:
    assert wants_simplified("简单说说就行，别展开") is True
    assert wants_simplified("帮我做个根因分析") is False
    assert followup_complexity("再想想，还有别的原因吗") == COMPLEXITY_MODERATE
    assert followup_complexity("帮我转 csv") is None
    # 日常转折/惊讶不该被当成「要求更深入」，否则几乎每次反驳都会升档。
    assert followup_complexity("可是这个成本太高了") is None
    assert followup_complexity("真的吗？") is None


def test_resolve_level_defaults_to_simple_without_declaration() -> None:
    """关键词不参与定档：模型不声明就是 simple，措辞只作提示。"""
    level, trigger = resolve_level(declared=None, recorded=None)
    assert level == COMPLEXITY_SIMPLE
    assert trigger == "default"


def test_resolve_level_prefers_facts_over_declaration() -> None:
    level, trigger = resolve_level(
        declared=COMPLEXITY_SIMPLE,
        fact=COMPLEXITY_MODERATE,
    )
    assert level == COMPLEXITY_MODERATE
    assert trigger == "fact"


def test_resolve_level_user_simplify_overrides_everything() -> None:
    level, trigger = resolve_level(
        declared=COMPLEXITY_DEEP,
        recorded=COMPLEXITY_DEEP,
        fact=COMPLEXITY_MODERATE,
        simplified=True,
    )
    assert level == COMPLEXITY_SIMPLE
    assert trigger == "user-simplify"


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
    created = _outline(tools, complexity=COMPLEXITY_DEEP)
    assert created["complexity"] == COMPLEXITY_DEEP
    assert created["trigger"] == "declared"
    assert [slot["id"] for slot in created["method_slots"]] == [
        slot.id for slot in slots_for("systems_thinking")
    ]
    assert "skipped 必须写清为什么不需要" in created["next"]


def test_outline_without_declaration_does_not_lock_on_keywords() -> None:
    """本次改动的核心：措辞命中深信号也不再自动定档，只提示。"""
    tools = _tools("conv-hint-only", user_text="帮我做根因分析")
    created = _outline(tools)
    assert created["complexity"] == COMPLEXITY_SIMPLE
    assert created["trigger"] == "default"
    # 提示仍在，但明确「提及不等于要求」，由模型决定要不要采纳
    assert "也可能只是顺带提到" in created["next"]
    assert "不要仅因出现该词就升档" in created["next"]


def test_user_simplify_downgrades_even_for_deep_wording() -> None:
    tools = _tools("conv-simplify", user_text="简单说说，帮我做个根因分析")
    created = _outline(tools, complexity=COMPLEXITY_DEEP)
    assert created["complexity"] == COMPLEXITY_SIMPLE
    assert created["trigger"] == "user-simplify"


def test_followup_raises_level_post_hoc() -> None:
    tools = _tools("conv-followup", user_text="再想想，还有别的原因吗")
    created = _outline(tools)
    assert created["complexity"] == COMPLEXITY_MODERATE
    assert created["trigger"] == "followup"


def test_checkpoint_cannot_downgrade_recorded_level() -> None:
    tools = _tools("conv-ratchet", user_text="帮我做根因分析")
    created = _outline(tools, complexity=COMPLEXITY_DEEP)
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
    created = _outline(tools, complexity=COMPLEXITY_DEEP)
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
    assert payload["trigger"] == "recorded"
    assert len(payload["slots"]) == len(contract)


def test_legacy_checkpoint_without_new_fields_still_passes() -> None:
    """未使用新协议的旧调用不应被硬门挡住（逐步迁移）。"""
    payload = build_analysis_checkpoint(
        conclusion="单点原因，已确认",
        claims=[{"text": "日志只有一条失败路径", "kind": "fact"}],
    )
    assert payload["ok"] is True
    assert payload["strict"] is False
