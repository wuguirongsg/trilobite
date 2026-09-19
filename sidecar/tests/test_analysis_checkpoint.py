import json

from tlb_agent.analysis.checkpoint import (
    ANALYSIS_TOOLS,
    build_analysis_checkpoint,
    submit_analysis_checkpoint,
)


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
    )

    assert payload["ok"] is True
    assert payload["checkpoint_id"]
    assert payload["method"] == "systems_thinking"
    assert payload["claims"][0] == {"text": "请求在重试后叠加", "kind": "fact"}
    assert payload["claims"][1]["kind"] == "inference"
    assert payload["evidence"][0]["source"] == "consult_world"
    assert payload["objections"] == ["也可能只是上游配额抖动"]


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


def test_submit_analysis_checkpoint_tool_returns_json() -> None:
    raw = submit_analysis_checkpoint.invoke({
        "conclusion": "先验证重试回路",
        "claims": [{"text": "重试放大了排队", "kind": "inference"}],
    })
    payload = json.loads(raw)
    assert payload["ok"] is True
    assert payload["conclusion"] == "先验证重试回路"
    assert {tool.name for tool in ANALYSIS_TOOLS} == {"submit_analysis_checkpoint"}
