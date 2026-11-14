"""应用动作的来源身份：让同一次工具调用的 actionId 在重试时保持稳定。

设计依据：`docs/design/2026-11-13-app-self-operation.md` 6.4-1。原方案假设工具层能拿到
`runId + toolCallId`，但 LangChain 工具的签名里两者都不可见（只有业务参数）。因此改由
运行循环在调用工具前把运行身份注入 ContextVar，工具构造动作时读它派生 ID。

稳定边界（实测结论）：
- 同一进程、同一次工具调用内稳定；`asyncio.gather` 并发时每个 Task 持有独立上下文副本，
  互不覆盖。
- 跨进程重放不重跑模型，只按原记录查同一 ID，所以不需要跨进程复现同一个 actionId。
- 没有运行身份时（语音通道直接构造动作、或单测直接调用）退化为随机 ID，并在返回里
  明确标注 `idSource="random"`，不假装具备幂等性。
"""

from __future__ import annotations

import hashlib
import json
import os
import time
import uuid
from contextvars import ContextVar
from typing import Any

# 固定命名空间。改动它会让按同规则重建的历史 actionId 全部失配，务必保持不变。
_NAMESPACE = uuid.UUID("1f5f0f1e-6c5a-4d3a-9d0e-8a7c3b2e5d41")

_state: ContextVar[dict[str, Any] | None] = ContextVar("app_action_origin", default=None)


def bind(run_id: str, call_id: str) -> Any:
    """在工具执行前绑定本轮运行身份，返回用于恢复的 token。"""
    return _state.set({"run_id": run_id or "", "call_id": call_id or ""})


def reset(token: Any) -> None:
    """恢复绑定前的上下文，避免串到下一次工具调用。"""
    _state.reset(token)


def current_call() -> dict[str, Any] | None:
    """返回当前绑定的运行身份（供诊断与测试使用）。"""
    return _state.get()


def _args_fingerprint(args: dict[str, Any] | None) -> str:
    try:
        raw = json.dumps(args or {}, ensure_ascii=False, sort_keys=True, default=str)
    except Exception:
        raw = repr(args)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def action_identity(
    action_type: str, args: dict[str, Any] | None = None
) -> tuple[str, str, str]:
    """返回 ``(action_id, idempotency_key, id_source)``。

    ``id_source`` 为 ``"run"`` 时 ID 由运行身份派生，同一次工具调用重试会得到同一个值；
    为 ``"random"`` 时说明没有运行身份，调用方不得据此声称幂等。

    seed 里带 args 指纹：同一次调用内构造多个不同类型的动作不会碰撞，而参数完全相同的
    重复构造会被视为同一意图——这正是幂等需要的行为。
    """
    state = _state.get()
    call_id = (state or {}).get("call_id") or ""
    if not call_id:
        return str(uuid.uuid4()), str(uuid.uuid4()), "random"

    seed = "|".join(
        [
            str((state or {}).get("run_id") or ""),
            call_id,
            action_type,
            _args_fingerprint(args),
        ]
    )
    return (
        str(uuid.uuid5(_NAMESPACE, seed)),
        str(uuid.uuid5(_NAMESPACE, "idem|" + seed)),
        "run",
    )


_INTENTS_DIRNAME = "app-action-intents"


def _persist_intent(state: dict[str, Any], record: dict[str, Any]) -> bool:
    """把意图写到可持久化的载体，返回是否确认写入。

    两条通道，都不新建数据库或表：

    - companion 运行有 sqlite 事件账本（`ChatRunStore`），直接追加事件；
    - 普通 `/chat` **没有**可追加的运行账本（`RunTraceRecorder` 只在结束时写一份摘要），
      因此落到 scratch 下按 run_id 分文件的 append-only JSONL，写完 flush + fsync。

    这么分的依据是实测：`current_execution()` 只在 companion 通道被 `bind_execution` 设置。
    """
    run_id = str(state.get("run_id") or "")
    scope = None
    try:
        from tlb_agent.core.companion_goal_phases import current_execution

        scope = current_execution()
    except Exception:
        scope = None

    if scope is not None and str(getattr(scope, "run_id", "") or "") == run_id:
        from tlb_agent.core.chat_run_supervisor import ChatRunStore

        ChatRunStore(scope.db_path).append_event(run_id, record)
        return True

    from tlb_agent.core.paths import scratch_dir

    directory = scratch_dir() / _INTENTS_DIRNAME
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{run_id or 'unknown'}.jsonl"
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False) + "\n")
        handle.flush()
        os.fsync(handle.fileno())
    return True


def record_intent(action: dict[str, Any]) -> str:
    """提交前把动作意图落盘，返回 ``recorded`` / ``unavailable`` / ``failed``。

    ``failed`` 表示没拿到持久化确认，调用方**不得**提交：否则「先记账再发」不成立，
    重连后无法证明这个动作是自己发过的，只能靠猜。
    ``unavailable`` 表示当前没有运行身份（语音通道、直接调用），此时不写也不拦，
    但回执里会如实标注，不假装已经记账。
    """
    state = _state.get()
    if not state or not state.get("call_id"):
        return "unavailable"
    record = {
        "type": "app_action_intent",
        "runId": state.get("run_id") or "",
        "callId": state.get("call_id") or "",
        "actionId": action.get("id"),
        "idempotencyKey": action.get("idempotencyKey"),
        "actionType": action.get("actionType"),
        "projectId": action.get("projectId"),
        "payloadFingerprint": _args_fingerprint(
            {"actionType": action.get("actionType"), "args": action.get("args")}
        ),
        "schemaVersion": action.get("schemaVersion"),
        "recordedAt": time.time(),
    }
    try:
        return "recorded" if _persist_intent(state, record) else "failed"
    except Exception:
        return "failed"
