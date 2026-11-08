"""语音侧工具授权桥（REQ-204）。

语音链路走 ``/voice/dialogue`` 的 NDJSON 流，没有聊天 SSE 那条 ``auth_required``
通路，所以需要人工批准的工具调用在这里阻塞：先下发一条 ``auth_required`` 事件，
等用户在前端点按后由 ``/voice/auth/decision`` 唤醒等待方。

刻意不做的事：

- **不继承会话审批档位**。语音场景下 full 档会静默放行命令执行与截图，而用户此刻
  很可能不在看屏幕；"需要就必问"是这里唯一的口径。
- **不把用户口头话语当授权凭据**。ASR 会听错，模型也可能把一句"可以吧"当成同意，
  在不可撤回的操作上这等于自授权。
- **超时一律视为拒绝**，不放行、不重试，也不降级成"先做一半"。
"""

from __future__ import annotations

import asyncio
import logging
import secrets
from dataclasses import dataclass, field
from typing import Awaitable, Callable

logger = logging.getLogger(__name__)

#: 默认等待上限。语音对话是"人还在场"的场景，等太久不如让模型直接说没做成。
AUTH_TIMEOUT_SECONDS = 60.0


@dataclass
class _Pending:
    session_id: str
    event: asyncio.Event = field(default_factory=asyncio.Event)


class VoiceAuthBridge:
    """一次授权请求从下发到决策的完整生命周期。

    只保存"正在等的那几条"：决策拿到即删，会话关闭即清。没有历史、没有重放，
    所以晚到的决策不会把已经放弃的操作重新放行。
    """

    def __init__(self) -> None:
        self._pending: dict[str, _Pending] = {}
        self._decisions: dict[str, bool] = {}

    async def request(
        self,
        *,
        session_id: str,
        payload: dict,
        emit: Callable[[dict], Awaitable[None]],
        timeout: float = AUTH_TIMEOUT_SECONDS,
    ) -> bool:
        """下发授权请求并等待点按。返回 True 表示批准，其余一律视为未批准。"""
        auth_id = f"vauth-{secrets.token_hex(8)}"
        pending = _Pending(session_id=session_id)
        self._pending[auth_id] = pending
        try:
            await emit(
                {
                    "type": "auth_required",
                    "auth_id": auth_id,
                    "expires_in_ms": int(timeout * 1000),
                    **payload,
                }
            )
            await asyncio.wait_for(pending.event.wait(), timeout=timeout)
            return self._decisions.get(auth_id, False)
        except asyncio.TimeoutError:
            logger.info("voice auth timed out auth_id=%s", auth_id)
            return False
        finally:
            self._pending.pop(auth_id, None)
            self._decisions.pop(auth_id, None)

    def resolve(self, auth_id: str, approved: bool) -> bool:
        """回填决策。返回 False 表示这条请求已经超时、取消或不存在。"""
        pending = self._pending.get(auth_id)
        if pending is None:
            return False
        self._decisions[auth_id] = bool(approved)
        pending.event.set()
        return True

    def cancel_session(self, session_id: str) -> int:
        """会话取消或关闭时清掉待决请求，返回清理条数。

        唤醒等待方但**不写 decisions**：等待中的调用会读到 False，也就是未批准。
        先唤醒再丢弃，是为了让卡在授权上的那轮工具循环立刻收尾，而不是等到超时。
        """
        dropped = 0
        for auth_id, pending in list(self._pending.items()):
            if pending.session_id != session_id:
                continue
            self._pending.pop(auth_id, None)
            self._decisions.pop(auth_id, None)
            pending.event.set()
            dropped += 1
        if dropped:
            logger.info("voice auth cancelled session=%s count=%s", session_id, dropped)
        return dropped

    def pending_count(self, session_id: str) -> int:
        return sum(1 for item in self._pending.values() if item.session_id == session_id)
