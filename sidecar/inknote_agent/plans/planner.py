from __future__ import annotations

import json
import time

from langchain_core.messages import HumanMessage, SystemMessage

from inknote_agent.core.llm import get_llm
from inknote_agent.plans.models import PlanCreateRequest, PlanRun, PlanStep


_SYSTEM_PROMPT = (
    "你是 Trilobite 的任务规划器。根据用户描述的目标，生成一个清晰的执行计划。\n"
    "直接输出 JSON 对象，不要有任何 markdown 代码块或额外文字。\n"
    "JSON 结构：\n"
    '{"title": "计划标题（≤30字）", "mode": "research|plan|write|review|mixed", '
    '"rationale": "一句话说明为什么这样规划，帮助用户理解思路（≤60字）", '
    '"steps": [{"title": "步骤标题（≤20字）", "description": "步骤说明（1-2句）"}, ...]}\n'
    "steps 数量：3到6个，根据任务复杂度决定。不要列废话步骤。\n"
    "mode 规则：调研/搜集资料→research，规划拆解→plan，写作/创作→write，审阅/修改→review，其他→mixed。"
)

_FALLBACK_STEPS = [
    ("澄清目标与上下文", "确认任务目标、可用材料、输出形式和边界。"),
    ("制定执行计划", "拆解阶段、步骤、依赖和用户确认点。"),
    ("执行首个步骤", "调用合适工具或生成首个草稿产物。"),
    ("审阅与修订", "检查产物质量并记录修改建议。"),
    ("确认下一步", "把剩余工作转成可继续执行的任务。"),
]


async def create_initial_plan(req: PlanCreateRequest) -> PlanRun:
    now = int(time.time() * 1000)
    try:
        parsed = await _call_planner_llm(req.goal)
        title = req.title or parsed.get("title") or _title_from_goal(req.goal)
        mode = req.mode or parsed.get("mode") or "mixed"
        rationale = parsed.get("rationale") or ""
        raw_steps = parsed.get("steps") or []
        if not raw_steps:
            raise ValueError("LLM returned no steps")
        steps = [
            PlanStep(
                index=i + 1,
                title=s.get("title", f"步骤 {i + 1}"),
                description=s.get("description", ""),
                created_at=now,
                updated_at=now,
            )
            for i, s in enumerate(raw_steps[:8])
        ]
    except Exception:
        title = req.title or _title_from_goal(req.goal)
        mode = req.mode or "mixed"
        rationale = ""
        steps = [
            PlanStep(
                index=i + 1,
                title=step_title,
                description=description,
                created_at=now,
                updated_at=now,
            )
            for i, (step_title, description) in enumerate(_FALLBACK_STEPS)
        ]

    return PlanRun(
        title=title,
        goal=req.goal,
        rationale=rationale,
        mode=mode,
        project_id=req.project_id,
        chapter_id=req.chapter_id,
        context_scope=req.context_scope,
        steps=steps,
        created_at=now,
        updated_at=now,
    )


async def _call_planner_llm(goal: str) -> dict:
    llm = get_llm()
    response = await llm.ainvoke([
        SystemMessage(content=_SYSTEM_PROMPT),
        HumanMessage(content=f"目标：{goal}"),
    ])
    text = response.content if hasattr(response, "content") else str(response)
    if isinstance(text, list):
        text = "".join(
            c.get("text", "") if isinstance(c, dict) else str(c) for c in text
        )
    return json.loads(text.strip())


def _title_from_goal(goal: str) -> str:
    normalized = " ".join(goal.split())
    if len(normalized) <= 28:
        return normalized or "未命名计划"
    return normalized[:28].rstrip() + "..."
