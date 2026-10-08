from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from typing import TYPE_CHECKING

logger = logging.getLogger(__name__)

if TYPE_CHECKING:
    from .runtime import AutonomyRuntime


class AutonomyScheduler:
    """Cheap sidecar loop: decay, due-scan, persist. Never runs the LLM."""

    def __init__(
        self,
        runtime: AutonomyRuntime,
        *,
        interval_seconds: float = 15.0,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self.runtime = runtime
        self.interval_seconds = max(0.01, float(interval_seconds))
        self._clock = clock
        self._stop = asyncio.Event()
        self._task: asyncio.Task[None] | None = None
        self.running = False

    async def start(self) -> None:
        if self._task is not None and not self._task.done():
            return
        self._stop = asyncio.Event()
        self.running = True
        self._task = asyncio.create_task(self._run())

    async def stop(self) -> None:
        self._stop.set()
        task = self._task
        self._task = None
        if task is not None:
            await task
        self.running = False

    async def _run(self) -> None:
        try:
            while not self._stop.is_set():
                now = self._clock() if self._clock is not None else None
                self.runtime.tick(now=now)
                try:
                    # 抓取是同步阻塞的（requests / Playwright Sync），必须卸载到
                    # 工作线程，否则会卡死事件循环，使 /health 在 Host 的健康
                    # 检查窗口内不可达（表现为“sidecar 启动失败”并反复重启）。
                    await asyncio.to_thread(self.runtime.poll_web_world, now)
                except Exception:  # noqa: BLE001
                    logger.exception("web world poll from scheduler failed")
                self.runtime.observe_due(now=now)
                try:
                    await asyncio.wait_for(
                        self._stop.wait(),
                        timeout=self.interval_seconds,
                    )
                except asyncio.TimeoutError:
                    continue
        finally:
            self.running = False
