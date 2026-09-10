"""计划管理工具 — 暴露给 Plan Executor Agent 调用。

这些工具让 Agent 能自主读取步骤列表、标记完成、保存产物，
不依赖外部 orchestrator 驱动执行循环。
"""
from __future__ import annotations

import json
from contextvars import ContextVar

from langchain_core.tools import tool

from inknote_agent.plans.storage import PlanStore

_created_plan_ids: ContextVar[set[str] | None] = ContextVar(
    "created_plan_ids_this_request",
    default=None,
)


def reset_plan_turn_guard() -> None:
    """清空"本轮已创建计划"的记录，每次新的一轮 /chat 请求开始时调用。

    绑定一个全新的可变 set：LangChain 的 BaseTool.run 会在 copy_context() 出的
    子 context 里执行工具体，子 context 内对同一个 set 对象的原地修改（note_plan_created）
    对外层可见，但 reset 时换成新对象可保证不同轮次/请求互不污染。这是唯一的初始化路径——
    ContextVar 的 default 保持为 None（不可变哨兵），避免多个请求共享同一个进程级 set。
    """
    _created_plan_ids.set(set())


def note_plan_created(plan_id: str) -> None:
    """记录某个计划是本轮刚创建的，用于阻止同一轮内 start_plan / mark_step_complete。"""
    ids = _created_plan_ids.get()
    if ids is None:
        ids = set()
        _created_plan_ids.set(ids)
    ids.add(plan_id)


def _created_this_turn(plan_id: str) -> bool:
    ids = _created_plan_ids.get()
    if ids is None:
        return False
    return plan_id in ids


def format_conversation_plans_block(conversation_id: str) -> str:
    """把当前对话已有计划的完整 plan_id 注入系统提示。

    前端历史不回传 toolCalls，模型看不到 create_plan 返回的 UUID，
    容易用短前缀去调 get_plan_steps / start_plan 并得到 not found。
    """
    if not conversation_id:
        return ""
    store = PlanStore.get()
    plans = store.list_plans_by_conversation(conversation_id, limit=10)
    if not plans:
        return ""
    lines = [
        "【当前对话计划】",
        "调用 get_plan_steps / start_plan / update_plan / cancel_plan / mark_step_complete 时，必须原样复制下面的完整 plan_id，禁止截断或猜测。",
    ]
    for plan in plans:
        done = sum(1 for step in plan.steps if step.status == "completed")
        lines.append(
            f"- plan_id={plan.id} | {plan.title} | {plan.status} | {done}/{len(plan.steps)}"
        )
    return "\n".join(lines)


@tool
def get_plan_steps(plan_id: str) -> str:
    """读取计划的步骤列表和各步骤当前状态。

    plan_id 必须是完整 UUID（见系统提示【当前对话计划】），不要用短前缀。
    在开始执行或需要确认进度时调用此工具。
    返回步骤编号、状态（pending/in_progress/completed/blocked）、标题和描述。
    """
    store = PlanStore.get()
    plan = store.get_plan(plan_id)
    if plan is None:
        return json.dumps({"error": f"plan {plan_id} not found"})

    steps = [
        {
            "id": s.id,
            "index": s.index,
            "status": s.status,
            "title": s.title,
            "description": s.description,
        }
        for s in plan.steps
    ]
    pending = [s for s in steps if s["status"] in ("pending", "blocked")]
    return json.dumps(
        {
            "plan_id": plan_id,
            "title": plan.title,
            "goal": plan.goal,
            "steps": steps,
            "pending_count": len(pending),
        },
        ensure_ascii=False,
    )


@tool
def mark_step_complete(plan_id: str, step_id: str, summary: str) -> str:
    """将一个计划步骤标记为已完成。

    每完成一个步骤后必须调用此工具。summary 中简要说明本步骤实际完成了什么。
    如果步骤因信息不足无法完成，也应调用此工具并在 summary 中说明原因。
    计划刚创建或尚未 running 时不能调用。
    """
    if _created_this_turn(plan_id):
        return json.dumps(
            {"ok": False, "plan_id": plan_id, "step_id": step_id, "error": "计划刚创建，必须等待用户下一条消息确认后再执行步骤"},
            ensure_ascii=False,
        )
    store = PlanStore.get()
    plan = store.get_plan(plan_id)
    if plan is None or plan.status != "running":
        return json.dumps(
            {"ok": False, "plan_id": plan_id, "step_id": step_id, "error": "计划未处于 running 状态，不能标记步骤完成"},
            ensure_ascii=False,
        )
    try:
        store.mark_step_status(plan_id, step_id, "completed")
        store.record_event(
            plan_id,
            "step_completed_by_agent",
            {"step_id": step_id, "summary": summary},
        )
        return json.dumps(
            {"ok": True, "plan_id": plan_id, "step_id": step_id, "message": "步骤已标记完成"},
            ensure_ascii=False,
        )
    except Exception as e:
        return json.dumps({"ok": False, "plan_id": plan_id, "step_id": step_id, "error": str(e)}, ensure_ascii=False)


@tool
def get_plan_artifacts(plan_id: str) -> str:
    """读取一个计划已经产出的全部产物（研究结果、草稿、大纲等）的完整内容。

    用户提到"之前的计划""执行结果""帮我保存/整理/总结一下"这类要求、但没有重新描述
    一个新目标时，说明他指的是某个已执行计划的产出——应先调用此工具查看实际内容，
    基于已有内容直接完成请求，不要因为不确定内容就重新调研或重新执行整个计划。
    不确定是哪个计划时，先用 list_conversation_plans 找到 plan_id。
    """
    store = PlanStore.get()
    plan = store.get_plan(plan_id)
    if plan is None:
        return json.dumps({"error": f"plan {plan_id} not found"})
    if not plan.artifacts:
        return json.dumps({"plan_id": plan_id, "artifacts": [], "message": "该计划暂无产出"})
    return json.dumps(
        {
            "plan_id": plan_id,
            "title": plan.title,
            "artifacts": [
                {
                    "id": a.id,
                    "title": a.title,
                    "kind": a.kind,
                    "content": a.content.get("markdown", a.content),
                }
                for a in plan.artifacts
            ],
        },
        ensure_ascii=False,
    )


# 供 executor 使用的工具列表
PLAN_TOOLS = [get_plan_steps, mark_step_complete, get_plan_artifacts]


def build_conversation_plan_tools(
    conversation_id: str,
    *,
    project_id: str | None = None,
    chapter_id: str | None = None,
    context_scope: dict | None = None,
) -> list:
    """构建绑定到当前对话的计划管理工具（创建/修改/查询），供普通对话 Agent 调用。

    与 PLAN_TOOLS 不同，这三个工具需要知道"当前是哪个对话"才能正确关联/查找计划，
    因此不是模块级单例，而是每次 /chat 请求按 conversation_id 现场构建。
    若来自 Project Workspace，可附带 project_id/chapter_id/context_scope，创建计划时自动写入。
    """

    @tool
    def create_plan(title: str, goal: str, rationale: str, steps: list[dict]) -> str:
        """当用户的目标需要拆解成多个步骤才能完成时，调用此工具创建一个可执行计划。

        调用前必须确认目标已经足够清楚——如果信息不足（缺少范围/对象/期望产出形式等），
        应该先用文字直接向用户提问，或先用 web_search/search_notes_* 等工具调研，
        不要在目标模糊时臆测着建计划。
        steps 为 [{"title": "步骤标题(<=20字)", "description": "步骤说明(1-2句)"}, ...]，
        3 到 8 个，不要列废话步骤。
        """
        store = PlanStore.get()
        plan = store.create_plan_from_steps(
            conversation_id=conversation_id,
            title=title,
            goal=goal,
            rationale=rationale,
            mode="mixed",
            steps=steps,
            project_id=project_id,
            chapter_id=chapter_id,
            context_scope=context_scope,
        )
        note_plan_created(plan.id)
        return json.dumps(
            {
                "ok": True,
                "plan_id": plan.id,
                "title": plan.title,
                "step_count": len(plan.steps),
                "message": "计划已创建，请等待用户确认后再调用 start_plan。",
            },
            ensure_ascii=False,
        )

    @tool
    def update_plan(plan_id: str, steps: list[dict], title: str = "", rationale: str = "") -> str:
        """当用户要求调整/修改一个已存在的计划时调用。

        调用前应先用 get_plan_steps 查看当前步骤和状态，再传入完整的新 steps 列表整体替换
        （已完成的步骤如果仍要保留，需原样带上）。title/rationale 留空表示不改。
        """
        store = PlanStore.get()
        plan = store.replace_steps(plan_id, steps, title=title or None, rationale=rationale or None)
        if plan is None:
            return json.dumps({"ok": False, "error": f"plan {plan_id} not found"})
        return json.dumps(
            {"ok": True, "plan_id": plan.id, "title": plan.title, "step_count": len(plan.steps)},
            ensure_ascii=False,
        )

    @tool
    def list_conversation_plans() -> str:
        """查看当前对话里已经创建过的计划（含标题、目标、完成进度）。

        用户提到"这个计划"/"执行计划"但你不确定指的是哪一个时，或者需要判断当前对话
        是否已存在计划、不必再新建时，调用此工具。
        """
        store = PlanStore.get()
        plans = store.list_plans_by_conversation(conversation_id)
        return json.dumps(
            [
                {
                    "plan_id": p.id,
                    "title": p.title,
                    "goal": p.goal,
                    "status": p.status,
                    "completed": sum(1 for s in p.steps if s.status == "completed"),
                    "total": len(p.steps),
                }
                for p in plans
            ],
            ensure_ascii=False,
        )

    @tool
    def start_plan(plan_id: str) -> str:
        """用户已在对话中批准该计划后调用，将计划标为 running 并开始按步骤执行。

        刚用 create_plan 建好的同一轮不能调用。计划已是 running 时再调用会成功并提示继续执行。
        """
        if _created_this_turn(plan_id):
            return json.dumps(
                {"ok": False, "plan_id": plan_id, "error": "计划刚创建，必须等待用户下一条消息确认后再 start_plan"},
                ensure_ascii=False,
            )
        store = PlanStore.get()
        plan = store.start_plan(plan_id)
        if plan is None:
            return json.dumps(
                {"ok": False, "plan_id": plan_id, "error": "计划不存在或当前状态不可开始"},
                ensure_ascii=False,
            )
        return json.dumps({"ok": True, "plan_id": plan.id, "status": plan.status}, ensure_ascii=False)

    @tool
    def cancel_plan(plan_id: str) -> str:
        """用户否决计划或改回普通对话时调用，将计划标记为已取消（不删除已有步骤/产物）。"""
        store = PlanStore.get()
        plan = store.cancel_plan(plan_id)
        if plan is None:
            return json.dumps({"ok": False, "plan_id": plan_id, "error": f"plan {plan_id} not found"}, ensure_ascii=False)
        return json.dumps({"ok": True, "plan_id": plan.id, "status": plan.status}, ensure_ascii=False)

    return [create_plan, update_plan, list_conversation_plans, start_plan, cancel_plan]
