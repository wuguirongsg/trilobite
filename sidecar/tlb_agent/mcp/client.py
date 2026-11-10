"""MCP 客户端托管：基于官方 mcp 包的 stdio / HTTP 连接，运行在独立后台事件循环线程中。

- 每个服务一个 ``_Connection``，握手后缓存 tools/list 结果与指纹；
- 单次调用带超时，超时返回明确错误而非挂起；
- 崩溃后按退避重连，超过上限标记失败；
- sidecar 退出时（atexit）关闭全部连接，回收子进程。
"""

from __future__ import annotations

import asyncio
import atexit
import shlex
import threading
import time
from contextlib import AsyncExitStack
from dataclasses import dataclass, field
from typing import Any

from tlb_agent.mcp import secrets as secret_store
from tlb_agent.mcp.fingerprint import compute_fingerprint, snapshot
from tlb_agent.mcp.store import McpServer

CALL_TIMEOUT_SECONDS = 60.0
CONNECT_TIMEOUT_SECONDS = 30.0
MAX_RESTARTS = 3
_BACKOFF_SECONDS = (0.5, 1.0, 2.0)


class McpClientError(RuntimeError):
    """连接或调用失败；消息不含密钥明文。"""


@dataclass
class _Connection:
    server_id: str
    stack: AsyncExitStack
    session: Any
    tools: list[Any]
    fingerprint: str
    snapshot: list[dict[str, Any]]
    restarts: int = 0


_loop: asyncio.AbstractEventLoop | None = None
_loop_thread: threading.Thread | None = None
_connections: dict[str, _Connection] = {}
_loop_lock = threading.Lock()


def _ensure_loop() -> asyncio.AbstractEventLoop:
    global _loop, _loop_thread
    with _loop_lock:
        if _loop is None or _loop.is_closed():
            _loop = asyncio.new_event_loop()
            _loop_thread = threading.Thread(target=_loop.run_forever, name="mcp-loop", daemon=True)
            _loop_thread.start()
        return _loop


def _run(coro: Any, timeout: float) -> Any:
    future = asyncio.run_coroutine_threadsafe(coro, _ensure_loop())
    try:
        return future.result(timeout=timeout)
    except TimeoutError as exc:
        future.cancel()
        raise McpClientError(f"操作超时（{timeout:.0f}s）") from exc


async def _open(server: McpServer) -> _Connection:
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import get_default_environment, stdio_client
    from mcp.client.streamable_http import streamablehttp_client

    stack = AsyncExitStack()
    try:
        secrets_env = secret_store.get_secrets(server.id)
        if server.transport == "stdio":
            argv = shlex.split(server.command)
            if not argv:
                raise McpClientError("启动命令为空")
            params = StdioServerParameters(
                command=argv[0],
                args=argv[1:],
                env={**get_default_environment(), **secrets_env},
            )
            read, write = await stack.enter_async_context(stdio_client(params))
        else:
            headers = {}
            read, write, _ = await stack.enter_async_context(
                streamablehttp_client(server.url, headers=headers or None)
            )
        session = await stack.enter_async_context(ClientSession(read, write))
        await asyncio.wait_for(session.initialize(), CONNECT_TIMEOUT_SECONDS)
        listed = await asyncio.wait_for(session.list_tools(), CONNECT_TIMEOUT_SECONDS)
        tools = list(listed.tools)
        return _Connection(
            server_id=server.id,
            stack=stack,
            session=session,
            tools=tools,
            fingerprint=compute_fingerprint(tools),
            snapshot=snapshot(tools),
        )
    except BaseException:
        await stack.aclose()
        raise


def connect(server: McpServer) -> _Connection:
    """建立连接并返回握手结果（工具列表与指纹）。已连接则先关闭旧连接。"""
    disconnect(server.id)
    try:
        conn = _run(_open(server), CONNECT_TIMEOUT_SECONDS + 5)
    except McpClientError:
        raise
    except Exception as exc:  # noqa: BLE001 - 启动错误统一转为可读信息
        raise McpClientError(f"连接失败：{type(exc).__name__}") from exc
    _connections[server.id] = conn
    return conn


def disconnect(server_id: str) -> None:
    conn = _connections.pop(server_id, None)
    if conn is None:
        return
    try:
        _run(conn.stack.aclose(), 10)
    except Exception:  # noqa: BLE001 - 关闭阶段的失败不影响主流程
        pass


def connection(server_id: str) -> _Connection | None:
    return _connections.get(server_id)


async def _call(conn: _Connection, tool: str, arguments: dict[str, Any]) -> Any:
    return await asyncio.wait_for(
        conn.session.call_tool(tool, arguments), CALL_TIMEOUT_SECONDS
    )


def call_tool(server: McpServer, tool: str, arguments: dict[str, Any]) -> Any:
    """调用工具；连接断开时按退避重连，超过上限抛出 McpClientError。"""
    last_error = ""
    for attempt in range(MAX_RESTARTS + 1):
        conn = _connections.get(server.id)
        try:
            if conn is None:
                conn = connect(server)
            return _run(_call(conn, tool, arguments), CALL_TIMEOUT_SECONDS + 5)
        except McpClientError as exc:
            last_error = str(exc)
            if "超时" in last_error:
                raise
        except Exception as exc:  # noqa: BLE001
            last_error = type(exc).__name__
            _connections.pop(server.id, None)
        if attempt < MAX_RESTARTS:
            time.sleep(_BACKOFF_SECONDS[min(attempt, len(_BACKOFF_SECONDS) - 1)])
    raise McpClientError(f"服务多次重启仍失败：{last_error}")


def shutdown_all() -> None:
    """回收全部连接与子进程（sidecar 退出时调用）。"""
    for sid in list(_connections):
        disconnect(sid)


atexit.register(shutdown_all)
