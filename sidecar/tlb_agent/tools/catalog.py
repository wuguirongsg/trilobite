"""Settings 只读工具目录：从 registry / packs / 条件工具汇总。"""

from __future__ import annotations

from typing import Any

from langchain_core.tools import BaseTool

from tlb_agent.a2ui.tools import A2UI_CATALOG_TOOLS
from tlb_agent.analysis.checkpoint import build_analysis_tools
from tlb_agent.plans.plan_tools import PLAN_TOOLS, build_conversation_plan_tools
from tlb_agent.tools.knowledge_base import ZIM_TOOLS
from tlb_agent.tools.logic import LOGIC_TOOLS
from tlb_agent.tools.operations_research import OR_TOOLS
from tlb_agent.tools.game_theory import GAME_THEORY_TOOLS
from tlb_agent.tools.registry import ALWAYS_ON_EXTRA, AUTH_REQUIRED_TOOLS, HIGH_PRIVILEGE
from tlb_agent.tools.science import SCIENCE_TOOLS
from tlb_agent.tools.tool_packs import PACK_CATALOG, tools_for_packs

Badge = str


def _tool_summary(description: str | None) -> str:
    """取 docstring 首段说明（去掉 Args/参数行），保留完整摘要句。"""
    if not description:
        return ""
    lines: list[str] = []
    for raw in description.strip().splitlines():
        line = raw.strip()
        if not line:
            if lines:
                break
            continue
        lower = line.lower()
        if lower.startswith("args") or lower.startswith("parameters") or line.startswith("参数"):
            break
        lines.append(line)
    return " ".join(lines)


def _tool_entry(tool: BaseTool, badges: list[Badge]) -> dict[str, Any]:
    return {
        "name": tool.name,
        "description": _tool_summary(getattr(tool, "description", None)),
        "badges": badges,
    }


def _core_badges(name: str) -> list[Badge]:
    badges: list[Badge] = ["always_on"]
    if name in HIGH_PRIVILEGE:
        badges.append("high_privilege")
    else:
        badges.append("required")
    return badges


def _auth_badges(name: str) -> list[Badge]:
    badges: list[Badge] = ["auth_required"]
    if name in HIGH_PRIVILEGE:
        badges.append("high_privilege")
    return badges


def _base_meta_tools() -> list[BaseTool]:
    # 延迟导入，避免与 research_agent 形成 import 环
    from tlb_agent.agents.research_agent import (
        calculator,
        create_skill_tool,
        edit_skill_tool,
        get_current_time,
        list_skills,
        load_skill,
        load_tool_pack,
        search_workspace_semantic,
    )

    return [
        get_current_time,
        calculator,
        search_workspace_semantic,
        list_skills,
        load_skill,
        create_skill_tool,
        edit_skill_tool,
        load_tool_pack,
    ]


APP_CONTROL_TOOL_NAMES: frozenset[str] = frozenset({
    "get_app_state",
    "get_app_config",
    "open_view",
    "open_workspace_file",
    "open_settings_tab",
})

# These session-bound tools cannot be instantiated for a settings request:
# their factories inspect the trusted B conversation/goal database. Listing
# metadata here grants no runtime scope and never creates a goal or run.
COMPANION_TOOL_CATALOG = (
    ("companion_task_status", "查看 A 任务进展", "B 查看所属会话或目标中 A 的任务状态、公开回复和最近工具执行状态，不中断任务。"),
    ("companion_task_revise", "调整 A 任务指令", "B 修订现有 A 任务的执行方向，取消旧版本运行后交付新指令；项目和权限不变。"),
    ("companion_task_dispatch", "向 A 投递任务", "自主 B 调查确认当前子任务后立即发送持久任务消息，A 独立执行；投递返回后结束本轮，不等待 A 的结果。"),
    ("companion_task_control", "管理 A 运行状态", "自主 B 暂停 A 并记录原因及唤醒条件，或恢复自己暂停的任务；不能覆盖用户暂停，恢复前核对已有结果。"),
    ("goal_work_ledger", "管理目标工作账本", "B 记录和检索当前目标的发现、已读位置、执行进度及下一步，保存跨轮检查点。仅目标会话可用。"),
    ("goal_review_read", "读取复审与交接依据", "读取当前目标阶段的独立复审记录及任务简报引用的消息、工具证据和账本原文。"),
    ("goal_procedure", "管理目标工作流程", "B 读取、制定和修订当前目标的工作流程，并查看或分享流程模板。仅目标会话可用。"),
    ("goal_change_proposal", "管理变更提案", "B 查看或补全待用户审阅的具体变更方案，说明依据、收益、验证与回退。仅目标会话可用。"),
    ("goal_source_variant", "管理隔离源码候选", "B 在隔离工作树中准备并验证源码候选；获批后应用或回退。准备和写入仅由目标自主 B 轮次执行，对话中可查询结果。"),
    ("inspect_project", "查看项目概况", "全局 B 按项目 ID 查看目标、需求、任务与材料目录，不改变会话绑定。"),
    ("switch_project", "切换工作项目", "全局 B 为当前执行轮次选择工作项目，随后使用该项目范围内的文件和开发工具；不改变 A 任务项目。"),
    ("read_project_file", "读取项目文件（兼容）", "早期全局 B 的项目只读入口；当前目标执行应先用 switch_project，再用 read_file 统一核对文件范围。"),
)


def build_tools_catalog() -> dict[str, Any]:
    """构建 full 档视角的只读工具目录（分组）。"""
    groups: list[dict[str, Any]] = []

    app_control_tools = [t for t in ALWAYS_ON_EXTRA if t.name in APP_CONTROL_TOOL_NAMES]
    always_on = [
        t
        for t in ALWAYS_ON_EXTRA
        if t.name not in AUTH_REQUIRED_TOOLS and t.name not in APP_CONTROL_TOOL_NAMES
    ]
    auth_tools = [t for t in ALWAYS_ON_EXTRA if t.name in AUTH_REQUIRED_TOOLS]
    plan_tools = list(PLAN_TOOLS) + build_conversation_plan_tools("__catalog__")
    core_tools = (
        _base_meta_tools()
        + always_on
        + plan_tools
        + build_analysis_tools("__catalog__")
        # A2UI 工具始终出现在只读目录里（运行期由能力开关决定是否暴露）
        + A2UI_CATALOG_TOOLS
    )

    seen_core: set[str] = set()
    core_entries: list[dict[str, Any]] = []
    for tool in core_tools:
        if tool.name in seen_core:
            continue
        seen_core.add(tool.name)
        core_entries.append(_tool_entry(tool, _core_badges(tool.name)))

    groups.append(
        {
            "id": "core",
            "name": "核心工具",
            "kind": "always_on",
            "description": "对话开始即挂载，Agent 随时可调用。",
            "tools": core_entries,
        }
    )

    seen_app: set[str] = set()
    app_control_entries: list[dict[str, Any]] = []
    for tool in app_control_tools:
        if tool.name in seen_app:
            continue
        seen_app.add(tool.name)
        app_control_entries.append(_tool_entry(tool, _core_badges(tool.name)))

    groups.append(
        {
            "id": "app_control",
            "name": "应用感知与操作",
            "kind": "always_on",
            "description": "感知应用状态与配置，执行受监督的应用内导航与操作。",
            "tools": app_control_entries,
        }
    )

    groups.append(
        {
            "id": "auth_required",
            "name": "需授权工具",
            "kind": "auth_required",
            "description": "调用前会弹出授权确认。",
            "tools": [_tool_entry(t, _auth_badges(t.name)) for t in auth_tools],
        }
    )

    for pack_id, pack in PACK_CATALOG.items():
        pack_tool_list = tools_for_packs([pack_id], tier="full")
        groups.append(
            {
                "id": f"pack:{pack_id}",
                "name": pack.name,
                "kind": "pack",
                "pack_id": pack_id,
                "description": f'{pack.description}。对话中由 Agent 调用 load_tool_pack("{pack_id}") 后挂载。',
                "tools": [
                    _tool_entry(t, ["on_demand"]) for t in pack_tool_list
                ],
            }
        )

    groups.append(
        {
            "id": "conditional:science",
            "name": "科学分析",
            "kind": "conditional",
            "description": "需在「科学分析」设置中开启后才会加载。",
            "tools": [_tool_entry(t, ["conditional"]) for t in SCIENCE_TOOLS],
        }
    )

    _SOLVER_TOOLS = list(LOGIC_TOOLS) + list(OR_TOOLS) + list(GAME_THEORY_TOOLS)
    groups.append(
        {
            "id": "conditional:solvers",
            "name": "推理求解器",
            "kind": "conditional",
            "description": "需在「推理求解器」设置中开启并安装后才会加载（Z3 + OR-Tools + OpenSpiel）。",
            "tools": [_tool_entry(t, ["conditional"]) for t in _SOLVER_TOOLS],
        }
    )

    groups.append(
        {
            "id": "conditional:zim",
            "name": "本地知识库（ZIM）",
            "kind": "conditional",
            "description": "注册本地 ZIM 书目后才会加载。",
            "tools": [_tool_entry(t, ["conditional"]) for t in ZIM_TOOLS],
        }
    )

    # 项目工具：不进 always-on / load_tool_pack，仅在对话绑定项目后由 build_project_tools 挂载
    from tlb_agent.tools.project_tools import (
        ConversationProjectBinding,
        ModelCapabilities,
        ProjectFocusScope,
        build_project_tools,
    )

    project_tools = build_project_tools(
        ConversationProjectBinding(vault_id="catalog", project_id="catalog"),
        ProjectFocusScope(),
        ModelCapabilities(tier="full", project="proposal"),
        session_id="catalog",
    )
    groups.append(
        {
            "id": "conditional:project",
            "name": "项目工具",
            "kind": "conditional",
            "description": (
                "需先在对话中附加项目后自动挂载；未绑定项目时不可用。"
                "权限由对话 ProjectScope 决定，不能通过 load_tool_pack 加载。"
            ),
            "tools": [_tool_entry(t, ["conditional", "project_bound"]) for t in project_tools],
        }
    )

    groups.append({
        "id": "conditional:companion",
        "name": "伙伴 B 专用工具",
        "kind": "conditional",
        "description": "仅在伙伴 B 的适用会话或目标上下文中挂载。目录展示不代表普通主 Agent 或 A 获得这些权限。",
        "tools": [{"name": name, "display_name": title, "description": description, "badges": ["conditional"]}
                  for name, title, description in COMPANION_TOOL_CATALOG],
    })
    # Shared discovery/history capabilities were also added through factories,
    # so they did not appear in the old static registry-based inventory.
    from tlb_agent.tools.project_tools import build_unbound_project_discovery_tools
    from tlb_agent.tools.conversation_memory import build_conversation_memory_tools
    groups.append({
        "id": "conditional:discovery",
        "name": "项目发现与历史对话",
        "kind": "conditional",
        "description": "主 Agent 与伙伴 B 共用的项目识别和历史检索能力，按当前会话范围加载。",
        "tools": [_tool_entry(t, ["conditional"]) for t in
                  build_unbound_project_discovery_tools("__catalog__") + build_conversation_memory_tools("__catalog__")],
    })
    from tlb_agent.tools.memory_events import build_memory_event_tools

    groups.append({
        "id": "conditional:event-memory",
        "name": "历史事件记忆",
        "kind": "conditional",
        "description": "按当前会话的项目范围检索结构化历史事件，并可回读来源原文。",
        "tools": [_tool_entry(t, ["conditional"]) for t in build_memory_event_tools("__catalog__")],
    })
    from tlb_agent.tools.long_term_memory import build_long_term_memory_tools

    groups.append({
        "id": "conditional:long-term-memory",
        "name": "长期记忆",
        "kind": "conditional",
        "description": "检索按天归档的长期记忆（决策、经验、坑、客观事实、用户偏好）。",
        "tools": [_tool_entry(t, ["conditional"]) for t in build_long_term_memory_tools("__catalog__")],
    })

    return {"groups": groups}
