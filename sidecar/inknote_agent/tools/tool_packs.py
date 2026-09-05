"""Agent 工具包定义：academic / media / database / graph / logic 按需加载。"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from langchain_core.tools import BaseTool

from inknote_agent.tools.academic import (
    get_world_bank_indicator,
    save_data_file,
    search_crossref,
    search_datacite,
    search_europe_pmc,
    search_openalex,
    search_semantic_scholar,
)
from inknote_agent.tools.database import DATABASE_TOOLS
from inknote_agent.tools.graph_tools import GRAPH_FULL_EXTRA, GRAPH_LIGHT_TOOLS
from inknote_agent.tools.image_generation import generate_image
from inknote_agent.tools.image_search import search_image
from inknote_agent.tools.logic import LOGIC_TOOLS
from inknote_agent.tools.async_exec import start_z3_job, start_ortools_job, start_openspiel_job
from inknote_agent.tools.operations_research import OR_TOOLS
from inknote_agent.tools.game_theory import GAME_THEORY_TOOLS
from inknote_agent.tools.tikz import render_tikz
from inknote_agent.tools.video_generation import generate_video_script

LOGIC_ASYNC_TOOLS = (start_z3_job,)
OR_TOOLS_ASYNC = (start_ortools_job,)
GAME_THEORY_ASYNC_TOOLS = (start_openspiel_job,)


ACADEMIC_TOOLS = (
    search_datacite,
    search_openalex,
    save_data_file,
    search_semantic_scholar,
    search_crossref,
    search_europe_pmc,
    get_world_bank_indicator,
)

MEDIA_TOOLS = (
    generate_image,
    search_image,
    generate_video_script,
    render_tikz,
)

ACADEMIC_PACK_PROMPT = "学术 API 细节见 `open-data-apis` 技能。"

MEDIA_PACK_PROMPT = """## 媒体工具（本对话已加载）

- generate_image：AI 生成原创配图/封面/插画，返回可嵌入笔记的路径
- search_image：搜索网络图片（资料图）；原创配图优先用 generate_image
- generate_video_script：生成程序化视频（帧序列 → HTML 预览 + 可选 MP4），适用教学/演示/文字动画
- render_tikz：将技术、数学和教学图渲染为可插入笔记的 SVG；环境缺失时会返回安装提示
"""

DATABASE_PACK_PROMPT = """## 用户数据库（本对话已加载）

- list_databases / get_database_schema：查看库与表（含 owner=user|agent）
- query_database：只读 SQL（SELECT/WITH）；禁止写 SQL
- create_database / create_table：免授权；新建表 owner=agent，可自由批量写入
- insert_rows / update_rows / delete_rows：批量行操作
  - agent 表直接写；user 表需用户授权，本对话内对该表后续免再问
- 分析流程：schema → query_database → 必要时 python_repl
"""

GRAPH_PACK_PROMPT = """## 知识图谱（本对话已加载）

- 图谱按**笔记**生成；用户需在右侧面板手动「生成图谱」后才有数据
- 先用 note_graph_status 确认目标笔记是否已有图谱
- search_entities / get_related_notes：跨笔记实体搜索与关联发现
- get_entity_profile / query_graph_cypher（full 档）：实体画像与只读 Cypher 查询
- 细节见 `knowledge-graph` 技能
"""

LOGIC_PACK_PROMPT = """## 逻辑推理（本对话已加载）

- solve_with_z3：短任务同步求解（≤30s），适用于逻辑谜题、规则蕴含、调度、博弈等
- start_z3_job：长任务后台求解（子进程，硬超时 300s）；立即返回 job_id
- check_job / kill_job：轮询进度或强制终止（always-on，与 python/ortools 后台任务共用）
- 代码必须按「翻译表 → 求解 → 复核」三段式；长任务用 start_z3_job 后每隔数秒 check_job，
  不必在一轮里死等；失控时用 kill_job（真正杀进程，不是假超时）
- 转述结果必须带翻译依据和复核结论；编码范式见 `logic-reasoning` 技能
- 注意：需在 Settings →「推理求解器」中安装 z3-solver 后方可使用
"""

OR_PACK_PROMPT = """## 运筹优化（本对话已加载）

- solve_with_ortools：短/中任务同步求解（≤60s），适用排班调度、线性规划、装箱背包、资源分配
- start_ortools_job：大规模 MIP/CP-SAT 后台求解（子进程，硬超时 300s）；立即返回 job_id
- check_job / kill_job：轮询进度或强制终止（always-on，与 z3/python 后台任务共用）
- CP-SAT 代码：from ortools.sat.python.cp_model import CpModel, CpSolver
- LP/MIP 代码：from ortools.linear_solver import pywraplp
- 代码必须按「建模 → 求解 → 解读」三段式，CP-SAT 建议设置 max_time_in_seconds
- 转述前必须说明建模依据和最优解验证结论；编码范式见 `operations-research` 技能
- 注意：需在 Settings →「推理求解器」中安装 ortools 后方可使用
- V1 不支持路由模块（VRP/TSP）；路径规划场景请告知用户该限制
"""

GAME_THEORY_PACK_PROMPT = """## 博弈决策（本对话已加载）

- solve_with_openspiel：短任务同步求解（≤60s），适用于矩阵博弈纳什均衡、扑克 GTO、
  重复博弈模拟、讨价还价谈判、拍卖机制比较
- start_openspiel_job：长任务后台求解（子进程，硬超时 300s）；立即返回 job_id
- check_job / kill_job：轮询进度或强制终止（always-on，与 z3/ortools/python 后台任务共用）
- 代码必须按「建模 → 求解 → 解读」三段式；可用 import pyspiel / open_spiel / math / numpy
- 注意：需在 Settings →「推理求解器」中安装 open-spiel 后方可使用
- 编码范式见 `game-theory` 技能
"""


@dataclass(frozen=True)
class ToolPack:
    id: str
    name: str
    description: str
    tools: tuple[BaseTool, ...]
    keywords: tuple[str, ...]
    prompt: str


PACK_CATALOG: dict[str, ToolPack] = {
    "academic": ToolPack(
        id="academic",
        name="学术 API",
        description="论文/数据集/开放指标（OpenAlex、DataCite、Semantic Scholar 等）",
        tools=ACADEMIC_TOOLS,
        keywords=(
            "论文",
            "文献",
            "数据集",
            "doi",
            "openalex",
            "datacite",
            "semantic scholar",
            "crossref",
            "europe pmc",
            "world bank",
            "学术",
            "引用",
            "bibliography",
            "dataset",
        ),
        prompt=ACADEMIC_PACK_PROMPT,
    ),
    "media": ToolPack(
        id="media",
        name="媒体生成",
        description="生图 / 搜图 / TikZ 学术绘图 / 程序化视频",
        tools=MEDIA_TOOLS,
        keywords=(
            "配图",
            "生图",
            "生成图片",
            "封面图",
            "插画",
            "搜图",
            "视频",
            "视频脚本",
            "教学视频",
            "演示视频",
            "文字动画",
            "generate image",
            "cover image",
            "video",
            "tikz",
            "latex",
            "流程图",
            "架构图",
        ),
        prompt=MEDIA_PACK_PROMPT,
    ),
    "database": ToolPack(
        id="database",
        name="用户数据库",
        description="用户数据库（含权限规则）",
        tools=tuple(DATABASE_TOOLS),
        keywords=(
            "数据库",
            "sql",
            "表",
            "查询数据",
            "insert",
            "数据分析",
        ),
        prompt=DATABASE_PACK_PROMPT,
    ),
    "graph": ToolPack(
        id="graph",
        name="知识图谱",
        description="笔记知识图谱查询",
        tools=tuple(GRAPH_LIGHT_TOOLS),
        keywords=(
            "知识图谱",
            "图谱",
            "实体",
            "关联笔记",
            "cypher",
            "实体画像",
            "graph",
            "entity",
            "related notes",
        ),
        prompt=GRAPH_PACK_PROMPT,
    ),
    "logic": ToolPack(
        id="logic",
        name="逻辑推理",
        description="Z3 约束求解：逻辑谜题、规则蕴含检查、调度可行性、博弈均衡验证（需安装 z3-solver）",
        tools=tuple(LOGIC_TOOLS) + LOGIC_ASYNC_TOOLS,
        keywords=(
            "逻辑推理",
            "约束满足",
            "逻辑谜题",
            "斑马谜题",
            "爱因斯坦谜题",
            "排班",
            "调度",
            "统筹",
            "证明",
            "蕴含",
            "博弈",
            "纳什均衡",
            "z3",
            "smt",
            "可满足性",
        ),
        prompt=LOGIC_PACK_PROMPT,
    ),
    "operations_research": ToolPack(
        id="operations_research",
        name="运筹优化",
        description="OR-Tools 运筹优化：线性规划、整数规划、排班调度、背包装箱、资源分配（需安装 ortools）",
        tools=tuple(OR_TOOLS) + OR_TOOLS_ASYNC,
        keywords=(
            "最优",
            "最优化",
            "最小化",
            "最大化",
            "线性规划",
            "整数规划",
            "混合整数",
            "运筹",
            "运筹学",
            "资源分配",
            "生产计划",
            "预算分配",
            "投资组合",
            "背包",
            "装箱",
            "排班优化",
            "班次优化",
            "cp-sat",
            "ortools",
            "or-tools",
            "lp",
            "mip",
            "minimize",
            "maximize",
            "linear programming",
            "scheduling optimization",
            "assignment problem",
            "knapsack",
            "bin packing",
        ),
        prompt=OR_PACK_PROMPT,
    ),
    "game_theory": ToolPack(
        id="game_theory",
        name="博弈决策",
        description="OpenSpiel 博弈分析：纳什均衡、扑克 GTO、投标拍卖、讨价还价、重复博弈演化（需安装 open-spiel）",
        tools=tuple(GAME_THEORY_TOOLS) + GAME_THEORY_ASYNC_TOOLS,
        keywords=(
            "博弈",
            "纳什均衡",
            "囚徒困境",
            "零和",
            "混合策略",
            "占优策略",
            "扑克",
            "gto",
            "德州",
            "bluff",
            "诈唬",
            "期望收益",
            "ev",
            "投标",
            "拍卖",
            "竞价",
            "出价",
            "报价",
            "谈判",
            "讨价还价",
            "bargaining",
            "batna",
            "以牙还牙",
            "tit-for-tat",
            "重复博弈",
            "演化博弈",
            "openspiel",
            "open-spiel",
            "pyspiel",
            "game theory",
            "nash equilibrium",
        ),
        prompt=GAME_THEORY_PACK_PROMPT,
    ),
}


def get_pack_meta(pack_id: str) -> dict[str, Any] | None:
    pack = PACK_CATALOG.get(pack_id)
    if pack is None:
        return None
    return {"id": pack.id, "name": pack.name, "description": pack.description}


def build_pack_catalog(loaded_ids: set[str]) -> str:
    lines = [
        "## 工具包目录",
        "需要下列能力时，先调用 `load_tool_pack(pack_id)`，再使用包内工具；未加载则不可调用。",
    ]
    for pack_id, pack in PACK_CATALOG.items():
        loaded = " [已加载]" if pack_id in loaded_ids else ""
        lines.append(f"- {pack_id}{loaded} — {pack.description}")
    return "\n".join(lines)


def _tools_for_pack(pack_id: str, tier: str) -> list[BaseTool]:
    pack = PACK_CATALOG[pack_id]
    if pack_id == "graph" and tier == "full":
        return list(GRAPH_LIGHT_TOOLS) + list(GRAPH_FULL_EXTRA)
    return list(pack.tools)


def tools_for_packs(pack_ids: list[str], tier: str = "full") -> list[BaseTool]:
    seen: set[str] = set()
    result: list[BaseTool] = []
    for pack_id in pack_ids:
        if pack_id not in PACK_CATALOG:
            continue
        for tool in _tools_for_pack(pack_id, tier):
            if tool.name not in seen:
                seen.add(tool.name)
                result.append(tool)
    return result


def pack_prompt_sections(pack_ids: list[str]) -> list[str]:
    sections: list[str] = []
    seen: set[str] = set()
    for pack_id in pack_ids:
        if pack_id in seen or pack_id not in PACK_CATALOG:
            continue
        seen.add(pack_id)
        prompt = PACK_CATALOG[pack_id].prompt.strip()
        if prompt:
            sections.append(prompt)
    return sections


_LOGIC_GOAL_CUES = (
    "是否可行", "能否可行", "是否可能", "能否同时", "是否同时", "同时满足",
    "有没有矛盾", "是否矛盾", "是否冲突", "是否一致", "能否成立", "是否成立",
    "是否必然", "能否推出", "是否推出", "是否唯一", "唯一解", "最优安排",
    "怎么安排", "如何安排", "怎样安排", "怎么分配", "如何分配", "怎样分配",
    "怎么排", "如何排", "给出安排", "给出分配",
    "is it possible", "is this possible", "is it feasible", "feasibility",
    "is it consistent", "is this consistent", "contradiction", "satisfiable",
    "necessarily follows", "does it follow", "unique solution", "optimal assignment",
    "schedule", "allocate", "assignment",
)

_LOGIC_CONSTRAINT_CUES = (
    "必须", "不能", "不得", "只能", "至少", "至多", "最多", "最少", "恰好",
    "如果", "那么", "若", "则", "否则", "除非", "当且仅当", "推出", "蕴含",
    "先于", "晚于", "早于", "相邻", "互斥", "不相容", "分别", "每个", "任一",
    "前提", "条件", "规则", "限制",
    "must", "cannot", "can't", "may not", "only", "at least", "at most", "exactly",
    "if", "then", "unless", "implies", "before", "after", "adjacent", "exclusive",
    "each", "every", "constraint", "constraints", "rule", "rules", "premise", "premises",
)

_LOGIC_RELATION_CUES = (
    "推出", "蕴含", "如果", "那么", "若", "则", "当且仅当",
    "implies", "if", "then", "iff",
)


def _cue_count(text: str, cues: tuple[str, ...]) -> int:
    count = 0
    for cue in cues:
        if cue.isascii():
            pattern = rf"(?<![a-z0-9]){re.escape(cue)}(?![a-z0-9])"
            count += len(re.findall(pattern, text))
        else:
            count += text.count(cue)
    return count


def is_logic_reasoning_candidate(user_text: str) -> bool:
    """识别未显式点名 Z3、但适合形式化约束求解的高置信问题。

    判定刻意保守：必须同时具备求解目标，以及约束/关系/多个命名对象之一。
    因此“分析方案优缺点”“这个方案有没有问题”等开放式定性分析不会误触发。
    """
    text = " ".join(user_text.casefold().split())
    if not text:
        return False

    goal_hits = _cue_count(text, _LOGIC_GOAL_CUES)
    if goal_hits == 0:
        return False

    constraint_hits = _cue_count(text, _LOGIC_CONSTRAINT_CUES)
    relation_hits = _cue_count(text, _LOGIC_RELATION_CUES)
    latin_entities = set(re.findall(r"(?<![a-z0-9])[a-z](?![a-z0-9])", text))
    chinese_entities = set(re.findall(r"[甲乙丙丁戊己庚辛壬癸]", text))
    named_entity_count = len(latin_entities) + len(chinese_entities)

    return (
        constraint_hits >= 1
        or relation_hits >= 2
        or named_entity_count >= 3
    )


_GT_GOAL_CUES = ("应该怎么", "最优策略", "怎么出价", "怎么报价", "该怎么打", "怎么应对")
_GT_ADVERSARIAL_CUES = ("对手", "竞争对手", "对方", "竞对", "敌方", "另一方", "其他玩家")


def is_game_theory_candidate(user_text: str) -> bool:
    """识别未点名 OpenSpiel 但适合博弈分析的问题。

    必须同时出现「决策目标线索」和「对抗/多方线索」才触发。
    """
    text = " ".join(user_text.casefold().split())
    if not text:
        return False
    goal_hits = _cue_count(text, _GT_GOAL_CUES)
    adversarial_hits = _cue_count(text, _GT_ADVERSARIAL_CUES)
    return goal_hits >= 1 and adversarial_hits >= 1


def match_pack_ids(user_text: str) -> list[str]:
    text = user_text.casefold()
    matched: list[str] = []
    for pack_id, pack in PACK_CATALOG.items():
        if any(kw.casefold() in text for kw in pack.keywords):
            matched.append(pack_id)
    if "logic" not in matched and is_logic_reasoning_candidate(user_text):
        matched.append("logic")
    if "game_theory" not in matched and is_game_theory_candidate(user_text):
        matched.append("game_theory")
    return matched
