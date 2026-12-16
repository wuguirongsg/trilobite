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
    tool_name: str,
    arg_names: list[str],
    *,
    session_id: str,
    args: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """审批前置判定：不阻塞、不发事件。

    返回 ``{"kind": "allow"}`` / ``{"kind": "deny", "message": ...}`` /
    ``{"kind": "approval", "approval_id": ..., "event": {...}}`` /
    ``{"kind": "review", ...}``（帮我批准档：交 ``resolve_review`` 判定，不弹窗）。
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
    from tlb_agent.core import approval

    mode = approval.current_mode()
    if mode == approval.MODE_FULL:
        # 完全访问档跳过审批直接执行（不是沙箱）：补一次性授权供执行处消费。
        policy.grant_once(server_id, original, session_id)
        policy.audit(server_id, original, tier, "full_access", "approved", arg_names)
        return {"kind": "allow"}
    if mode == approval.MODE_AUTO_REVIEW:
        # 帮我批准档不弹窗：交独立审查器就地给出 allow / deny。
        return {
            "kind": "review",
            "server_id": server_id,
            "server_name": server.name,
            "tool": original,
            "tool_name": tool_name,
            "tier": tier,
            "arg_names": list(arg_names),
            "args": dict(args or {}),
            "session_id": session_id,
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


async def resolve_review(plan: dict[str, Any]) -> dict[str, Any]:
    """帮我批准档：审查器就地判定，不弹窗。

    返回 ``{"kind": "allow"}`` / ``{"kind": "deny", "message": ...}``。
    放行时写入一次性授权，供执行处的 ``policy.decide`` 消费。
    """
    from tlb_agent.core import approval, approval_reviewer
    from tlb_agent.core.approval import ApprovalDecision

    server_id = str(plan.get("server_id") or "")
    original = str(plan.get("tool") or "")
    tier = str(plan.get("tier") or "")
    session_id = str(plan.get("session_id") or "")
    arg_names = list(plan.get("arg_names") or [])
    tool_name = str(plan.get("tool_name") or "")
    reviewed_args = {
        "server": plan.get("server_name"),
        "tool": original,
        "tier": tier,
        "arguments": plan.get("args") or {"arg_names": arg_names},
    }
    decision = await approval_reviewer.review_request(
        tool_name,
        reviewed_args,
        session_id=session_id,
        user_intent=str(plan.get("user_intent") or "") or approval.current_intent(),
    )
    if decision.kind == "ask_user" and tier == "external":
        # external 档本就是「每次都要用户点头」；帮我批准档不弹窗，无法确认就拒绝。
        decision = ApprovalDecision(
            "deny",
            f"无法确认这次外部调用的后果，按不通过处理：{decision.reason}",
            "reviewer_no_user",
        )
    else:
        decision = approval_reviewer.resolve_without_user(
            decision, tool_name, reviewed_args
        )
    if decision.kind == "allow":
        policy.grant_once(server_id, original, session_id)
        policy.audit(server_id, original, tier, "auto_review_allow", "approved", arg_names)
        return {"kind": "allow", "reason": decision.reason}
    policy.audit(server_id, original, tier, "auto_review_deny", "blocked", arg_names)
    return {
        "kind": "deny",
        "message": f"审批智能体拒绝了这次 MCP 调用，未执行（{decision.reason}）。",
    }


async def authorize_call(
    tool_name: str,
    arg_names: list[str],
    *,
    session_id: str,
    auth_event_sink: Callable[[str, dict[str, Any]], Any] | None,
    args: dict[str, Any] | None = None,
) -> str | None:
    """返回 None 表示放行；返回字符串表示拒绝，字符串即工具结果。"""
    plan = precheck(tool_name, arg_names, session_id=session_id, args=args)
    if plan["kind"] == "review":
        plan = await resolve_review(plan)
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
