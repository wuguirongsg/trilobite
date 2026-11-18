"""MCP 客户端托管：基于官方 mcp 包的 stdio / HTTP 连接，运行在独立后台事件循环线程中。

- 每个服务一个 ``_Connection``，握手后缓存 tools/list 结果与指纹；
- 单次调用带超时，超时返回明确错误而非挂起；
- 断线后重新验证服务；已发送调用结果未知时不自动重放；
- sidecar 退出时（atexit）关闭全部连接，回收子进程。
"""

from __future__ import annotations

import asyncio
import atexit
import shlex
import threading
import time
from collections.abc import Callable
from contextlib import AsyncExitStack
from dataclasses import dataclass, field
from typing import Any

from tlb_agent.mcp import secrets as secret_store
from tlb_agent.mcp.fingerprint import compute_fingerprint, snapshot
from tlb_agent.mcp.store import McpServer

CALL_TIMEOUT_SECONDS = 60.0
CONNECT_TIMEOUT_SECONDS = 30.0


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
    instructions: str = ""
    restarts: int = 0
    endpoint: tuple = ()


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


def endpoint(server: McpServer) -> tuple:
    return server.transport, server.command, server.url, tuple(server.env_names)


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
        initialized = await asyncio.wait_for(session.initialize(), CONNECT_TIMEOUT_SECONDS)
        listed = await asyncio.wait_for(session.list_tools(), CONNECT_TIMEOUT_SECONDS)
        tools = list(listed.tools)
        return _Connection(
            server_id=server.id,
            stack=stack,
            session=session,
            tools=tools,
            fingerprint=compute_fingerprint(tools),
            snapshot=snapshot(tools),
            instructions=getattr(initialized, "instructions", None) or "",
            endpoint=endpoint(server),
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


def call_tool(server: McpServer, tool: str, arguments: dict[str, Any], *,
              before_send: Callable[[_Connection], None] | None = None) -> Any:
    """默认调用一次；仅用户明确配置的只读工具可在总预算内重试一次。"""
    from tlb_agent.mcp import policy, store

    deadline = time.monotonic() + CALL_TIMEOUT_SECONDS + 5
    conn = _connections.get(server.id)
    if conn is None:
        # 重连必须经过与首次连接相同的元数据确认闸门。
        from tlb_agent.mcp import adapter

        verified = adapter.connect_verified(server.id)
        if verified.status != "connected":
            raise McpClientError(f"服务重新连接未通过确认（状态：{verified.status}），未发送调用")
        conn = _connections.get(server.id)
        if conn is None:
            raise McpClientError("服务连接不可用，未发送调用")
    remaining = max(0.0, deadline - time.monotonic())
    if not remaining:
        raise McpClientError("调用未发送：连接耗尽时间预算")
    if before_send is not None:
        before_send(conn)
    try:
        return _run(_call(conn, tool, arguments), remaining)
    except Exception as exc:
        disconnect(server.id)
        try:
            current = store.get_server(server.id)
        except store.McpStoreError:
            raise McpClientError("调用结果未知；服务配置已不可用，未自动重试") from exc
        may_retry = (current.status == "connected" and current.policy_version == server.policy_version
                     and (current.transport, current.command, current.url, current.scope, current.project_id)
                     == (server.transport, server.command, server.url, server.scope, server.project_id)
                     and policy.effective_tier(current, tool) == "read" and tool in server.retry_safe_tools
                     and tool in current.retry_safe_tools
                     and deadline - time.monotonic() > CONNECT_TIMEOUT_SECONDS + 5)
        if may_retry:
            from tlb_agent.mcp import adapter

            try:
                verified = adapter.connect_verified(server.id)
            except Exception as reconnect_exc:
                raise McpClientError(
                    f"原调用结果未知；重新连接失败（{type(reconnect_exc).__name__}），未重试"
                ) from reconnect_exc
            conn = _connections.get(server.id)
            remaining = deadline - time.monotonic()
            if (verified.status == "connected" and verified.policy_version == server.policy_version
                    and tool in verified.retry_safe_tools and policy.effective_tier(verified, tool) == "read"
                    and conn is not None and remaining > 0):
                if before_send is not None:
                    before_send(conn)
                try:
                    return _run(_call(conn, tool, arguments), remaining)
                except Exception as retry_exc:
                    disconnect(server.id)
                    raise McpClientError(f"查询重试失败（{type(retry_exc).__name__}），未继续重试") from retry_exc
        raise McpClientError(
            f"调用结果未知（{type(exc).__name__}）；可能已经执行，请先核对状态，未自动重试"
        ) from exc


def shutdown_all() -> None:
    """回收全部连接与子进程（sidecar 退出时调用）。"""
    for sid in list(_connections):
        disconnect(sid)


atexit.register(shutdown_all)
