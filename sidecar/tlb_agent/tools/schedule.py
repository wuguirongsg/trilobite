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
    default_tz, fmt_ts, human_readable, parse_ts, serialize_schedule,
)
from tlb_agent.core.agent_schedule.recurrence import RecurrenceError
from tlb_agent.core.agent_schedule.store import (
    AgentScheduleStore, ScheduleValidationError, get_schedule_store,
)


class ManageScheduleArgs(BaseModel):
    action: Literal["create", "list", "update", "pause", "resume",
                    "delete", "run_now", "history", "preview"] = Field(
        description="create: 新建日程（title/intent_text/not_before 必填）；"
                    "preview: 只做解析与校验、不落库，用于时间模糊时先回显确认；"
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
    action_kind: Literal["prompt", "script"] = Field(
        default="prompt",
        description="执行体。prompt: 把提示词交给智能体现场判断执行（适合要看当下情况的任务）；"
                    "script: 直接跑你写好的脚本（适合步骤稳定、重复执行的机械任务，零模型成本）。"
                    "由你判断，并把理由写进 execution_reason。")
    script_body: str = Field(default="", max_length=20000,
                             description="action_kind=script 时必填：完整脚本正文（自带 main 逻辑，"
                                         "用 print 输出结果，非零退出码表示失败）。")
    script_lang: Literal["python", "shell"] = Field(default="python", description="脚本语言。")
    announce_text: str = Field(default="", max_length=500,
                               description="触发时要说的话，自然口语，不要复述标题。"
                                           "例如「该喝水了，起来走两步」。")
    instant: bool = Field(default=False,
                          description="true 表示到点直接播报 announce_text，不跑模型。"
                                      "只有内容在创建时就已确定（如「该喝水了」）才置 true；"
                                      "需要现场查信息的（如看天气）必须保持 false。")
    execution_reason: str = Field(default="", max_length=500,
                                  description="你为什么选这个执行体，一句话。会展示给用户。")
    interpretation: str = Field(
        default="", max_length=300,
        description="你把用户那句话理解成了什么，写成一句人话，例如"
                    "「11 月 26 日 09:00 到 11 月 28 日 23:59，周三开始做，周五还没完成就催你」。"
                    "模糊时间必须填，会原样显示在确认卡和日程详情里。")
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
                        action_kind: str = "prompt", trigger_policy: str = "asap",
                        recurrence: dict | None = None, tz: str = "",
                        autonomy: str = "ask", allowed_actions: list[str] | None = None,
                        script_body: str = "", script_lang: str = "python",
                        announce_text: str = "", instant: bool = False,
                        execution_reason: str = "", interpretation: str = "",
                        retryable: bool = False, retry_reason: str = "",
                        retry_max: int = 2, limit: int = 20) -> str:
        """管理 Agent 自己的日程（定时任务）。

        用户说「每天/每周/某天做某事」「到时提醒我」时用它落库，不要只在回复里答应。

        **时间怎么给**：把用户的话解析成确定的 ISO8601，不要含糊。
        - 没给具体时刻时用可解释的默认值，并写进 interpretation：
          上午=09:00，下午=14:00，晚上=19:00，整天=09:00 到 23:59。
        - 「下周三到下周五」这类区间：not_before=周三 09:00，not_after=周五 23:59。
        - 时间模糊（「下周」「过几天」「月底」）或跨度说不清时，**先调 preview**：
          它只解析校验、不落库；拿它的 interpretation 出确认卡问用户，确认后再 create。
        - 时间明确（「明天 9 点」「11 月 26 日」）可以直接 create，再把 human_readable 复述给用户。
        - 解析不出来就直说哪部分不确定、转人工确认，**不要猜一个时间默默落库**。

        执行体由你判断，不要反问用户：
        - 内容在创建时已确定、到点只需说出来（如「提醒喝水」）→ prompt + instant=true + 写好 announce_text
        - 要看当下信息才能决定说不说、做什么（如「天气好才提醒打球」）→ prompt + instant=false
        - 步骤稳定、重复执行、不需要现场判断 → script + 写好 script_body
        判断理由写进 execution_reason，用户会在日程详情里看到，也能改。

        失败重试由你判断，默认关闭：
        - 只读或幂等（查订单、磁盘清理、读文件）→ retryable=true：
          被进程退出打断后，下次启动会补跑一次（最多 retry_max 次）
        - 有副作用（下单、发信、转账、提交）→ 保持 false：
          第一次可能其实已经生效，重试就是重复执行
        - 一次性提醒不必重试
        判断理由写进 retry_reason，用户能看见也能改。
        """
        try:
            schedule_store = _store()
            resolved_tz = (tz or "").strip() or default_tz()

            if action in ("create", "preview"):
                fields = schedule_store.normalize(
                    title=title,
                    intent_text=intent_text,
                    action_kind=action_kind,
                    script_body=script_body or None,
                    script_lang=script_lang or "python",
                    announce_text=announce_text or None,
                    instant=bool(instant),
                    execution_reason=execution_reason or None,
                    interpretation=interpretation or None,
                    not_before=parse_ts(not_before, resolved_tz) or 0.0,
                    not_after=parse_ts(not_after, resolved_tz),
                    trigger_policy=trigger_policy,
                    recurrence=recurrence,
                    tz=resolved_tz,
                    autonomy=autonomy,
                    allowed_actions=allowed_actions or [],
                    retryable=bool(retryable),
                    retry_reason=retry_reason or None,
                    retry_max=retry_max,
                )
                if action == "preview":
                    # 只回显、不落库：让模型拿这句话出确认卡，用户点头后再 create。
                    probe = dict(fields, next_fire_at=fields["not_before"])
                    return json.dumps(
                        {
                            "ok": True,
                            "preview": True,
                            "interpretation": fields.get("interpretation")
                            or human_readable(probe),
                            "human_readable": human_readable(probe),
                            "not_before": fmt_ts(fields["not_before"], resolved_tz),
                            "not_after": fmt_ts(fields["not_after"], resolved_tz)
                            if fields["not_after"]
                            else None,
                            "recurrence": fields["recurrence"],
                            "note": "未落库。确认无误后再用 action=create 提交，参数保持一致。",
                        },
                        ensure_ascii=False,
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
                if script_body:
                    patch["script_body"] = script_body
                if script_lang:
                    patch["script_lang"] = script_lang
                if announce_text:
                    patch["announce_text"] = announce_text
                if instant:
                    patch["instant"] = True
                elif action_kind == "script":
                    patch["instant"] = False
                if execution_reason:
                    patch["execution_reason"] = execution_reason
                if interpretation:
                    patch["interpretation"] = interpretation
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
                if retry_reason or retryable:
                    patch["retryable"] = bool(retryable)
                    patch["retry_reason"] = retry_reason or None
                    patch["retry_max"] = retry_max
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
