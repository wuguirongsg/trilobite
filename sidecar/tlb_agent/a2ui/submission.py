"""L2 提交回合的准入判定：解析 → 查 surface → 比 revision → 幂等标识同源。

放这里而不是 core 的两个理由：
① 它要读 SurfaceStore（A2UI 的会话级状态）与 action 域；
② `core/models.py` 刻意不反向依赖 a2ui 包（`a2ui/__init__` 会连带导入 langchain，
   会成环），所以本模块用**鸭子类型**接收消息（只要求对象有 ``.role`` / ``.ui_action``），
   不 import core。

顺序是硬约束：**判定必须发生在 run 准入之前**。提交被拒时不能创建 run、不能执行任何
工具——否则"界面不成为授权旁路"只是被推迟一步（设计文档 §11.3）。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from tlb_agent.a2ui.action import UiAction, parse_ui_action
from tlb_agent.a2ui.store import SurfaceStore

#: 提交回合的 turn_id 前缀；turn_id 由幂等键确定性派生（见 submission_turn_id）
TURN_ID_PREFIX = "ui_action:"


def submission_turn_id(idempotency_key: str) -> str:
    """提交回合的 turn_id。

    "双击只执行一次"直接复用既有的 turn_id 准入去重（`core/chat_admission` 的
    `(conversation_id, turn_id)` 索引会返回原 run），不必再造一套账本；
    反过来说，随机 turn_id 必须被拒，否则等于绕过去重。
    """
    return f"{TURN_ID_PREFIX}{idempotency_key}"


@dataclass(frozen=True)
class SubmissionOutcome:
    kind: str  # "none"（本回合不是提交）| "ok" | "rejected"
    reason: str = ""
    action: UiAction | None = None


def last_submission_payload(messages: Any) -> dict | None:
    """本回合的提交载荷 = 最后一条用户消息上的结构化字段。"""
    for message in reversed(list(messages or [])):
        if getattr(message, "role", "") != "user":
            continue
        payload = getattr(message, "ui_action", None)
        return payload if isinstance(payload, dict) else None
    return None


def _first_error(errors: list[dict[str, str]]) -> str:
    for error in errors:
        message = error.get("message") if isinstance(error, dict) else str(error)
        if message:
            return f"这次提交没有执行：{message}"
    return "这次提交没有执行：提交内容不合法。"


def resolve_submission(conversation_id: str, messages: Any, turn_id: str = "") -> SubmissionOutcome:
    """判定本回合是否放行。

    返回 ``rejected`` 时，调用方必须**不创建 run**：拒绝路径上不能有半次执行。
    """
    payload = last_submission_payload(messages)
    if payload is None:
        return SubmissionOutcome(kind="none")

    action, errors = parse_ui_action(payload)
    if action is None:
        return SubmissionOutcome(kind="rejected", reason=_first_error(errors))

    record = SurfaceStore.get().get_record(conversation_id, action.surface_id)
    if record is None:
        return SubmissionOutcome(
            kind="rejected",
            reason=(
                f"这次提交没有执行：界面已失效（本对话里找不到 surface {action.surface_id}），"
                "请让 Agent 重新生成界面后再提交。"
            ),
        )

    current = int(record.get("revision") or 0)
    if current != action.revision:
        return SubmissionOutcome(
            kind="rejected",
            reason=(
                f"这次提交没有执行：界面已更新（修订 {action.revision} → {current}），"
                "请按最新界面重新确认。"
            ),
        )

    if turn_id != submission_turn_id(action.idempotency_key):
        return SubmissionOutcome(
            kind="rejected",
            reason=(
                "这次提交没有执行：幂等标识与内容不一致"
                "（提交回合的 turn_id 必须由幂等键派生，否则双击去重会失效）。"
            ),
        )

    return SubmissionOutcome(kind="ok", action=action)
