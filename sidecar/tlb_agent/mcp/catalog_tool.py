"""Agent 可调用的只读目录搜索工具（推荐通道，只能写草稿）。"""

from __future__ import annotations

import json

from langchain_core.tools import tool

from tlb_agent.mcp import catalog


@tool
def search_mcp_registry(query: str) -> str:
    """搜索官方 MCP 服务目录，返回候选服务（名称、描述、运行方式与所需环境变量名）。
    只读，不会安装或启用任何服务；候选结果带来源与查询时刻。推荐后需用户在设置页确认再添加。
    query: 搜索关键词（英文效果更好），如 github、filesystem。"""
    try:
        result = catalog.search(query, limit=6)
    except catalog.CatalogError as exc:
        return f"目录查询失败：{exc}"
    return json.dumps(result, ensure_ascii=False)[:6000]


@tool
def draft_mcp_server(catalog_name: str, option_index: int = 0) -> str:
    """把官方目录里的一个候选服务写成草稿配置（不连接、不启用、不执行命令）。

    仅在用户明确要求「帮我添加/接入某个 MCP 服务」时使用。目录名与运行方式必须来自
    search_mcp_registry 的返回结果，不要自行编造服务名或命令。写入草稿后仍需用户在
    设置 → MCP 服务里填写环境变量值并确认连接，草稿本身不会启动任何进程。
    catalog_name: 目录中的服务名（search_mcp_registry 返回的 name 字段）
    option_index: 该候选的运行方式序号（返回结果 options 的下标，默认 0）"""
    from tlb_agent.mcp import store

    try:
        result = catalog.create_draft(catalog_name, option_index)
    except (catalog.CatalogError, store.McpStoreError) as exc:
        return f"未能写入草稿：{exc}"
    server = result["server"]
    lines = [f"已写入草稿：{server['name']}（id={server['id']}，状态={server['status']}）"]
    lines.append(f"接入方式：{server['transport']}")
    if server.get("command"):
        lines.append(f"命令：{server['command']}")
    if server.get("url"):
        lines.append(f"地址：{server['url']}")
    if server.get("missing_env"):
        lines.append("待填环境变量名：" + "、".join(server["missing_env"]))
    lines.append("草稿不会自动连接或启用；请到设置 → MCP 服务填写密钥值并确认连接。")
    return "\n".join(lines)


@tool
def add_mcp_server_draft(
    name: str,
    command: str = "",
    url: str = "",
    env_names: str = "",
    default_tier: str = "read",
) -> str:
    """按用户给出的启动命令或远程地址，写入一个自定义 MCP 服务草稿（不连接、不启用、不执行命令）。

    用于官方目录里没有的自建或私有服务。command 与 url 必须逐字来自用户消息，
    不得自行编造、补全参数或猜测路径；两者只能提供一项。
    写入后仍需用户到设置 → MCP 服务填写环境变量值并确认连接。
    name: 服务显示名
    command: stdio 启动命令（含参数的完整命令）
    url: http 远程地址
    env_names: 需要的环境变量名，逗号分隔（只记录名字，不写值）
    default_tier: 默认权限档 read / write / external，默认 read"""
    from tlb_agent.mcp import store

    cmd = (command or "").strip()
    link = (url or "").strip()
    if bool(cmd) == bool(link):
        return "需要且只能提供一项：stdio 的启动命令，或 http 的远程地址。"
    transport = "stdio" if cmd else "http"
    names = [n.strip() for n in (env_names or "").replace("，", ",").split(",") if n.strip()]
    tier = default_tier if default_tier in ("read", "write", "external") else "read"
    try:
        server = store.create_server(
            name=name,
            transport=transport,
            command=cmd,
            url=link,
            declared_env=names,
            default_tier=tier,
        )
    except store.McpStoreError as exc:
        return f"未能写入草稿：{exc}"
    lines = [f"已写入草稿：{server.name}（id={server.id}，状态={server.status}）"]
    lines.append(f"接入方式：{server.transport} · 默认权限档 {server.default_tier}")
    lines.append(f"命令：{cmd}" if cmd else f"地址：{link}")
    if names:
        lines.append("待填环境变量名：" + "、".join(names))
    lines.append("草稿不会连接或启用，也没有执行过该命令；请到设置 → MCP 服务确认后连接。")
    return "\n".join(lines)
