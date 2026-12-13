"""日程执行的 ReAct 轨迹记录（REQ-326）。

日程执行本来就走 ``observe_chat``（与主智能体同一个内核），但它把事件流
读出来后就地丢弃，只把 ``MAX_TOOL_CALLS`` 截断后的工具摘要塞进
``agent_schedule_runs.detail_json``。结果是用户只能看到一行摘要，看不到
思考、工具入参、工具输出以及循环推进的全过程。

这里不新建第二套内核，也不改 ``observe_chat`` 的语义：把一个真实的
``chat_runs`` 行开出来（``lane_kind='schedule'``），把每条事件按原有形态
落进 ``chat_run_events``，于是主智能体那套轨迹读取与渲染可以直接复用。

两个必须守住的边界：

1. 车道用 ``schedule`` 而不是 ``companion_*``。前端 ``useCompanionActivity``
   把 ``companion:`` 前缀的会话当成「机器人正在跑」并点亮状态灯，日程用
   独立前缀才不会误报。
2. 事件只落库、不广播。``_emit`` 会推给订阅者并处理 thought 批处理，日程
   执行体自己消费事件流，走 ``append_event`` 这条纯落库路径即可。
"""

from __future__ import annotations

import logging
import time
import uuid
from typing import Any

logger = logging.getLogger("tlb_agent.schedule_trace")

LANE_KIND = "schedule"
_CONVERSATION_PREFIX = "schedule:"
_ACTIVE_STATUSES = ("queued", "running", "awaiting_auth")
# 单次执行的轨迹上限：无人值守的日程可能长时间打转，超过后只截断不再写，
# 免得一条日程把事件表写爆。
MAX_EVENTS = 2000


def trace_conversation_id(schedule_id: str) -> str:
    """日程的轨迹会话 id。

    刻意不用 ``companion:`` 前缀：前端把该前缀视为伙伴 Agent 正在运行，
    会在机器人界面上点亮执行态。
    """
    return f"{_CONVERSATION_PREFIX}{schedule_id}"


def _run_store():
    """拿 ChatRunStore。

    写路径（create_run / update_run / append_event）挂在 store 上，supervisor 只
    转发读路径（get_run / events_page）。一开始按 supervisor 调用，被下面的
    ``except`` 吞成静默降级，表现为「日程永远没有轨迹」——不要再走 supervisor。
    """
    from tlb_agent.core.chat_run_supervisor import get_chat_supervisor

    return get_chat_supervisor().get_store()


class ScheduleTrace:
    """把一次日程执行的 ReAct 事件写进 chat run 账本。"""

    def __init__(
        self,
        schedule: dict[str, Any],
        run_id: str,
        prompt: str = "",
    ) -> None:
        self.chat_run_id = f"run_{uuid.uuid4().hex}"
        self.schedule_id = str(schedule.get("id") or "")
        self.schedule_run_id = run_id
        self.title = str(schedule.get("title") or "日程")
        self.prompt = prompt
        self._dropped = 0
        self._closed = False
        self._seq = 0

    # ---------- 生命周期 ----------

    def open(self) -> str:
        """建 run 行。失败时返回空串，调用方降级成「没有轨迹」而不是执行失败。"""
        from tlb_agent.core.chat_run_supervisor import ChatRunRecord

        record = ChatRunRecord(
            run_id=self.chat_run_id,
            conversation_id=trace_conversation_id(self.schedule_id),
            turn_id=f"schedule:{self.schedule_id}:{self.schedule_run_id}",
            status="running",
            created_at=time.time(),
            lane_kind=LANE_KIND,
        )
        try:
            _run_store().create_run(record)
        except Exception:  # noqa: BLE001 - 轨迹写不进去不能拖垮日程本身
            logger.warning("日程轨迹 run 建行失败 schedule=%s", self.schedule_id, exc_info=True)
            return ""
        self.emit({
            "type": "conversation.started",
            "conversation_id": trace_conversation_id(self.schedule_id),
            "origin": "schedule",
            "schedule_id": self.schedule_id,
            "schedule_run_id": self.schedule_run_id,
            "title": self.title,
        })
        if self.prompt:
            # 起手就把要做什么写进轨迹，用户点开时不需要再从别处猜 prompt。
            self.emit({"type": "commentary", "content": self.prompt})
        return self.chat_run_id

    def close(self, status: str, error: str = "") -> None:
        if self._closed:
            return
        self._closed = True
        if self._dropped:
            self.emit({
                "type": "commentary",
                "content": f"轨迹过长，已省略后续 {self._dropped} 条事件。",
            })
        # chat_runs 的终态口径只有 completed / failed / cancelled（supervisor 的
        # _report_terminal 与前端都按这三个判断），所以日程侧的 blocked / interrupted
        # 要折进来，不能自造第四种状态。
        terminal = {
            "success": "completed", "late": "completed", "done": "completed",
            "completed": "completed", "blocked": "completed",
            "failed": "failed", "missed": "failed",
            "interrupted": "cancelled", "cancelled": "cancelled",
        }.get(status, "completed")
        try:
            fields: dict[str, Any] = {"status": terminal, "finished_at": time.time()}
            if error:
                fields["error"] = error
            _run_store().update_run(self.chat_run_id, **fields)
        except Exception:  # noqa: BLE001
            logger.warning("日程轨迹收尾失败 run=%s", self.chat_run_id, exc_info=True)

    # ---------- 事件写入 ----------

    def emit(self, event: dict[str, Any]) -> None:
        if self._closed:
            return
        if self._seq >= MAX_EVENTS:
            self._dropped += 1
            return
        try:
            self._seq = _run_store().append_event(self.chat_run_id, dict(event))
        except Exception:  # noqa: BLE001 - 单条事件写失败不影响执行
            logger.debug("日程轨迹事件写入失败 run=%s", self.chat_run_id, exc_info=True)
