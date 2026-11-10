"""MCP 工具调用的审批闸门（REQ-MCP-03 / REQ-MCP-05）。

复用既有 ``auth_required`` 事件与 ``request_auth`` 阻塞：
- 策略放行 → 返回 None，调用方照常执行；
- 需要审批 → 发出 ``auth_required``（带 mcp 字段，供前端渲染 本会话/始终 选项），
  阻塞等待；用户决定经 ``/auth/{id}/decision`` 写入策略（见 policy.resolve_approval）；
- 拒绝 / 超时 / 无法请求授权 → 返回拒绝说明字符串，工具不执行。
"""

from __future__ import annotations

from typing import Any, Callable

from tlb_agent.core.auth_gate import begin_auth, request_auth, wait_auth
from tlb_agent.mcp import adapter, policy, store

MCP_TOOL_PREFIX = "mcp_"


def is_mcp_tool(tool_name: str) -> bool:
    return tool_name.startswith(MCP_TOOL_PREFIX) and adapter.lookup_tool(tool_name) is not None


def precheck(
    tool_name: str, arg_names: list[str], *, session_id: str
) -> dict[str, Any]:
    """审批前置判定：不阻塞、不发事件。

    返回 ``{"kind": "allow"}`` / ``{"kind": "deny", "message": ...}`` /
    ``{"kind": "approval", "approval_id": ..., "event": {...}}``。
    调用方负责把 ``event`` 作为 ``auth_required`` 发出，再用 ``finalize`` 收尾。
    """
    entry = adapter.lookup_tool(tool_name)
    if entry is None:
        return {"kind": "deny", "message": "MCP 工具未注册或服务已移除，未执行。"}
    server_id, original = entry
    server = store.get_server(server_id)
    decision, tier = policy.decide(server, original, session_id, consume=False)
    if decision == "allow":
        return {"kind": "allow"}
    if decision == "deny":
        policy.audit(server_id, original, tier, "deny", "blocked", arg_names)
        return {
            "kind": "deny",
            "message": f"服务「{server.name}」当前不可用（状态：{server.status}），未执行。",
        }
    approval_id = policy.request_approval(server, original, tier, session_id)
    policy.audit(server_id, original, tier, "need_approval", "pending", arg_names)
    read_tier = tier == "read"
    return {
        "kind": "approval",
        "approval_id": approval_id,
        "event": {
            "request_id": approval_id,
            "name": tool_name,
            "detail": f"MCP · {server.name} · {original}（{tier} 档）",
            "mcp": {
                "tier": tier,
                "server_name": server.name,
                "tool": original,
                "allow_session": read_tier,
                "allow_always": read_tier,
            },
        },
    }


def finalize(approval_id: str, approved: bool) -> str | None:
    """审批结束后收尾：超时/异常时把审批按拒绝出队。返回拒绝说明或 None。"""
    if policy.pending_approval(approval_id) is not None:
        policy.resolve_approval(approval_id, "deny")
    return None if approved else "用户拒绝了执行授权，该操作已取消。"


async def authorize_call(
    tool_name: str,
    arg_names: list[str],
    *,
    session_id: str,
    auth_event_sink: Callable[[str, dict[str, Any]], Any] | None,
) -> str | None:
    """返回 None 表示放行；返回字符串表示拒绝，字符串即工具结果。"""
    plan = precheck(tool_name, arg_names, session_id=session_id)
    if plan["kind"] == "allow":
        return None
    if plan["kind"] == "deny":
        return str(plan["message"])
    if auth_event_sink is None:
        policy.resolve_approval(plan["approval_id"], "deny")
        return "当前运行无法请求用户授权，该操作已取消。"
    waiter = begin_auth(plan["approval_id"])
    auth_event_sink("auth_required", plan["event"])
    approved = await wait_auth(waiter, plan["approval_id"])
    return finalize(plan["approval_id"], approved)
