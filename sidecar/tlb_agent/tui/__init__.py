"""Trilobite TUI：主智能体的终端执行界面。

TUI 是 sidecar 协议客户端——不重建 agent，只把「GUI 的对话流」搬到终端：
HTTP 建 run、SSE 按 seq 渲染、工具审批复用 `/auth/{request_id}/decision`。

入口：`python -m tlb_agent.tui`（见 ``__main__.py``）。
设计依据：``docs/design/2026-10-24-tui-terminal-interface.md``
"""

from __future__ import annotations

__all__ = ["__version__"]

__version__ = "0.1.0"
