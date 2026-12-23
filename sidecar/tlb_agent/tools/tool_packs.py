"""Agent 工具包定义：academic / media / database / logic 按需加载。"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from langchain_core.tools import BaseTool

from tlb_agent.tools.academic import (
    get_world_bank_indicator,
    save_data_file,
    search_academic,
)
from tlb_agent.tools.search import search_arxiv, search_github, search_wikipedia
from tlb_agent.tools.browser import playwright_browse, playwright_interact
from tlb_agent.tools.browser_cef import browser_act, browser_observe, browser_tabs
from tlb_agent.tools.terminal import terminal_observe, terminal_send, terminal_sessions
from tlb_agent.tools.device_capture import (
    capture_camera,
    capture_screen,
    inspect_camera,
    inspect_screen,
)
from tlb_agent.tools.database import DATABASE_TOOLS
from tlb_agent.tools.image_generation import generate_image
from tlb_agent.tools.image_search import search_image
from tlb_agent.tools.logic import LOGIC_TOOLS
from tlb_agent.tools.local_models import manage_local_models
from tlb_agent.tools.async_exec import start_z3_job, start_ortools_job, start_openspiel_job
from tlb_agent.tools.operations_research import OR_TOOLS
from tlb_agent.tools.game_theory import GAME_THEORY_TOOLS
from tlb_agent.tools.tikz import render_tikz
from tlb_agent.tools.video_generation import generate_video_script
from tlb_agent.tools.presentation import presentation

LOGIC_ASYNC_TOOLS = (start_z3_job,)
OR_TOOLS_ASYNC = (start_ortools_job,)
GAME_THEORY_ASYNC_TOOLS = (start_openspiel_job,)


ACADEMIC_TOOLS = (
    # 学术文献库
    search_academic,
    # 三个专项检索源（REQ-297）：从常驻迁入，随包按需挂载。
    search_arxiv,
    search_github,
    search_wikipedia,
    save_data_file,
    get_world_bank_indicator,
)

LOCAL_MODEL_TOOLS = (manage_local_models,)

LOCAL_MODEL_PACK_PROMPT = (
    "## 本地模型（本对话已加载）\n"
    "manage_local_models(action='list') 查看推荐模型与用户模型及其安装状态；\n"
    "用户给出 GGUF 地址或说“帮我下载某个模型”时，用 action='install' + url 开始下载"
    "（支持 HuggingFace 直链、blob 链接或 owner/repo/文件名 简写），下载在后台进行，"
    "随后用 list 确认 installed 是否变为 true；删除用户添加的模型用 action='remove' + model_id。\n"
    "模型文件不做内容校验，但只接受 HTTPS 单文件 .gguf。"
)


MEDIA_TOOLS = (
    generate_image,
    search_image,
    generate_video_script,
    render_tikz,
)

ACADEMIC_PACK_PROMPT = (
    "学术检索统一用 search_academic(query, source=...)："
    "openalex / crossref / datacite / semantic_scholar / europe_pmc 五个库，其余参数一致；"
    "国家发展指标用 get_world_bank_indicator。API 细节见 `open-data-apis` 技能。"
    "专项来源按需挑：arXiv 预印本（含 PDF 链接）用 search_arxiv（五库里没有 arXiv，"
    "计算机/物理/数学新论文优先它）；找开源实现、现成库或工具用 search_github"
    "（可按语言过滤）；查概念定义、人物、事件等背景用 search_wikipedia"
    "（中文查不到自动转英文）。"
)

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


BROWSER_TOOLS = (
    browser_observe,
    browser_act,
    browser_tabs,
    playwright_browse,
    playwright_interact,
)

CAPTURE_TOOLS = (
    capture_screen,
    inspect_screen,
    capture_camera,
    inspect_camera,
)

BROWSER_PACK_PROMPT = (
    "browser_observe / browser_act / browser_tabs 直驱**人机协作浏览器**窗口："
    "窗口没打开时会自动打开再操作，用户接管（「我来操作」）时拒绝；"
    "playwright_browse 用无头浏览器打开新页面。playwright_interact 与 browser_act 属需授权动作。"
)

CAPTURE_PACK_PROMPT = (
    "判断类问题（有没有/是不是/选哪个/打分/定位）直接给 inspect_screen / inspect_camera 传 questions，"
    "走判断模型（Jev），不要先传 prompt 让视觉模型描述一遍再回头调 judge_image。"
    "只有确实需要自由描述细节时才用 prompt。capture_* 只保存文件不分析。"
    "看外部桌面/IDE/浏览器用 inspect_screen(target='desktop')；观察现实场景用 inspect_camera。"
    "两者都是高权限工具，调用前会请求授权。"
)

@dataclass(frozen=True)
class ToolPack:
    id: str
    name: str
    description: str
    tools: tuple[BaseTool, ...]
    keywords: tuple[str, ...]
    prompt: str
    # 自动预加载开关。应用包设 False：只说「打开设置」「Agent」「PPT」不应挂载整套
    # 应用工具，必须由模型显式 load_tool_pack（设计 5.3）。
    auto_preload: bool = True
    # 允许装配的额度档位。应用包首期只放行 full（设计 5.4）。
    supported_tiers: tuple[str, ...] = ("full", "light", "tiny")
    # 目录投影粒度。summary 表示目录里只留一行 ID+用途，不展开工具名与摘要。
    catalog_detail: str = "full"


def _mcp_registry_tools():
    from tlb_agent.mcp.catalog_tool import (
        add_mcp_server_draft,
        draft_mcp_server,
        search_mcp_registry,
    )

    return (search_mcp_registry, draft_mcp_server, add_mcp_server_draft)


# 应用控制改为按需包：四个包共享同一个 app_inspect 实例（设计 5.2/5.3），
# 装配时按名称去重才不会因包顺序产生不同的说明。
from tlb_agent.tools.app_control import (  # noqa: E402
    open_settings_tab,
    open_target,
    open_view,
    open_workspace_file,
)
from tlb_agent.tools.app_inspect import app_inspect  # noqa: E402
from tlb_agent.tools.agent_control import agent_control  # noqa: E402
from tlb_agent.tools.agent_submit import agent_submit  # noqa: E402
from tlb_agent.tools.document_control import document_control  # noqa: E402
from tlb_agent.tools.settings_control import settings_control  # noqa: E402

APP_PACK_PROMPT = """## 应用控制（本对话已加载）

- app_inspect：读取当前应用状态（当前页面、视图、设置栏目、已脱敏配置）
- open_view：切换应用页面（workspace / gallery / projects / agent / git / settings / inbox）
- open_target：一次切到「页面 + 项目的哪个标签 + Gallery 分区」；带 project_id 会同时切
  工作区树与项目页（当前文件有未保存修改时被拒，先让用户决定）；project_tab 只对
  view=projects 有效，gallery_section 只对 view=gallery 有效
- open_workspace_file：打开项目工作区文件；列目录传 kind="directory"
- open_settings_tab：打开设置并切到指定栏目（tools / llm / runtime / appearance）
- document_control：文档翻页与放映（show_page / present / exit_present / next / prev）
- agent_submit：把一条消息提交给某个会话（只确认「已受理」，不等回复）

每次调用返回 JSON：status / code / executionKnown / actionId / intentLedger。
status=accepted 表示已收件但界面尚未确认；executionKnown=false 表示可能已执行也可能没有，
必须按同一 actionId 查询，不得重发。intentLedger=unavailable 表示本轮没有运行身份，
该动作不具备幂等保证。

### 文档控制
`document_control(action, page)` 是翻页与放映的唯一通道。翻页回执默认带回该页文本
（result.pageText，过长会截断并标 pageTextTruncated），可直接据此讲解，不必再读整个文件。
result.pageTextUnavailable 表示该格式不给页级文本（表格、纯图片扫描件等），
不是「这一页是空的」，此时应改用视觉工具而不是等文本。
表格文件没有分页，会返回 unsupported——工作表切换目前没有公开接口，需要时如实说明缺口，
不要用点击标签页冒充成功。
应用内翻页与放映不要用屏幕点击、按键模拟或 AX 遍历：那条路要拿 PID、遍历元素树，
一次往返接近一秒，而且只能靠元素变化猜结果。

### 会话控制
`agent_control(action, ...)` 管 Agent 页的会话选择、模型配置与草稿：select_conversation /
set_model / set_effort / inherit_global / add_attachment / remove_attachment /
append_text / replace_text。它**不发送消息**，也没有 send 这个 action。
回执 result 带回 provider / model / effort / efforts / selectionRevision / draftTextLength 快照，
可直接据它汇报。
档位不被支持时返回 invalid_args 并列出合法选项——照实转述，不要自己猜一个近似档位。
sidecar 未就绪时返回 not_ready：那是「无法确认能力」，不是「该模型没有档位」。
跨域会话会被拒绝（伙伴窗口与主 Agent 不互通），不要靠猜 id 绕过。

改草稿默认用 append_text（追加，不覆盖）。要整段替换必须用 replace_text 并带上
当前的 expected_revision（上一次草稿回执的 snapshot 或读取结果里有）。
返回 revision_conflict 说明用户在这期间自己改了草稿——**不要重试同一段文本**，
先重新读取当前内容再决定。改写草稿不等于发送：用户没让它发，就停在这里。

附件只收**工作区相对路径**（如 `docs/report.pdf`）。绝对路径、`file://` 与 URL 一律拒绝：
这条通道由你触发，收绝对路径等于把整个文件系统变成可读区。用户问「能不能加桌面上那个文件」，
让他自己在文件对话框里选，不要拼 `../` 试图绕过。
回执只给 name / mimeType / size / path，**不含正文**；要看内容用文档读取工具，
不要把附件回执当文件内容汇报。同一文件重复添加是幂等的，会返回「已在附件里」而不是变成两份。

### 提交
`agent_submit(text, conversation_id?)` 把一条消息交给某个会话；回执 status 是
started（已开始生成）或 queued（该会话正在运行，已进入待发队列）——**两者都只代表已受理**，
不表示已经有回复。

提交后不要等回复、不要轮询该会话：这条调用本身就在某一轮对话里，
等待会和正在跑的那一轮互相阻塞。用户想「发完再看看它怎么答」，那个回复会出现在目标会话里，
由用户自己查看；你如实汇报提交到了哪个会话即可。

### 设置控制
`settings_control(action, section, changes?)` 管首批设置字段：appearance（theme / locale）
与 llm_profile（model / reasoningEffort / maxOutputTokens / temperature / contextWindowTokens）。

stage 只写草稿、**不生效**；commit 才保存。commit 回执不是 completed 之前，不要说「已经改好了」。
同一个 section 同时只能有一份草稿：返回「已有另一个草稿」时先把旧的 commit 或 discard，
不要另起一份——两份草稿就是两个真源。
返回 revision_conflict 说明配置在暂存之后被人工改过：**不要重试**，重新读取再决定，
否则会拿旧草稿覆盖用户刚手动改的设置。
llm_profile 的 commit 只保存、不激活，回执会写明「尚未激活，当前运行仍用旧配置」——照实转述。
全局激活与 sidecar 重启属于用户操作，本工具会直接拒绝 activate / restart 类字段，不要换字段名重试。

不要为了「看看」加载应用包；确认用户要操作当前应用时再加载。"""


PACK_CATALOG: dict[str, ToolPack] = {
    "presentation": ToolPack(
        id="presentation", name="交互结果展示",
        description="白板/Excalidraw、交互页面、数学/科学图形、3D/CAD与历史状态恢复",
        tools=(presentation,), keywords=("白板", "excalidraw", "交互页面", "数学讲解", "参数", "可视化", "三维", "3d", "cad", "化学"),
        prompt="先presentation(action='describe',args={})按需读取共享presentation-authoring技能与模板。"
               "具体操作可describe(args={for_action:操作名})取参数schema；result_id和版本来自回执。"
               "依赖动态获取，页面验证后保存，不修改用户项目依赖。语音保持简短。",
        auto_preload=False, supported_tiers=("full",), catalog_detail="summary",
    ),
    # 应用控制合成一个包。原先按导航/文档/会话/设置拆成四个，代价是 app_inspect 这类
    # 共享工具在目录里重复出现四遍，模型还得先判断该加载哪个；合并后一次加载拿全部前台能力。
    # 仍然 auto_preload=False：只说「打开设置」「PPT」不该把整套应用工具挂上去。
    "app_control": ToolPack(
        id="app_control",
        name="应用控制",
        description="查看应用状态、切换页面与项目/标签/Gallery 分区、打开工作区文件 / 设置栏目，控制文档翻页放映、会话模型档位与首批设置字段",
        tools=(
            app_inspect,
            open_view,
            open_target,
            open_workspace_file,
            open_settings_tab,
            document_control,
            agent_control,
            agent_submit,
            settings_control,
        ),
        keywords=(
            "打开页面",
            "打开设置",
            "打开文件",
            "应用状态",
            "当前页面",
            "app inspect",
            "ppt",
            "演示文稿",
            "幻灯片",
            "excel",
            "工作表",
            "翻页",
            "放映",
            "讲解文档",
            "草稿",
            "附件",
            "会话模型",
            "思考档位",
            "发送消息",
            "应用设置",
            "偏好设置",
            "界面语言",
            "模型配置",
        ),
        prompt=APP_PACK_PROMPT,
        auto_preload=False,
        supported_tiers=("full",),
        catalog_detail="summary",
    ),
    "mcp_registry": ToolPack(
        id="mcp_registry",
        name="MCP 服务目录",
        description="搜索官方 MCP 服务目录并把候选写入草稿（只写草稿，不会自动启用或连接）",
        tools=_mcp_registry_tools(),
        keywords=("mcp", "服务目录", "registry", "第三方服务", "连接器", "插件", "推荐 mcp", "添加 mcp"),
        prompt=(
            "## MCP 服务目录（本对话已加载）\n"
            "search_mcp_registry 只读搜索官方目录；draft_mcp_server 把目录候选写成草稿；"
            "add_mcp_server_draft 按用户给出的命令或 URL 写自定义服务草稿。\n"
            "用户要求添加/接入 MCP 服务时，先判断属于哪条路径：\n"
            "1) 官方目录里有的：先搜索，说明来源、运行方式与所需环境变量名，"
            "再调用 draft_mcp_server（服务名与 option_index 必须取自搜索结果）；\n"
            "2) 用户自己给出启动命令或 URL 的（自建/私有服务、本地二进制）："
            "直接调用 add_mcp_server_draft，命令必须逐字来自用户消息，不得编造或补全参数；"
            "搜索目录查不到时不要下结论说无法添加，改走这条路径。\n"
            "两种草稿都不会连接或启用，也不执行任何命令；必须告诉用户还需到设置 → MCP 服务"
            "填写密钥值并确认连接。不要编造服务，也不要声称已经连接成功。"
        ),
    ),
    "local_model": ToolPack(
        id="local_model",
        name="本地 AI 模型",
        description="列出、下载、删除本机本地 AI 模型（GGUF）",
        tools=LOCAL_MODEL_TOOLS,
        keywords=(
            "下载模型", "本地模型", "本地 ai 模型", "本地ai模型", "安装模型", "模型地址",
            "gguf", "local model", "local ai model", "download model",
        ),
        prompt=LOCAL_MODEL_PACK_PROMPT,
    ),
    "academic": ToolPack(
        id="academic",
        name="学术与资料检索",
        description="论文/百科/开源仓库/数据集/开放指标（arXiv、GitHub、Wikipedia、OpenAlex 等）",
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
            # 专项来源关键词（REQ-297）：三者从常驻迁出后，靠这些词触发预加载，
            # 否则用户点名 arXiv / GitHub / 维基百科时工具面里没有对应工具。
            "arxiv",
            "预印本",
            "preprint",
            "github",
            "代码仓库",
            "开源项目",
            "开源库",
            "维基",
            "百科",
            "wikipedia",
            "wiki",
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
    "terminal": ToolPack(
        id="terminal",
        name="人机协作终端",
        description="主智能体操作独立终端窗口中用户已交还的同一个本地PTY会话；无另起shell或抢回操作权入口",
        tools=(terminal_sessions, terminal_observe, terminal_send),
        keywords=("协作终端", "终端窗口", "操作终端", "terminal", "SSH终端"),
        prompt=("先terminal_sessions明确用户指定的session_id，再terminal_observe读取屏幕和epoch。"
                "terminal_send使用同一会话和最新epoch，动作ID保持稳定；输入成功不等于命令完成。"
                "用户接管、观察滞后、窗口失联即停；未知结果先核对，不得换ID重发。"
                "终端目前先交付本地PTY，SSH连接管理后续接入。仍须遵守原任务作用域及外部副作用授权。"),
    ),
    "browser": ToolPack(
        id="browser",
        name="人机协作浏览器",
        description="驱动人机协作浏览器窗口（没打开会自己打开）、无头浏览器打开页面与交互填表",
        tools=BROWSER_TOOLS,
        keywords=(
            "人机协作浏览器",
            "浏览器",
            "网页操作",
            "打开网页",
            "点击按钮",
            "填表",
            "登录网站",
            "标签页",
            "browser",
            "playwright",
            "web automation",
        ),
        prompt=BROWSER_PACK_PROMPT,
    ),
    "capture": ToolPack(
        id="capture",
        name="屏幕与摄像头",
        description="截屏、查看外部桌面/IDE、摄像头拍照与多模态识别",
        tools=CAPTURE_TOOLS,
        keywords=(
            "截图",
            "截屏",
            "看看屏幕",
            "屏幕上的",
            "摄像头",
            "拍照",
            "摄像头画面",
            "screenshot",
            "camera",
        ),
        prompt=CAPTURE_PACK_PROMPT,
    ),
}


# 四个应用包已合并为 app_control。旧 id 保留重定向：历史对话、技能说明或模型记忆里
# 仍可能写着 app_navigation / app_document，直接回「未知工具包」会让它改去猜包名。
_PACK_ALIASES: dict[str, str] = {
    "app_navigation": "app_control",
    "app_document": "app_control",
    "app_agent": "app_control",
    "app_settings": "app_control",
}


def resolve_pack_id(pack_id: str) -> str:
    """把已合并的旧包 id 解析到当前包；未登记的 id 原样返回。"""
    return _PACK_ALIASES.get(pack_id, pack_id)


class _AliasAwareCatalog(dict):
    """查表时认旧 id，遍历时只给真实包。

    `load_tool_pack` 用 `pack_id not in PACK_CATALOG` 判断存在性、用 `PACK_CATALOG[pack_id]`
    取包；而工具目录与设置页是遍历 items() 的。前者需要旧 id 生效，后者不能被污染——
    否则和应用包会在目录里重复出现，正是这次合并要消掉的问题。
    """

    def __contains__(self, key: object) -> bool:
        return super().__contains__(resolve_pack_id(key) if isinstance(key, str) else key)

    def __getitem__(self, key):
        return super().__getitem__(resolve_pack_id(key) if isinstance(key, str) else key)

    def get(self, key, default=None):
        return super().get(resolve_pack_id(key) if isinstance(key, str) else key, default)


PACK_CATALOG = _AliasAwareCatalog(PACK_CATALOG)


def get_pack_meta(pack_id: str) -> dict[str, Any] | None:
    pack = PACK_CATALOG.get(resolve_pack_id(pack_id))
    if pack is None:
        return None
    return {"id": pack.id, "name": pack.name, "description": pack.description}


def _tool_brief(tool: BaseTool, limit: int = 16) -> str:
    """取工具用途的首句短语，供目录做「能干什么」判断，不搬运参数。"""
    text = " ".join((tool.description or "").strip().split())
    text = re.sub(r"（[^）]*）", "", text).strip()
    for sep in ("。", "；", "，", "：", " - "):
        head = text.split(sep, 1)[0].strip()
        if len(head) >= 4:
            text = head
            break
    if len(text) <= limit:
        return text
    cut = text[:limit]
    # 截断落在英文/路径中间时回退到前一个空格，避免留下 "agent-scratch/da…" 这类噪音。
    if re.search(r"[A-Za-z0-9/_.-]$", cut) and " " in cut:
        cut = cut[: cut.rfind(" ")]
    return cut.rstrip() + "…"


def build_pack_catalog(loaded_ids: set[str]) -> str:
    lines = [
        "## 工具包目录",
        "需要下列能力时先调用 `load_tool_pack(pack_id)`；不确定工具在哪个包时，先用 `search_tools(query)` 按用途检索。未加载的工具不可调用。",
    ]
    for pack_id, pack in PACK_CATALOG.items():
        loaded = " [已加载]" if pack_id in loaded_ids else ""
        lines.append(f"- {pack_id}{loaded} — {pack.description}")
        if pack.catalog_detail != "full":
            # summary 投影：目录里只留一行 ID+用途，完整工具说明靠 search/load 按需取，
            # 避免应用包把工具名与摘要每轮常驻在上下文里（设计 5.4）。
            continue
        briefs: list[str] = []
        for tool in pack.tools:
            brief = _tool_brief(tool)
            briefs.append(f"{tool.name}（{brief}）" if brief else tool.name)
        lines.append(f"  - 工具：{'、'.join(briefs)}")
    return "\n".join(lines)


def _tools_for_pack(pack_id: str, tier: str) -> list[BaseTool]:
    pack = PACK_CATALOG.get(resolve_pack_id(pack_id))
    if pack is None:
        return []
    if tier not in pack.supported_tiers:
        # 装配兜底：低档位不放出未验收的工具。真正的「明确拒绝」在 load_tool_pack，
        # 这里只是防止绕过 loader 的其他装配路径悄悄放行。
        return []
    return list(pack.tools)


def tools_for_packs(pack_ids: list[str], tier: str = "full") -> list[BaseTool]:
    seen: set[str] = set()
    result: list[BaseTool] = []
    for pack_id in pack_ids:
        for tool in _tools_for_pack(pack_id, tier):
            if tool.name not in seen:
                seen.add(tool.name)
                result.append(tool)
    return result


def pack_prompt_sections(pack_ids: list[str]) -> list[str]:
    sections: list[str] = []
    seen: set[str] = set()
    for pack_id in pack_ids:
        resolved = resolve_pack_id(pack_id)
        if resolved in seen or resolved not in PACK_CATALOG:
            continue
        seen.add(resolved)
        prompt = PACK_CATALOG[resolved].prompt.strip()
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
