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
    if mode == MODE_AUTO_REVIEW:
        from tlb_agent.core.approval_reviewer import review_request

        return await review_request(
            tool_name, args, session_id=session_id, user_intent=user_intent
        )
    return ApprovalDecision("ask_user", "需要你在授权窗中决定", "user_pending")
