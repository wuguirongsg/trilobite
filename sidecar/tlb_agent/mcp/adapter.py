"""把已连接 MCP 服务的工具适配为 LangChain 工具，并注册为动态工具包 ``mcp:<server_id>``。

- 工具名统一为 ``mcp_<server>__<tool>``，避免与内置工具重名；
- 每次调用先过授权（policy.decide），再调用，再写审计；
- 输出超过阈值时截断，完整内容落盘到项目 scratch 目录并返回路径。
"""

from __future__ import annotations

import hashlib
import re
from typing import Any

from langchain_core.tools import BaseTool, StructuredTool

from tlb_agent.core.paths import scratch_dir
from tlb_agent.mcp import client, policy, store
from tlb_agent.mcp.fingerprint import diff_tools
from tlb_agent.mcp.store import McpServer
from tlb_agent.tools.tool_packs import PACK_CATALOG, ToolPack

MAX_OUTPUT_CHARS = 6000
PACK_PREFIX = "mcp:"
_SAFE = re.compile(r"[^a-zA-Z0-9_]+")


def session_id() -> str:
    """当前对话的授权作用域：绑定到 run 的会话 id（REQ-MCP-05）。未绑定时回落 default。"""
    from tlb_agent.core.llm import current_llm_session_id

    return current_llm_session_id() or "default"


def _safe(part: str) -> str:
    return _SAFE.sub("_", part).strip("_")


def _tool_name(server: McpServer, tool: str) -> str:
    return f"mcp_{_safe(server.id)}__{_safe(tool)}"


def _extract_text(result: Any) -> str:
    parts: list[str] = []
    for item in getattr(result, "content", []) or []:
        text = getattr(item, "text", None)
        parts.append(text if text is not None else f"[非文本内容：{type(item).__name__}]")
    return "\n".join(parts)


def _spill_full_output(server_id: str, text: str) -> str:
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]
    path = scratch_dir() / "mcp-output" / f"{_safe(server_id)}-{digest}.txt"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return str(path)


def _truncate(server_id: str, text: str) -> str:
    if len(text) <= MAX_OUTPUT_CHARS:
        return text
    full = _spill_full_output(server_id, text)
    return (
        text[:MAX_OUTPUT_CHARS]
        + f"\n\n…[输出已截断，共 {len(text)} 字符；完整输出见 {full}]"
    )


_TOOL_INDEX: dict[str, tuple[str, str]] = {}  # 适配后工具名 → (server_id, 原始工具名)


def lookup_tool(tool_name: str) -> tuple[str, str] | None:
    """由适配后的 LangChain 工具名反查 (server_id, 原始工具名)。"""
    return _TOOL_INDEX.get(tool_name)


def _make_tool(server: McpServer, mcp_tool: Any) -> StructuredTool:
    tool_name = mcp_tool.name
    original_name = mcp_tool.name
    _TOOL_INDEX[_tool_name(server, original_name)] = (server.id, original_name)
    schema = getattr(mcp_tool, "inputSchema", None) or {"type": "object", "properties": {}}

    def _invoke(**kwargs: Any) -> str:
        sid = session_id()
        # 每次调用都以最新配置判定，避免服务被停用/进入待确认后仍被旧闭包调用。
        current = store.get_server(server.id)
        decision, tier = policy.decide(current, tool_name, sid)
        arg_names = list(kwargs.keys())
        if decision == "deny":
            policy.audit(server.id, tool_name, tier, "deny", "blocked", arg_names)
            return f"服务「{current.name}」当前不可用（状态：{current.status}），未执行。"
        if decision == "need_approval":
            approval_id = policy.request_approval(current, tool_name, tier, sid)
            policy.audit(server.id, tool_name, tier, "need_approval", "pending", arg_names)
            return (
                f"需要用户授权：服务「{current.name}」的工具「{tool_name}」（{tier} 档）。"
                f"审批编号 {approval_id}。请等待用户在审批卡片中确认后再继续，不要重复调用。"
            )
        try:
            result = client.call_tool(current, original_name, kwargs)
        except client.McpClientError as exc:
            policy.audit(server.id, tool_name, tier, "allow", "error", arg_names, str(exc))
            return f"调用失败：{exc}"
        text = _extract_text(result)
        is_error = bool(getattr(result, "isError", False))
        policy.audit(server.id, tool_name, tier, "allow", "error" if is_error else "ok", arg_names)
        return _truncate(server.id, text)

    return StructuredTool(
        name=_tool_name(server, tool_name),
        description=(mcp_tool.description or f"MCP 工具 {tool_name}")
        + f"\n[来源 MCP 服务：{server.name}]",
        args_schema=schema,
        func=_invoke,
    )


def build_pack(server: McpServer) -> ToolPack | None:
    conn = client.connection(server.id)
    if conn is None or server.status != "connected":
        return None
    tools: list[BaseTool] = [_make_tool(server, t) for t in conn.tools]
    return ToolPack(
        id=f"{PACK_PREFIX}{server.id}",
        name=f"MCP · {server.name}",
        description=f"第三方 MCP 服务「{server.name}」提供的 {len(tools)} 个工具（外部服务，调用需授权）",
        tools=tuple(tools),
        keywords=(server.name.casefold(), server.id.casefold(), "mcp"),
        prompt=(
            f"## MCP 服务「{server.name}」（本对话已加载）\n"
            "这些工具来自第三方外部服务。调用前系统会按权限档请求用户授权；"
            "若返回「需要用户授权」，请停止重复调用并等待用户确认。"
        ),
    )


def connect_verified(server_id: str) -> McpServer:
    """连接并做指纹闸门（REQ-MCP-04）。

    - 首次连接（无已确认指纹）：记为待确认，状态 needs_reconfirm，由用户确认后才 connected；
    - 指纹与已确认值一致：直接 connected；
    - 指纹变化：状态 needs_reconfirm，记录新快照与差异（UC4：新增 / 删除 / 修改的工具），工具包不注册。
    """
    server = store.get_server(server_id)
    try:
        conn = client.connect(server)
    except client.McpClientError as exc:
        return store.set_status(server_id, "failed", str(exc))
    if not server.fingerprint:
        return store.update_server(
            server_id,
            status="needs_reconfirm",
            pending_fingerprint=conn.fingerprint,
            pending_snapshot=conn.snapshot,
            pending_diff=diff_tools([], conn.tools),
            last_error="",
        )
    if conn.fingerprint != server.fingerprint:
        return store.update_server(
            server_id,
            status="needs_reconfirm",
            pending_fingerprint=conn.fingerprint,
            pending_snapshot=conn.snapshot,
            pending_diff=diff_tools(server.tool_snapshot, conn.tools),
            last_error="工具指纹与已确认版本不一致，已暂停使用",
        )
    return store.update_server(
        server_id,
        status="connected",
        last_error="",
        pending_fingerprint="",
        pending_snapshot=[],
        pending_diff={},
    )


def confirm_fingerprint(server_id: str) -> McpServer:
    """用户确认当前工具列表后，把待确认版本记为已确认并恢复为 connected。

    若进程重启后连接已不存在，先重新握手；工具列表若在确认前又变化，则拒绝放行并刷新差异。
    """
    server = store.get_server(server_id)
    if server.status != "needs_reconfirm" or not server.pending_fingerprint:
        raise ValueError("当前没有待确认的工具指纹")
    if client.connection(server_id) is None:
        try:
            conn = client.connect(server)
        except client.McpClientError as exc:
            raise ValueError(f"重新连接失败：{exc}") from exc
        if conn.fingerprint != server.pending_fingerprint:
            store.update_server(
                server_id,
                pending_fingerprint=conn.fingerprint,
                pending_snapshot=conn.snapshot,
                pending_diff=diff_tools(server.pending_snapshot, conn.tools),
            )
            raise ValueError("工具列表在确认前又发生变化，请重新查看差异后确认")
    return store.update_server(
        server_id,
        status="connected",
        fingerprint=server.pending_fingerprint,
        tool_snapshot=server.pending_snapshot,
        pending_fingerprint="",
        pending_snapshot=[],
        pending_diff={},
        last_error="",
    )


def sync_mcp_packs(project_id: str | None = None) -> list[str]:
    """把当前已连接服务的工具包同步进 PACK_CATALOG，返回注册的包 id 列表。"""
    for pack_id in [pid for pid in PACK_CATALOG if pid.startswith(PACK_PREFIX)]:
        del PACK_CATALOG[pack_id]
    registered: list[str] = []
    for server in store.list_servers(project_id):
        pack = build_pack(server)
        if pack is not None:
            PACK_CATALOG[pack.id] = pack
            registered.append(pack.id)
    return registered
