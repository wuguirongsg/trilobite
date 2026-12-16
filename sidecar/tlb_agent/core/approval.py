"""执行审批三档：一次需要授权的工具调用由谁来决定。

档位只有三个可信来源：Host 会话配置（sidecar 只读）、用户在界面上的选择
（经 Host 落盘）、以及缺省的 ``user``。模型输出、网页/仓库文本、请求体字段
与 A/B 内部指令都不能改档——本模块刻意不从 ``req`` 上读任何模式字段。

职责边界：

- 本模块：归一化、确定性硬边界、按档位分流；
- ``auth_gate``：人工档的阻塞等待（历史行为，保持不变）；
- ``approval_reviewer``：帮我批准档的独立审查。

拆开是为了让硬边界不依赖任何模型判断：无论用户选哪一档，先过硬边界。
"""
from __future__ import annotations

import asyncio
import re
from contextvars import ContextVar, Token
from dataclasses import dataclass
from typing import Any

MODE_USER = "user"
MODE_AUTO_REVIEW = "auto_review"
MODE_FULL = "full"
MODES = (MODE_USER, MODE_AUTO_REVIEW, MODE_FULL)

#: 当前回合冻结的档位。run 开始时绑定一次；运行中改档只影响下一次运行。
_mode_var: ContextVar[str | None] = ContextVar("tlb_approval_mode", default=None)


def normalize_mode(raw: Any) -> str:
    """任何异常输入都收敛到最保守的 ``user``。"""
    return raw if isinstance(raw, str) and raw in MODES else MODE_USER


def bind_mode(mode: Any) -> Token:
    return _mode_var.set(normalize_mode(mode))


def reset_mode(token: Token) -> None:
    _mode_var.reset(token)


def current_mode() -> str:
    return normalize_mode(_mode_var.get())


#: 本轮任务的「用户意图」范围：最近几条用户消息，而不是最后一句。
#: 主循环在 run 开始时绑定一次；嵌套工具调用没有 req 可用，靠它拿到同一份范围，
#: 避免用户只说一句「继续」时，后续每一步都被判成超出范围。
_intent_var: ContextVar[str] = ContextVar("tlb_approval_intent", default="")


def build_intent_text(
    messages: Any,
    *,
    max_turns: int = 6,
    turn_chars: int = 400,
    max_chars: int = 1500,
) -> str:
    """把对话里最近几条用户消息拼成审批审查能看到的任务范围。"""
    turns: list[str] = []
    for msg in messages or []:
        role = getattr(msg, "role", None)
        content = getattr(msg, "content", None)
        if role is None and isinstance(msg, dict):
            role = msg.get("role")
            content = msg.get("content")
        if role != "user":
            continue
        text = str(content or "").strip()
        if not text:
            continue
        turns.append(text if len(text) <= turn_chars else text[:turn_chars] + "…")
    if not turns:
        return ""
    return "\n".join(turns[-max_turns:])[-max_chars:]


def bind_intent(text: str) -> Token:
    return _intent_var.set(str(text or ""))


def reset_intent(token: Token) -> None:
    _intent_var.reset(token)


def current_intent() -> str:
    return _intent_var.get() or ""


# --- 不可越过的硬边界 -------------------------------------------------------
#
# 这是**确定性文本检查**，不是沙箱：它挡住明显的凭据读取与监督层改写，
# 但挡不住等价手法的绕过。真正的隔离仍是 planned 的受限 worker。
_SCRIPT_TOOLS = frozenset(
    {"shell_exec", "shell_exec_global", "python_repl", "start_python_job"}
)

_HARD_BOUNDARY: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(
            r"library/keychains|security\s+(?:find|dump)-(?:generic|internet)-password",
            re.I,
        ),
        "读取系统凭据存储",
    ),
    (
        re.compile(r"\.ssh/(?:id_[a-z0-9_]+|authorized_keys)", re.I),
        "读取或改写 SSH 密钥",
    ),
    (
        re.compile(
            r"(?:>|>>|\btee\b|sed\s+-i|\brm\b|\bmv\b|\bcp\b)[^\n]{0,120}"
            r"\.trilobite-dev/(?:generations|self-guidance\.md)",
            re.I,
        ),
        "改写自我进化的监督层状态",
    ),
)


def _script_text(tool_name: str, args: dict) -> str:
    if tool_name not in _SCRIPT_TOOLS:
        return ""
    keys = ("command", "code", "cwd", "dest", "url")
    return "\n".join(str(args.get(k) or "") for k in keys if args.get(k))


def hard_boundary_reason(tool_name: str, args: dict) -> str | None:
    """返回拒绝理由；``None`` 表示未触及硬边界（不代表已批准）。"""
    text = _script_text(tool_name, args)
    if not text:
        return None
    for pattern, reason in _HARD_BOUNDARY:
        if pattern.search(text):
            return reason
    return None


@dataclass(frozen=True)
class ApprovalDecision:
    """一次审批的结论。

    ``kind``：``allow`` 执行 / ``deny`` 拒绝 / ``ask_user`` 转人工等待。
    ``source`` 用于前端与账本区分是谁做的判断，缺了就没法回看是谁放的行。
    """

    kind: str
    reason: str
    source: str

    @property
    def approved(self) -> bool:
        return self.kind == "allow"


async def prepare_run_mode(req: Any) -> str:
    """一个 run 只解析一次档位；Host 不可用时回落 user，绝不因此放开权限。"""
    cached = getattr(req, "_run_approval_mode", None)
    if isinstance(cached, str) and cached in MODES:
        return cached
    session_id = str(getattr(req, "session_id", "") or "").strip()
    mode = MODE_USER
    if session_id:
        from tlb_agent.core import host_client

        try:
            raw = await asyncio.to_thread(
                host_client.get_conversation_approval_mode, session_id
            )
            mode = normalize_mode(raw)
        except Exception:
            mode = MODE_USER
    setattr(req, "_run_approval_mode", mode)
    return mode


def _schedule_grant(
    tool_name: str, args: dict, session_id: str
) -> ApprovalDecision | None:
    """日程已显式授权的「可撤回写入」：不必再逐项过审查器。

    三个条件全部成立才会放行，缺一个就交回原路径：

    1. 会话属于某条 ``autonomy=auto`` 的日程（``agent_schedule.authority``）；
    2. 动作类型在这条日程的 ``allowed_actions`` 里，且属于固定白名单；
    3. ``approval_rules.recoverable_intent`` 能确认目标可撤回（草稿、暂存这类），
       拿不到目标文字或目标像发布/群发/下单/支付的，一律不算。

    第 3 条是关键：日程授权说明的是「这件事用户已经交代给我」，不是「碰什么都
    可以」。发出去收不回来的动作仍然要走原来的审批。
    """
    from tlb_agent.core import approval_rules
    from tlb_agent.core.agent_schedule import authority

    action = authority.action_for(tool_name, args)
    if not action:
        return None
    scope = authority.scope_for_session(session_id)
    if scope is None or not scope.allows(action):
        return None
    recoverable = approval_rules.recoverable_intent(tool_name, args)
    if not recoverable:
        return None
    return ApprovalDecision(
        "allow",
        f"日程 {scope.schedule_id} 已授权 {action}，且{recoverable}",
        "schedule_scope",
    )


async def decide(
    tool_name: str,
    args: dict,
    *,
    session_id: str,
    user_intent: str = "",
) -> ApprovalDecision:
    """统一决策入口：先硬边界，再按当前冻结档位分流。"""
    reason = hard_boundary_reason(tool_name, args)
    if reason:
        return ApprovalDecision(
            "deny",
            f"该操作触及不可越过的监督边界（{reason}），任何档位都不会执行。",
            "hard_boundary",
        )
    mode = current_mode()
    if mode == MODE_FULL:
        return ApprovalDecision(
            "allow", "完全访问档：跳过审批直接执行（不是沙箱）", "full_access"
        )
    granted = _schedule_grant(tool_name, args, session_id)
    if granted is not None:
        return granted
    if mode == MODE_AUTO_REVIEW:
        from tlb_agent.core.approval_reviewer import (
            resolve_without_user,
            review_request,
        )

        reviewed = await review_request(
            tool_name,
            args,
            session_id=session_id,
            user_intent=user_intent or current_intent(),
        )
        # 帮我批准档绝不弹窗：任何来源返回的 ask_user 都在这里收敛成放行或拒绝。
        return resolve_without_user(reviewed, tool_name, args)
    return ApprovalDecision("ask_user", "需要你在授权窗中决定", "user_pending")
