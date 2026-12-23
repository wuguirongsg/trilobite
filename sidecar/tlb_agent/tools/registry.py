"""工具注册表：按 allowlist 动态返回可选工具列表。

内置工具（always-on，不可关闭）：
  get_current_time, calculator, search_workspace_semantic
  list_dir, read_file, search_files, write_file, edit_file
  fetch_webpage, read_document（PDF/Word/Excel/PPT/文本统一入口）
  web_search
  shell_exec        — vault 内 shell（无需授权）
  python_repl       — Python 执行（高权限；不是隔离沙箱）
  search_tools      — 在按需包里检索具体工具（工具级发现）

需用户实时授权（auth_required SSE 弹窗）：
  shell_exec_global  — 任意目录 shell
  curl_fetch         — curl 网络请求
  wget_download      — wget 下载
  playwright_interact / capture_* / inspect_* — 已移入按需包 browser / capture，仍属授权类

按需加载的工具包（tool_packs，见 tool_packs.py）：
  academic  — search_academic, search_arxiv, search_github, search_wikipedia,
              save_data_file, get_world_bank_indicator
  media     — generate_image, search_image, generate_video_script
  browser   — browser_observe/act/tabs, playwright_browse/interact
  capture   — capture_screen/inspect_screen, capture_camera/inspect_camera
  database  — list_databases, query_database, insert_rows, …
  graph     — note_graph_status, search_entities, query_graph_cypher, …
  logic     — solve_with_z3 / start_z3_job（Z3 约束求解；长任务用异步 job）

可选工具（需在 allowlist 中声明才加载，已基本弃用）：
  filesystem_read  — 读取 vault 内文件
  filesystem_write — 写入 vault 内文件
  filesystem_list  — 列出 vault 内目录
"""

from __future__ import annotations

from langchain_core.tools import BaseTool

from tlb_agent.tools.advanced import (
    curl_fetch,
    filesystem_list,
    filesystem_read,
    filesystem_write,
    python_repl,
    shell_exec,
    shell_exec_global,
    wget_download,
)
from tlb_agent.tools.async_exec import check_job, kill_job, start_python_job
from tlb_agent.tools.browser import playwright_browse, playwright_interact
from tlb_agent.tools.browser_cef import browser_act, browser_observe, browser_tabs
from tlb_agent.tools.article_preview import fetch_article_previews
from tlb_agent.tools.crawler import fetch_webpage
from tlb_agent.tools.datasource import fetch_json
from tlb_agent.tools.documents import read_document
from tlb_agent.tools.database import DATABASE_TOOLS  # re-export for research_agent
from tlb_agent.tools.files import edit_file, list_dir, read_file, search_files, write_file
from tlb_agent.tools.logs import read_logs
from tlb_agent.tools.vision import read_image
from tlb_agent.tools.judge_image import judge_image
from tlb_agent.tools.video import read_video
from tlb_agent.tools.tool_search import search_tools
from tlb_agent.tools.device_capture import (
    capture_camera,
    capture_screen,
    inspect_camera,
    inspect_screen,
)
from tlb_agent.tools.search import web_search
from tlb_agent.tools.schedule import manage_schedule
from tlb_agent.tools.inbox import manage_inbox
from tlb_agent.tools.confirmation import request_confirmation

# 始终加载的工具
ALWAYS_ON_EXTRA: list[BaseTool] = [
    list_dir,
    read_file,
    search_files,
    write_file,
    edit_file,
    # 应用控制已迁至按需包（app_control），不再常驻：
    # 默认轮次的应用控制 schema 数为 0（设计 5.1）。
    read_logs,
    # 文件读取
    fetch_webpage,
    # 通用只读 JSON 数据源（REQ-107）：带 TTL 缓存与来源/时刻回填，不登记任何业务品类
    fetch_json,
    fetch_article_previews,
    read_document,
    read_image,
    # 图片判定（Jev）：是/否概率、选项分布、打分、Box 定位；与 read_image 互补，
    # 不依赖 Vision 模型配置，适合「是不是 / 哪个 / 打几分 / 在哪」这类判断。
    judge_image,
    # 视频理解（REQ-330）：抽帧 + 视觉模型；主对话的视频附件也走这条通道
    read_video,
    # 网络搜索
    # 专项检索（arXiv / GitHub / Wikipedia）已迁入按需包 academic（REQ-297）：
    # 三者实测占常驻 schema 的 5.6%，而日常提问主要落在 web_search 上。
    web_search,
    # shell（vault 内，无需授权）
    shell_exec,
    # Python 沙箱（同步短任务 + 异步长任务）
    python_repl,
    start_python_job,
    check_job,
    kill_job,
    # 工具级检索：不确定能力在哪个包时先搜，再用 load_tool_pack 加载。
    search_tools,
    # 需授权的工具（也是 always-on，但 research_agent 在调用前会先发 auth_required）
    shell_exec_global,
    curl_fetch,
    wget_download,
    # 浏览器与屏幕/摄像头已改为按需包（tool_packs: browser / capture）。
    # 工具名仍保留在 AUTH_REQUIRED_TOOLS / HIGH_PRIVILEGE 中，授权判定不受影响。
    # Agent 日程：单入口 manage_schedule（创建/查看/改期/暂停/立即执行/历史）。
    manage_schedule,
    # 应用内待办：单入口 manage_inbox（查看/关闭），让对话也能收尾。
    manage_inbox,
    # 模型主动请求人确认（REQ-291）：订单、付款、删除、改设置、对外发送、
    # 写工作区外路径这类动作，工具名和参数都看不出危险，只能由模型自己叫停。
    request_confirmation,
]

# 需要用户实时授权的工具名集合（research_agent 根据此集合决定是否弹授权窗）
AUTH_REQUIRED_TOOLS: frozenset[str] = frozenset({
    "shell_exec_global",
    "curl_fetch",
    "wget_download",
    "playwright_interact",
    "capture_screen",
    "inspect_screen",
    "capture_camera",
    "inspect_camera",
})

# 高权限工具集合（供审计/日志使用）
HIGH_PRIVILEGE: frozenset[str] = frozenset({
    "shell_exec",
    "shell_exec_global",
    "python_repl",
    "start_python_job",
    "capture_screen",
    "inspect_screen",
    "capture_camera",
    "inspect_camera",
    # 直驱用户浏览器窗口：能做到不可逆的提交，故登记为高权限（审计用）。
    # 不进 AUTH_REQUIRED_TOOLS——那会让长任务每步弹一次授权。
    "browser_act",
    "terminal_send",
})

# 可选工具（legacy，已基本被 always-on 工具取代）
_OPTIONAL: dict[str, BaseTool] = {
    "filesystem_read": filesystem_read,
    "filesystem_write": filesystem_write,
    "filesystem_list": filesystem_list,
}


def get_optional_tools(allowlist: list[str]) -> list[BaseTool]:
    return [_OPTIONAL[name] for name in allowlist if name in _OPTIONAL]


def parse_allowlist(raw: str) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for name in raw.split(","):
        name = name.strip()
        if name and name not in seen:
            seen.add(name)
            result.append(name)
    return result
