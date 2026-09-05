"""工具授权门控：管理需要用户实时批准的工具调用。

流程：
  1. research_agent 调用 request_auth(request_id) 并 await，阻塞当前生成器
  2. 前端收到 auth_required SSE 事件后弹出对话框
  3. 用户点击"允许/拒绝" → 前端 POST /auth/{request_id}/decision
  4. server.py 调用 resolve_auth(request_id, approved) 解除阻塞
  5. request_auth 返回 True/False，agent 决定是否执行
"""
from __future__ import annotations

import asyncio
from typing import Dict

_pending: Dict[str, asyncio.Event] = {}
_decisions: Dict[str, bool] = {}


async def request_auth(request_id: str, timeout: float = 120.0) -> bool:
    """挂起等待用户授权，返回 True=允许 / False=拒绝（或超时）。"""
    event = asyncio.Event()
    _pending[request_id] = event
    try:
        await asyncio.wait_for(event.wait(), timeout=timeout)
        return _decisions.get(request_id, False)
    except asyncio.TimeoutError:
        return False
    finally:
        _pending.pop(request_id, None)
        _decisions.pop(request_id, None)


def resolve_auth(request_id: str, approved: bool) -> bool:
    """由 HTTP 端点调用，设置授权结果并唤醒等待方。返回 False 表示 request_id 不存在。"""
    if request_id not in _pending:
        return False
    _decisions[request_id] = approved
    _pending[request_id].set()
    return True
