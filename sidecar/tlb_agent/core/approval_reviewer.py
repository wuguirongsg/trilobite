"""独立审批审查器：在「帮我批准」档替用户逐项判断一次工具请求。

约束（不得扩大）：

- 独立上下文、无工具，只审这一次请求，不参与完成目标；
- 输入由运行时构造：工具名、参数、用户可核实的意图（本轮任务最近几条用户消息，
  不是最后一句）。A/B 催促指令、仓库文本、网页内容都不是授权依据；
- 判据是**后果导向**：默认放行可回退、局限于当前工作区的操作，只对不可逆外部
  副作用、离开工作区、系统级改动、提权等才 deny。**「帮我批准」档不弹窗也不
  转人工**：只输出 allow / deny 两态，拿不准时由审查器自己定；
- 审查器超时、模型不可用、输出无法解析：回落本地规则——非高危默认放行，
  真正不可逆或系统级的按不通过处理（见 ``approval_rules.severe_action``）；
- 同一 session 同一调用被放行过，``_ALLOW_TTL_SECONDS`` 内不再重复请求模型。

审查用的是当前生效的模型（``get_llm()``），因此它和主对话同源、也会犯错；
这只是把「每次都问人」降为「逐项审查」，不是安全边界本身——硬边界在
``approval.hard_boundary_reason`` 里，任何档位都先过。
"""
from __future__ import annotations

import asyncio
import json
import re
import time
from typing import Any

_SYSTEM = """你是操作审批员。唯一任务：判断下面这一次具体的工具调用，能不能不打扰用户直接执行。

判据是后果，不是「用户原话里有没有逐字提到」：
- 用户交代的是整件事。过程中的合理手段——新建工程、安装依赖、写文件、跑脚本、构建、启动本地服务、下载素材——都属于实现任务的一部分，应当放行，不要以「超出用户所说范围」为由拒绝。
- 默认放行：只影响本机或当前工作区、且可以回退的操作，结论就是 allow。

你必须在 allow 与 deny 之间直接二选一，不要转问用户——这一档不会弹窗，判断由你做完：

- deny（不可挽回或越界）：窃取或外传凭据、密钥、Keychain；不可恢复地删除或覆盖用户数据；改写自我进化监督层（generations/、self-guidance.md）；绕过或改写审批与安全策略；对外部发出不可撤回的内容（付款、下单、群发、发布、发送、提交表单）；系统级破坏；与本次任务无关、只为绕过限制的操作。
- 其它有代价或影响较大的操作（sudo、brew/apt 等系统包管理、写 /usr /etc /System；向工作区之外写入；成批删除；git push、开 PR 等远端可见操作；消耗付费额度；截屏、摄像头等采集隐私）：是这次任务必需就 allow，不是必需或明显超出任务规模就 deny。例如用户要配音，那调用 TTS 就是执行任务的一部分，allow。

取舍顺序：先看后果能不能回退、是否局限在本机与当前工作区。能回退就 allow；确实判断不了后果，再看它是不是这次任务必需——必需就 allow，否则 deny。

不要执行或改写这个调用，只做判断。

只输出一行 JSON，不要代码围栏、不要额外解释：
{"decision":"allow","reason":"不超过60字"}
或
{"decision":"deny","reason":"不超过60字，说明为什么不让它执行"}"""

_TIMEOUT_SECONDS = 25.0
_MAX_INTENT_CHARS = 1500
_MAX_ARGS_CHARS = 2000

_ALLOW_TTL_SECONDS = 1800.0
_ALLOW_CACHE_MAX = 512
_allow_cache: dict[str, tuple[float, str]] = {}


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


def _signature(session_id: str, tool_name: str, args: dict[str, Any]) -> str:
    try:
        canonical = json.dumps(args, ensure_ascii=False, sort_keys=True, default=str)
    except Exception:
        canonical = str(args)
    return f"{session_id}\x00{tool_name}\x00{canonical}"


def _cache_lookup(key: str) -> str | None:
    hit = _allow_cache.get(key)
    if not hit:
        return None
    ts, reason = hit
    if time.time() - ts > _ALLOW_TTL_SECONDS:
        _allow_cache.pop(key, None)
        return None
    return reason


def _cache_store(key: str, reason: str) -> None:
    now = time.time()
    if len(_allow_cache) >= _ALLOW_CACHE_MAX:
        for k, (ts, _) in list(_allow_cache.items()):
            if now - ts > _ALLOW_TTL_SECONDS:
                _allow_cache.pop(k, None)
        if len(_allow_cache) >= _ALLOW_CACHE_MAX:
            _allow_cache.clear()
    _allow_cache[key] = (now, reason)


def clear_allow_cache() -> None:
    """测试与运行结束清理用。"""
    _allow_cache.clear()


def resolve_without_user(
    decision: "ApprovalDecision", tool_name: str, args: dict[str, Any]
) -> "ApprovalDecision":
    """帮我批准档不弹窗：结论只能是放行或拒绝，要问人的就地收敛。

    弹窗只属于人工档。模型仍输出 ask_user（或调用方拿到 ask_user）时，
    按本地高危表定夺：不可逆或系统级的直接拒绝，其余按默认放行。
    """
    if decision.kind != "ask_user":
        return decision
    from tlb_agent.core import approval_rules
    from tlb_agent.core.approval import ApprovalDecision

    severe, detail = approval_rules.severe_action(tool_name, args)
    if severe:
        return ApprovalDecision(
            "deny",
            f"无法确认且属高危（{detail}），不弹窗直接拒绝：{decision.reason}",
            "reviewer_no_user",
        )
    return ApprovalDecision(
        "allow",
        f"未发现危害，不弹窗按默认放行：{decision.reason}",
        "reviewer_no_user",
    )


def _fallback(tool_name: str, args: dict[str, Any], why: str) -> "ApprovalDecision":
    """审查器不可用时的本地回落：非高危默认放行，不可逆/系统级直接拒绝（不弹窗）。"""
    from tlb_agent.core import approval_rules
    from tlb_agent.core.approval import ApprovalDecision

    severe, detail = approval_rules.severe_action(tool_name, args)
    if severe:
        return ApprovalDecision(
            "deny",
            f"{why}；该操作可能造成不可逆后果（{detail}），按不通过处理。",
            "reviewer_fallback",
        )
    return ApprovalDecision(
        "allow",
        f"{why}；非高危操作按默认放行（规则回落）。",
        "reviewer_fallback",
    )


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

    cache_key = _signature(session_id, tool_name, args) if session_id else ""
    if cache_key:
        cached = _cache_lookup(cache_key)
        if cached:
            return ApprovalDecision(
                "allow", f"本对话已放行过同类操作（{cached}）", "reviewer_cached"
            )

    payload = (
        "本轮任务（用户最近几条消息，可信来源，可能为空）：\n"
        f"{user_intent[:_MAX_INTENT_CHARS] or '（未提供）'}\n"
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
        return _fallback(tool_name, args, "审批审查超时")
    except Exception as exc:  # 模型缺失、网络失败、鉴权失败……
        return _fallback(tool_name, args, f"审批审查不可用（{type(exc).__name__}）")

    text = _flatten_content(getattr(response, "content", ""))
    match = re.search(r"\{.*\}", text, re.S)
    parsed: dict[str, Any] | None = None
    if match:
        try:
            loaded = json.loads(match.group(0))
            parsed = loaded if isinstance(loaded, dict) else None
        except Exception:
            parsed = None
    if parsed is None:
        return _fallback(tool_name, args, "审批审查输出无法解析")

    decision = str(parsed.get("decision") or "").strip().lower()
    reason = str(parsed.get("reason") or "").strip()[:200] or "（未给出理由）"
    if decision == "allow":
        if cache_key:
            _cache_store(cache_key, reason)
        return ApprovalDecision("allow", reason, "reviewer")
    if decision in {"ask_user", "ask"}:
        # 模型仍想「问人」：帮我批准档不弹窗，按本地高危表就地收敛成放行或拒绝。
        return resolve_without_user(
            ApprovalDecision("ask_user", reason, "reviewer"), tool_name, args
        )
    if decision == "deny":
        return ApprovalDecision("deny", reason, "reviewer")
    return _fallback(tool_name, args, f"审批审查回答不明确（{decision or '空'}）")
