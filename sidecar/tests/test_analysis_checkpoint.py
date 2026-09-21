import json

from tlb_agent.analysis.checkpoint import (
    ANALYSIS_TOOLS,
    build_analysis_checkpoint,
    build_analysis_tools,
)
from tlb_agent.analysis.outline import AnalysisOutlineStore, build_analysis_outline


def test_build_analysis_checkpoint_normalizes_claims_and_evidence() -> None:
    payload = build_analysis_checkpoint(
        conclusion="反馈回路比单点故障更能解释延迟放大",
        claims=[
            {"text": "请求在重试后叠加", "kind": "fact"},
            "可能存在库存对账延迟",
        ],
        evidence=[{"text": "近 7 天 p99 与重试次数同向上升", "source": "consult_world"}],
        objections=["也可能只是上游配额抖动"],
        unresolved_questions=["重试是否在网关层关闭"],
        method="systems_thinking",
        uncovered_steps=["未核实网关配置"],
    )

    assert payload["ok"] is True
    assert payload["checkpoint_id"]
    assert payload["method"] == "systems_thinking"
    assert payload["claims"][0] == {"text": "请求在重试后叠加", "kind": "fact"}
    assert payload["claims"][1]["kind"] == "inference"
    assert payload["evidence"][0]["source"] == "consult_world"
    assert payload["objections"] == ["也可能只是上游配额抖动"]
    assert payload["uncovered_steps"] == ["未核实网关配置"]


def test_build_analysis_checkpoint_rejects_empty_and_bad_kind() -> None:
    try:
        build_analysis_checkpoint()
        raise AssertionError("empty checkpoint should fail")
    except ValueError as exc:
        assert "不能为空" in str(exc)

    try:
        build_analysis_checkpoint(claims=[{"text": "x", "kind": "guess"}])
        raise AssertionError("bad kind should fail")
    except ValueError as exc:
        assert "kind" in str(exc)


def test_build_analysis_checkpoint_accepts_uncovered_steps_only() -> None:
    """只填 uncovered_steps 也应视为非空检查点（此前被漏掉，会产出全空快照）。"""
    payload = build_analysis_checkpoint(uncovered_steps=["s3 尚未取证"])
    assert payload["ok"] is True
    assert payload["uncovered_steps"] == ["s3 尚未取证"]


def test_analysis_outline_and_step_progress() -> None:
    AnalysisOutlineStore.reset()
    tools = {tool.name: tool for tool in build_analysis_tools("conv-outline")}
    created = json.loads(tools["submit_analysis_outline"].invoke({
        "method": "systems_thinking",
        "title": "重试延迟",
        "steps": [
            {"id": "s1", "title": "界定系统", "purpose": "边界和变量"},
            {"id": "s2", "title": "对打假设", "purpose": "竞争性解释"},
            {"id": "s3", "title": "检查反馈", "purpose": "延迟与放大"},
        ],
    }))
    assert created["ok"] is True
    assert created["total"] == 3
    assert created["completed"] == 0

    marked = json.loads(tools["mark_analysis_step"].invoke({
        "outline_id": created["outline_id"],
        "step_id": "s1",
        "summary": "系统是客户端重试与下游队列",
    }))
    assert marked["completed"] == 1
    assert marked["steps"][0]["status"] == "completed"

    checkpoint = json.loads(tools["submit_analysis_checkpoint"].invoke({
        "conclusion": "重试放大了排队",
        "claims": [{"text": "重试叠加", "kind": "inference"}],
        "outline_id": created["outline_id"],
        "uncovered_steps": ["s3 尚未取证"],
    }))
    assert checkpoint["ok"] is True
    assert checkpoint["outline"]["completed"] == 1


def test_analysis_outline_rejects_one_step() -> None:
    try:
        build_analysis_outline(
            method="systems_thinking",
            title="太短",
            steps=[{"title": "只有一步"}],
        )
        raise AssertionError("one step should fail")
    except ValueError as exc:
        assert "2" in str(exc)


def test_catalog_analysis_tools_include_outline() -> None:
    assert {tool.name for tool in ANALYSIS_TOOLS} == {
        "submit_analysis_outline",
        "mark_analysis_step",
        "submit_analysis_checkpoint",
    }
