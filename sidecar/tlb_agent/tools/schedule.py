"""Agent 日程管理工具：单入口 manage_schedule。

刻意只做一个工具（create/list/update/pause/resume/delete/run_now/history），
避免 schedule_* 系列分散工具把上下文和模型选择成本撑大。
"""

from __future__ import annotations

import asyncio
import json
import time
from typing import Literal

from langchain_core.tools import BaseTool, tool
from pydantic import BaseModel, Field

from tlb_agent.core.agent_schedule.format import (
    default_tz, parse_ts, serialize_schedule,
)
from tlb_agent.core.agent_schedule.recurrence import RecurrenceError
from tlb_agent.core.agent_schedule.store import (
    AgentScheduleStore, ScheduleValidationError, get_schedule_store,
)


class ManageScheduleArgs(BaseModel):
    action: Literal["create", "list", "update", "pause", "resume",
                    "delete", "run_now", "history"] = Field(
        description="create: 新建日程（title/intent_text/not_before 必填）；"
                    "list: 查看日程（默认不含已完成）；"
                    "update: 改期或改授权；pause/resume: 暂停或恢复；"
                    "delete: 删除；run_now: 立即执行一次（不改原计划）；"
                    "history: 查看某条日程的运行记录。")
    schedule_id: str = Field(default="", description="update/pause/resume/delete/run_now/history 必填。")
    title: str = Field(default="", max_length=200,
                       description="create 必填。简短标题，例如「检查 Ozon 待发货订单」。")
    intent_text: str = Field(default="", max_length=4000,
                             description="create 必填。用户的原话，不要改写；后续每次触发都会带上它。")
    not_before: str = Field(default="",
                            description="create 必填。开始时间，ISO8601 可带偏移（2026-11-24T09:00:00+08:00）或 Unix 时间戳。")
    not_after: str = Field(default="",
                           description="最晚时间。用于「下周三到下周五」这类窗口；不给则按单点处理。")
    action_kind: Literal["task", "remind"] = Field(
        default="task",
        description="task: 到点让 Agent 去做一件事；remind: 只提醒，不执行外部动作。")
    trigger_policy: Literal["asap", "on_deadline"] = Field(
        default="asap",
        description="asap: 到达开始时间就做；on_deadline: 只在截止前提醒（倒计时型）。")
    recurrence: dict | None = Field(
        default=None,
        description="循环规则，不填为一次性。形如 "
                    '{"freq":"daily"} / {"freq":"weekly","byweekday":[0,2]}（0=周一）/ '
                    '{"freq":"monthly","bymonthday":5} / {"freq":"yearly"}，'
                    '可加 interval/count/until（until 为 Unix 时间戳）。')
    tz: str = Field(default="", description="时区名，如 Asia/Shanghai；留空用本机时区。")
    autonomy: Literal["notify_only", "ask", "auto"] = Field(
        default="ask",
        description="授权档位。notify_only: 只读与汇报；ask: 写操作前必须等用户确认（默认）；"
                    "auto: 白名单内可自动执行，越界仍要确认。")
    allowed_actions: list[str] = Field(
        default_factory=list,
        description="auto 档位下的动作白名单，动作类型级，如 [\"order.submit\",\"mail.send\"]。")
    limit: int = Field(default=20, ge=1, le=100, description="list/history 返回条数上限。")


def _payload(schedule: dict, store: AgentScheduleStore) -> dict:
    return serialize_schedule(schedule, store.list_runs(schedule["id"], limit=3))


def build_schedule_tools(store: AgentScheduleStore | None = None) -> list[BaseTool]:
    def _store() -> AgentScheduleStore:
        return store or get_schedule_store()

    def _wake() -> None:
        try:
            from tlb_agent.core.agent_schedule.runtime import get_schedule_runtime

            get_schedule_runtime().wake()
        except Exception:
            pass

    @tool(args_schema=ManageScheduleArgs)
    def manage_schedule(action: str, schedule_id: str = "", title: str = "",
                        intent_text: str = "", not_before: str = "", not_after: str = "",
                        action_kind: str = "task", trigger_policy: str = "asap",
                        recurrence: dict | None = None, tz: str = "",
                        autonomy: str = "ask", allowed_actions: list[str] | None = None,
                        limit: int = 20) -> str:
        """管理 Agent 自己的日程（定时任务）。

        用户说「每天/每周/某天做某事」「到时提醒我」时用它落库，不要只在回复里答应。
        时间必须已经是确定值；用户说得模糊（如下周三、两天后）时先把你的理解讲给用户，
        确认后再 create。创建后把 human_readable 复述给用户。
        """
        try:
            schedule_store = _store()
            resolved_tz = (tz or "").strip() or default_tz()

            if action == "create":
                fields = schedule_store.normalize(
                    title=title,
                    intent_text=intent_text,
                    action_kind=action_kind,
                    not_before=parse_ts(not_before, resolved_tz) or 0.0,
                    not_after=parse_ts(not_after, resolved_tz),
                    trigger_policy=trigger_policy,
                    recurrence=recurrence,
                    tz=resolved_tz,
                    autonomy=autonomy,
                    allowed_actions=allowed_actions or [],
                )
                schedule = schedule_store.create(fields=fields)
                _wake()
                return json.dumps({"ok": True, "schedule": _payload(schedule, schedule_store)},
                                  ensure_ascii=False)

            if action == "list":
                items = schedule_store.list(include_done=False, limit=limit)
                return json.dumps(
                    {"ok": True, "count": len(items),
                     "schedules": [_payload(s, schedule_store) for s in items]},
                    ensure_ascii=False,
                )

            if not schedule_id:
                return json.dumps(
                    {"ok": False, "error": f"schedule_id_required: {action} 需要 schedule_id。"},
                    ensure_ascii=False,
                )

            if action == "update":
                patch: dict = {}
                if title:
                    patch["title"] = title
                if intent_text:
                    patch["intent_text"] = intent_text
                if not_before:
                    patch["not_before"] = parse_ts(not_before, resolved_tz)
                if not_after:
                    patch["not_after"] = parse_ts(not_after, resolved_tz)
                if action_kind:
                    patch["action_kind"] = action_kind
                if trigger_policy:
                    patch["trigger_policy"] = trigger_policy
                if recurrence is not None:
                    patch["recurrence"] = recurrence
                if tz:
                    patch["tz"] = resolved_tz
                if autonomy:
                    patch["autonomy"] = autonomy
                if allowed_actions is not None:
                    patch["allowed_actions"] = allowed_actions
                if not patch:
                    return json.dumps({"ok": False, "error": "schedule_patch_empty: 没有要修改的字段。"},
                                      ensure_ascii=False)
                schedule = schedule_store.update(schedule_id, patch)
                _wake()
                return json.dumps({"ok": True, "schedule": _payload(schedule, schedule_store)},
                                  ensure_ascii=False)

            if action in {"pause", "resume"}:
                schedule = schedule_store.set_status(
                    schedule_id, "active" if action == "resume" else "paused",
                    reason=f"工具调用 {action}",
                )
                _wake()
                return json.dumps({"ok": True, "schedule": _payload(schedule, schedule_store)},
                                  ensure_ascii=False)

            if action == "delete":
                deleted = schedule_store.delete(schedule_id)
                return json.dumps({"ok": deleted, "deleted": schedule_id}, ensure_ascii=False)

            if action == "run_now":
                schedule = schedule_store.get(schedule_id)
                if schedule is None:
                    return json.dumps({"ok": False, "error": "schedule_not_found"},
                                      ensure_ascii=False)
                if schedule_store.has_running(schedule_id):
                    return json.dumps({"ok": False, "error": "schedule_already_running"},
                                      ensure_ascii=False)
                planned = time.time()
                run = schedule_store.claim(schedule, planned)
                if run is None:
                    return json.dumps({"ok": False, "error": "schedule_claim_conflict"},
                                      ensure_ascii=False)
                from tlb_agent.core.agent_schedule.runtime import get_schedule_runtime

                runtime = get_schedule_runtime()
                task = asyncio.create_task(runtime.dispatch_now(schedule, run, planned))
                runtime.track(schedule_id, task)
                return json.dumps({"ok": True, "run_id": run["run_id"],
                                   "note": "已开始执行，结果会出现在该日程的运行记录里。"},
                                  ensure_ascii=False)

            if action == "history":
                runs = schedule_store.list_runs(schedule_id, limit=limit)
                return json.dumps({"ok": True, "count": len(runs), "runs": runs},
                                  ensure_ascii=False)

            return json.dumps({"ok": False, "error": f"未知 action: {action}"},
                              ensure_ascii=False)
        except (ScheduleValidationError, RecurrenceError) as exc:
            return json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False)
        except ValueError as exc:
            return json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False)

    return [manage_schedule]


# 常驻实例：模块导入时不碰数据库，store 在首次调用时才创建。
manage_schedule = build_schedule_tools()[0]
