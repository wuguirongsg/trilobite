"""工具注册表：按 allowlist 动态返回可选工具列表。

内置工具（always-on，不可关闭）：
  get_current_time, calculator, search_workspace_semantic
  list_dir, read_file, search_files, write_file, edit_file
  fetch_webpage, read_pdf, read_word, read_excel, read_pptx, read_text
  web_search, search_arxiv, search_github, search_wikipedia
  shell_exec        — vault 内 shell（无需授权）
  python_repl       — Python 执行（高权限；不是隔离沙箱）
  playwright_browse — 只读浏览器抓取（无需授权）

需用户实时授权（auth_required SSE 弹窗）：
  shell_exec_global  — 任意目录 shell
  curl_fetch         — curl 网络请求
  wget_download      — wget 下载
  playwright_interact — 浏览器交互（click/fill/evaluate）

按需加载的工具包（tool_packs，见 tool_packs.py）：
  academic  — search_datacite, search_openalex, save_data_file, …
  media     — generate_image, search_image, generate_video_script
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
from tlb_agent.tools.documents import (
    read_excel,
    read_pdf,
    read_pptx,
    read_text,
    read_word,
)
from tlb_agent.tools.database import DATABASE_TOOLS  # re-export for research_agent
from tlb_agent.tools.files import edit_file, list_dir, read_file, search_files, write_file
from tlb_agent.tools.logs import read_logs
from tlb_agent.tools.vision import read_image
from tlb_agent.tools.device_capture import (
    capture_camera,
    capture_screen,
    inspect_camera,
    inspect_screen,
)
from tlb_agent.tools.app_control import (
    get_app_config,
    get_app_state,
    open_settings_tab,
    open_view,
    open_workspace_file,
)
from tlb_agent.tools.memory_tools import MEMORY_TOOLS
from tlb_agent.tools.search import (
    search_arxiv,
    search_github,
    search_wikipedia,
    web_search,
)

# 始终加载的工具
ALWAYS_ON_EXTRA: list[BaseTool] = [
    list_dir,
    read_file,
    search_files,
    write_file,
    edit_file,
    get_app_state,
    get_app_config,
    open_view,
    open_workspace_file,
    open_settings_tab,
    *MEMORY_TOOLS,
    read_logs,
    # 文件读取
    fetch_webpage,
    # 通用只读 JSON 数据源（REQ-107）：带 TTL 缓存与来源/时刻回填，不登记任何业务品类
    fetch_json,
    fetch_article_previews,
    read_pdf,
    read_word,
    read_excel,
    read_pptx,
    read_text,
    read_image,
    # 网络搜索
    web_search,
    search_arxiv,
    search_github,
    search_wikipedia,
    # shell（vault 内，无需授权）
    shell_exec,
    # Python 沙箱（同步短任务 + 异步长任务）
    python_repl,
    start_python_job,
    check_job,
    kill_job,
    # 浏览器（只读，无需授权）
    playwright_browse,
    # 浏览器窗口（Agent 直驱用户正在看的那个页面；未打开或用户已接管时明确拒绝）
    browser_observe,
    browser_act,
    browser_tabs,
    # 需授权的工具（也是 always-on，但 research_agent 在调用前会先发 auth_required）
    shell_exec_global,
    curl_fetch,
    wget_download,
    playwright_interact,
    capture_screen,
    inspect_screen,
    capture_camera,
    inspect_camera,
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
