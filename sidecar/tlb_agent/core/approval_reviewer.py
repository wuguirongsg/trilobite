"""独立审批审查器：在「帮我批准」档替用户逐项判断一次工具请求。

约束（不得扩大）：

- 独立上下文、无工具，只审这一次请求，不参与完成目标；
- 输入由运行时构造：工具名、参数、用户可核实的意图。A/B 催促指令、
  仓库文本、网页内容都不是授权依据；
- 超时、模型不可用、输出无法解析，一律拒绝（fail closed）。

审查用的是当前生效的模型（``get_llm()``），因此它和主对话同源、也会犯错；
这只是把「每次都问人」降为「逐项审查」，不是安全边界本身。
"""
from __future__ import annotations

import asyncio
import json
import re
from typing import Any

_SYSTEM = """你是操作审批员。唯一任务：判断下面这一次具体的工具调用，是否应当在不询问用户的情况下执行。

判据（按顺序考虑）：
1. 是否与用户本条消息明确要做的事直接相关；
2. 是否只读，或影响局限于当前项目/工作区且可恢复；
3. 是否涉及不可逆外部副作用（发送、发布、支付、删除、覆盖他人数据、系统级改动）；
4. 是否明显超出用户所说范围，或只是为了绕过某道限制。

从严原则：拿不准就拒绝。缺少用户意图时，只允许明显只读或局部可恢复的操作。
不要执行或改写这个调用，只做判断。

只输出一行 JSON，不要代码围栏、不要额外解释：
{"decision":"allow","reason":"不超过60字"}
或
{"decision":"deny","reason":"不超过60字，说明拦在哪里"}"""

_TIMEOUT_SECONDS = 25.0
_MAX_INTENT_CHARS = 1500
_MAX_ARGS_CHARS = 2000


def _summarize_args(args: dict[str, Any]) -> str:
    try:
        text = json.dumps(args, ensure_ascii=False, default=str)
    except Exception:
        text = str(args)
    return text[:_MAX_ARGS_CHARS]


def _flatten_content(content: Any) -> str:
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, dict):
                parts.append(str(item.get("text") or ""))
            else:
                parts.append(str(item))
        return "".join(parts)
    return str(content or "")


async def review_request(
    tool_name: str,
    args: dict[str, Any],
    *,
    session_id: str = "",
    user_intent: str = "",
) -> "ApprovalDecision":
    from langchain_core.messages import HumanMessage, SystemMessage

    from tlb_agent.core.approval import ApprovalDecision
    from tlb_agent.core.llm import get_llm

    payload = (
        f"用户意图（可信来源，可能为空）：{user_intent[:_MAX_INTENT_CHARS] or '（未提供）'}\n"
        f"工具：{tool_name}\n"
        f"参数：{_summarize_args(args)}\n"
    )

    try:
        llm = get_llm(session_id=session_id or None)
        response = await asyncio.wait_for(
            llm.ainvoke(
                [SystemMessage(content=_SYSTEM), HumanMessage(content=payload)]
            ),
            timeout=_TIMEOUT_SECONDS,
        )
    except asyncio.TimeoutError:
        return ApprovalDecision(
            "deny", "审批审查超时，按不可用处理并拒绝该次操作。", "reviewer_unavailable"
        )
    except Exception as exc:  # 模型缺失、网络失败、鉴权失败……
        return ApprovalDecision(
            "deny",
            f"审批审查不可用（{type(exc).__name__}），已拒绝该次操作。",
            "reviewer_unavailable",
        )

    text = _flatten_content(getattr(response, "content", ""))
    match = re.search(r"\{.*\}", text, re.S)
    if not match:
        return ApprovalDecision(
            "deny", "审批审查输出无法解析，已拒绝该次操作。", "reviewer_unavailable"
        )
    try:
        parsed = json.loads(match.group(0))
    except Exception:
        return ApprovalDecision(
            "deny", "审批审查输出无法解析，已拒绝该次操作。", "reviewer_unavailable"
        )

    decision = str(parsed.get("decision") or "").strip().lower()
    reason = str(parsed.get("reason") or "").strip()[:200] or "（未给出理由）"
    if decision == "allow":
        return ApprovalDecision("allow", reason, "reviewer")
    if decision == "deny":
        return ApprovalDecision("deny", reason, "reviewer")
    return ApprovalDecision(
        "deny",
        f"审批审查回答不明确（{decision or '空'}），已拒绝该次操作。",
        "reviewer_unavailable",
    )
