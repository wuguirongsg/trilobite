"""Settings 只读工具目录：从 registry / packs / 条件工具汇总。"""

from __future__ import annotations

from typing import Any

from langchain_core.tools import BaseTool

from tlb_agent.a2ui.tools import A2UI_CATALOG_TOOLS
from tlb_agent.analysis.checkpoint import build_analysis_tools
from tlb_agent.plans.plan_tools import PLAN_TOOLS, build_conversation_plan_tools
from tlb_agent.tools.knowledge_base import ZIM_TOOLS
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
    ("switch_project", "切换 B 的工作项目", "只切换 B 当前执行轮次的文件根，随后使用该项目范围内的文件和开发工具；不改变主界面工作区里选中的项目、A 任务项目与会话绑定。要切换主界面请用 open_target。"),
    ("read_project_file", "读取项目文件（兼容）", "早期全局 B 的项目只读入口；当前目标执行应先用 switch_project，再用 read_file 统一核对文件范围。"),
)

# 语音助手工具面（tlb_agent.voice.read_tools）与主 Agent 工具面分开维护：
# 语音会话自带一份工具注册表（核心 + 按需包），多数名字与主 Agent 相同，但描述与
# 挂载规则是语音自己的。目录直接读语音注册表，语音增删工具时设置页自动跟随；
# 这里只补语音专属工具的可读中文名（同名工具沿用主 Agent 分组里的显示名）。
VOICE_TOOL_TITLES = {
    "watch_task": "关注任务到完成",
    "start_observation": "开始视觉观察",
    "query_observation": "查询观察状态",
    "list_observations": "列出观察任务",
    "stop_observation": "停止视觉观察",
    "speak_text": "语音讲解与朗读",
    "present_markdown": "展示文档面板",
    "load_presentation": "加载展示工具",
    "wait_for_user_response": "逐步等待回应",
    "query_status": "查看查询结果",
    "cancel_query": "取消后台查询",
    "b_delegate": "委托 B 执行任务",
    "b_task_status": "查看 B 委托进度",
    "b_task_control": "控制 B 委托任务",
    "b_followup": "补充 B 委托要求",
    "list_voice_results": "查找展示过的文档",
    "read_voice_result": "读取已展示文档",
    "show_voice_result": "重新展示文档",
    "read_voice_tool_context": "回读工具记录",
    "list_mcp_tools": "查找 MCP 工具",
    "call_mcp_tool": "调用 MCP 工具",
    "get_app_state": "读取应用状态",
    "get_app_config": "读取应用配置",
    "list_desktop_apps": "查看桌面应用",
    "current_time": "获取当前时间",
    "read_pdf": "读取 PDF 文档",
    "read_word": "读取 Word 文档",
    "read_excel": "读取 Excel 文档",
    "read_pptx": "读取 PPT 文档",
    # 与主 Agent 同名的语音工具：前端 i18n 里有显示名，后端目录也补一份，
    # 让 /tools/catalog 单独被读取时同样有可读中文名。
    "calculator": "进行计算",
    "inspect_screen": "截屏并识别内容",
    "load_tool_pack": "加载工具包",
    "search_conversation_history": "搜索历史对话",
    "web_search": "搜索网络",
    "browser_act": "操作浏览器页面",
    "browser_observe": "读取浏览器页面元素",
    "browser_tabs": "管理浏览器标签页",
    "fetch_json": "查询只读 JSON 接口",
    "fetch_webpage": "读取网页内容",
    "playwright_browse": "打开动态网页",
    "list_dir": "浏览目录",
    "list_projects": "列出项目",
    "read_file": "读取文件",
    "search_files": "搜索文件内容",
    "search_workspace_semantic": "语义检索工作区文档",
    "agent_control": "控制 Agent 会话与模型",
    "agent_submit": "向 Agent 提交消息",
    "document_control": "控制文档翻页与放映",
    "open_settings_tab": "打开设置栏目",
    "open_target": "切换界面位置",
    "open_view": "打开应用页面",
    "open_workspace_file": "打开工作区文件",
    "settings_control": "读写设置",
    "manage_schedule": "管理日程",
    "read_conversation_history": "读取历史对话",
    "capture_camera": "拍摄摄像头画面",
    "capture_screen": "截取屏幕画面",
    "inspect_camera": "拍摄并识别摄像头画面",
    "read_image": "识别图片内容",
    "judge_image": "判断图片内容（是/否、选项、打分、定位）",
    "read_local_kb_article": "读取本地知识库条目",
    "search_local_kb": "搜索本地知识库",
    "python_repl": "运行数据分析",
    "shell_exec": "执行 shell 命令",
    "shell_exec_global": "执行系统命令",
    "presentation": "生成并展示交互结果",
}
# 语音会话里另有两个运行时工具不属于任何按需包；presentation 由 load_presentation 加载。
VOICE_SESSION_TOOLS = ("wait_for_user_response", "read_voice_tool_context")
VOICE_PRESENTATION_TOOLS = ("presentation",)


def _voice_tool_description(voice: Any, name: str) -> str:
    """语音侧描述是写给模型看的整段用法；设置页只保留首个完整句。"""
    text = " ".join((voice.DESCRIPTIONS.get(name) or "").split())
    if not text:
        return ""
    head = text.split("。", 1)[0]
    if head != text:
        head += "。"
    return head if len(head) <= 160 else head[:158].rstrip() + "…"


def _voice_tool_group_entries(voice: Any, names: list[str], known: dict[str, dict[str, Any]],
                              badges: list[Badge]) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    for name in names:
        base = known.get(name) or {}
        entries.append({
            "name": name,
            "display_name": VOICE_TOOL_TITLES.get(name) or base.get("display_name") or name,
            "description": _voice_tool_description(voice, name) or base.get("description", ""),
            "badges": list(badges),
        })
    return entries


def _voice_tool_groups(known: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """语音助手工具面：核心（开麦即挂载）+ 按需工具包（load_tool_pack / load_presentation）。

    不按「主 Agent 是否已有同名」过滤：语音会话确实能调用这些工具（如 shell_exec、
    python_repl 在 execution 包内），设置页必须如实列出，而不是只列语音独有的。
    """
    from tlb_agent.voice import read_tools as voice

    core_names = sorted(set(voice.VOICE_CORE_TOOLS) | set(VOICE_SESSION_TOOLS))
    pack_names: list[str] = []
    for _detail, names in voice.VOICE_TOOL_PACKS.values():
        for name in sorted(names):
            if name not in pack_names:
                pack_names.append(name)
    pack_names += [n for n in VOICE_PRESENTATION_TOOLS if n not in pack_names]
    # 未登记进核心或任何包的语音工具也要列出来，避免目录漏项。
    stray = [n for n in sorted(voice.ARGUMENTS) if n not in set(core_names) | set(pack_names)]
    if stray:
        pack_names.extend(stray)

    packs = "、".join(voice.VOICE_TOOL_PACKS)
    return [
        {
            "id": "conditional:voice",
            "name": "语音助手核心工具",
            "kind": "conditional",
            "description": (
                f"语音会话开麦即挂载（{len(core_names)} 个）：讲解与展示、语音派单、持续观察、"
                "查询与结果回看。主 Agent 对话不加载这些语音专属入口。"
            ),
            "tools": _voice_tool_group_entries(voice, core_names, known, ["conditional"]),
        },
        {
            "id": "conditional:voice_pack",
            "name": "语音助手按需工具包",
            "kind": "conditional",
            "description": (
                f"语音会话调用 load_tool_pack 后挂载的 {len(voice.VOICE_TOOL_PACKS)} 个包"
                f"（{packs}）；presentation 由 load_presentation 加载。"
                "含文件、应用、执行（shell_exec / python_repl）、视觉、浏览器等；"
                "与主 Agent 同名的工具在语音侧有独立的短描述与挂载规则。"
            ),
            "tools": _voice_tool_group_entries(voice, pack_names, known, ["conditional", "on_demand"]),
        },
    ]


def build_tools_catalog() -> dict[str, Any]:
    """构建 full 档视角的只读工具目录（分组）。"""
    groups: list[dict[str, Any]] = []

    always_on = [
        t
        for t in ALWAYS_ON_EXTRA
        if t.name not in AUTH_REQUIRED_TOOLS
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
                "source": "mcp" if pack_id.startswith("mcp:") else "builtin",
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
    from tlb_agent.tools.long_term_memory import build_long_term_memory_tools

    groups.append({
        "id": "conditional:long-term-memory",
        "name": "长期记忆",
        "kind": "conditional",
        "description": "检索按天归档的长期记忆（决策、经验、坑、客观事实、用户偏好）。",
        "tools": [_tool_entry(t, ["conditional"]) for t in build_long_term_memory_tools("__catalog__")],
    })

    # 语音助手工具面：语音会话的可调用工具全量（核心 + 按需包），
    # 由 tlb_agent.voice.read_tools 的注册表派生，不按主 Agent 重名去重。
    known = {
        t["name"]: t
        for group in groups
        for t in group["tools"]
        if isinstance(t, dict)
    }
    groups.extend(_voice_tool_groups(known))

    return {"groups": groups}
