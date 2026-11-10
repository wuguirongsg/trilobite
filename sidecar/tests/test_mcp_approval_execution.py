"""MCP 审批通过后必须真正执行工具。

真实缺陷：MCP 审批分支只把结果写进 ``approved_mcp``，没有同步给统一执行判定
使用的 ``approved``（分支前默认 False）。于是用户点「始终允许」时：

- 策略层写审计 ``user_always``、grants 落盘、``wait_auth`` 返回 True；
- 执行前的 ``elif not approved`` 仍按 False 判定，工具根本没跑，
  输出「用户拒绝了执行授权，该操作已取消。」

只有已授权过（grants 命中走 allow 分支）的工具不受影响，所以表现为
「同一个服务有的工具能用、第一次用的工具每次都被拒」。
"""

from __future__ import annotations

import inspect

import pytest


def test_mcp_approval_branch_syncs_approved_flag() -> None:
    """MCP 审批分支必须把 approved_mcp 同步给 approved。"""
    from tlb_agent.agents import research_agent

    source = inspect.getsource(research_agent)
    anchor = 'mcp_denial = mcp_gate.finalize(plan["approval_id"], approved_mcp)'
    idx = source.find(anchor)
    assert idx > 0, "未找到 MCP 审批收尾调用，测试需随实现同步更新"

    tail = source[idx : idx + 500]
    assert "approved = approved_mcp" in tail, (
        "MCP 审批分支必须写 approved = approved_mcp；"
        "否则统一执行判定的 `elif not approved` 会把用户允许判成拒绝"
    )


def test_mcp_allow_branch_still_sets_approved() -> None:
    """precheck 直接放行（grants 命中）时仍要设 approved = True。"""
    from tlb_agent.agents import research_agent

    source = inspect.getsource(research_agent)
    idx = source.find('elif plan["kind"] == "deny":')
    assert idx > 0
    tail = source[idx : idx + 400]
    assert "approved = True" in tail


def test_gate_finalize_returns_none_on_approval(monkeypatch) -> None:
    """finalize 在允许时返回 None（由调用方继续执行），不是拒绝文案。"""
    from tlb_agent.mcp import gate, policy

    monkeypatch.setattr(policy, "pending_approval", lambda _aid: None)
    assert gate.finalize("aid-approved", True) is None
    assert "拒绝" in str(gate.finalize("aid-denied", False))
