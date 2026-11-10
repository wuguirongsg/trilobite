"""工具授权门控：管理需要用户实时批准的工具调用。

流程：
  1. 调用方先用 ``begin_auth(request_id)`` 占位，**必须在把 auth_required 发给前端之前**
  2. 前端收到 auth_required SSE 事件后弹出对话框
  3. 用户点击"允许/拒绝" → 前端 POST /auth/{request_id}/decision
  4. server.py 调用 ``resolve_auth(request_id, approved)`` 写入决定并唤醒等待方
  5. ``wait_auth`` 返回 True/False，agent 决定是否执行

历史缺陷（已修）：

- 旧实现「先发事件、后注册等待位」：用户响应较快时决定先到、等待位尚未建立，
  ``resolve_auth`` 找不到就静默丢弃（端点仍返回 200），Agent 等满 120 秒被判拒绝。
  现在等待位先建，决定也会先暂存、``begin_auth`` 时立即兑现。
- 等待只依赖 ``asyncio.Event`` 被唤醒这一条路：一旦这次唤醒没生效（事件循环上下文差异、
  等待位与唤醒方错位等），决定已经写进 ``_decisions`` 却没人读，仍然会等满超时并报
  「用户拒绝了执行授权」。现在 ``wait_auth`` 每 250ms 同时检查决定表，唤醒只是加速路径，
  不再是唯一路径。
"""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Dict, Tuple

logger = logging.getLogger(__name__)

_pending: Dict[str, asyncio.Event] = {}
_decisions: Dict[str, bool] = {}
_early: Dict[str, Tuple[bool, float]] = {}
_EARLY_TTL = 30.0
#: 等待期间检查决定表的间隔：唤醒失效时的兜底延迟上限。
_POLL_INTERVAL = 0.25


def _prune_early() -> None:
    if not _early:
        return
    now = time.monotonic()
    for key in [k for k, (_, ts) in _early.items() if now - ts > _EARLY_TTL]:
        _early.pop(key, None)


def begin_auth(request_id: str) -> asyncio.Event:
    """建立等待位。必须在把 auth_required 发给前端之前调用。"""
    event = asyncio.Event()
    _pending[request_id] = event
    early = _early.pop(request_id, None)
    if early is not None:
        # 前端比等待方先到：立即兑现暂存的决定，避免丢失。
        _decisions[request_id] = early[0]
        event.set()
    logger.info(
        "auth.begin id=%s early=%s pending=%d",
        request_id,
        early[0] if early is not None else None,
        len(_pending),
    )
    return event


async def wait_auth(event: asyncio.Event, request_id: str, timeout: float = 120.0) -> bool:
    """等待用户授权，返回 True=允许 / False=拒绝（或超时）。

    决定表是权威来源，``event`` 只是加速唤醒：唤醒丢失时最多多等一个轮询间隔。
    """
    deadline = time.monotonic() + timeout
    try:
        while True:
            if request_id in _decisions:
                result = _decisions[request_id]
                logger.info("auth.wait id=%s result=%s source=decisions", request_id, result)
                return result
            early = _early.pop(request_id, None)
            if early is not None:
                logger.info("auth.wait id=%s result=%s source=early", request_id, early[0])
                return early[0]
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                logger.warning(
                    "auth.timeout id=%s pending=%s", request_id, list(_pending)[:5]
                )
                return False
            try:
                await asyncio.wait_for(event.wait(), timeout=min(remaining, _POLL_INTERVAL))
            except asyncio.TimeoutError:
                continue
    finally:
        _pending.pop(request_id, None)
        _decisions.pop(request_id, None)


async def request_auth(request_id: str, timeout: float = 120.0) -> bool:
    """注册并等待。兼容旧调用；新代码应 begin_auth → 发事件 → wait_auth。"""
    return await wait_auth(begin_auth(request_id), request_id, timeout=timeout)


def resolve_auth(request_id: str, approved: bool) -> bool:
    """由 HTTP 端点调用，设置授权结果并唤醒等待方。

    返回 False 表示等待位尚未建立；此时决定会被暂存，等 ``begin_auth``/``wait_auth``
    兑现，因此端点不应把 False 当作失败。
    """
    event = _pending.get(request_id)
    if event is None:
        _early[request_id] = (approved, time.monotonic())
        _prune_early()
        logger.warning(
            "auth.resolve_without_waiter id=%s approved=%s pending=%s",
            request_id,
            approved,
            list(_pending)[:5],
        )
        return False
    _decisions[request_id] = approved
    event.set()
    logger.info("auth.resolve id=%s approved=%s", request_id, approved)
    return True
