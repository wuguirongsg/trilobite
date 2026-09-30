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
    "open_autonomy_panel",
})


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

    return {"groups": groups}
