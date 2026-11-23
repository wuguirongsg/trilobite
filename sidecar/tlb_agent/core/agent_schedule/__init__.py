"""Agent 日程（定时任务）旁路模块。

只负责「时间 + 持久化 + 投递」，执行复用既有 Agent 通道。
设计见 docs/design/2026-11-23-agent-schedule.md。
"""

from __future__ import annotations

__all__ = ["store", "recurrence"]
