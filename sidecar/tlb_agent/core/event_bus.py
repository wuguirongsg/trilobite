"""事件总线（REQ-EVENT-1 的订阅侧）。

Host 是权威日志（append-only + 自增 ``seq``），这里只做分发：

    EventPuller  按 afterSeq 增量拉取 Host 日志（pull，而不是 Host 反向 push）
        ↓
    EventBus     进程内按 type 前缀 / project / actor 匹配后分发给订阅者

三条硬约束：

1. **位点持久化**：拉取位点写在 ``<data_root>/events/cursor.json``，重启续传，
   不重复拉、不跳事件；投递语义是 at-least-once，订阅者按 ``eventId`` 幂等。
2. **不相互阻塞**：某个订阅者抛异常只记它自己的 failed 计数，不影响其它订阅者，
   也不影响拉取——发布端写入绝不因为消费端慢而失败。
3. **现在只接自检订阅者**：本阶段的目的是把「发布」验证通，不接任何会自主行动的
   智能体。将来神经中枢订阅后若产生写操作，仍须走既有 AutoLoop/AutoReview 授权链，
   事件总线不是授权旁路。
"""

from __future__ import annotations

import asyncio
import inspect
import json
import logging
import queue
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable

from tlb_agent.core import host_client

logger = logging.getLogger(__name__)

Handler = Callable[[dict[str, Any]], Awaitable[None] | None]

PAGE_SIZE = 200
POLL_INTERVAL = 0.5
IDLE_MAX_INTERVAL = 5.0
RECENT_KEEP = 200


def _data_root() -> Path:
    from tlb_agent.core.paths import data_root

    return data_root()


@dataclass
class Subscription:
    """一个订阅者。``from_seq`` 只影响它自己关心的起点（历史回放）。"""

    subscriber_id: str
    handler: Handler
    type_prefixes: tuple[str, ...] = ()
    project_id: str = ""
    actor: str = ""
    from_seq: int = 0
    delivered: int = 0
    failed: int = 0

    def matches(self, event: dict[str, Any]) -> bool:
        kind = str(event.get("type") or "")
        if self.type_prefixes and not any(kind.startswith(p) for p in self.type_prefixes):
            return False
        if self.project_id and (event.get("projectId") or "") != self.project_id:
            return False
        if self.actor and (event.get("actor") or "") != self.actor:
            return False
        try:
            return int(event.get("seq") or 0) > int(self.from_seq or 0)
        except (TypeError, ValueError):
            return True


class EventBus:
    """进程内分发器。只负责把拉到的批次分发给匹配的订阅者。"""

    def __init__(self) -> None:
        self._subs: dict[str, Subscription] = {}
        self.published = 0
        self.recent: list[dict[str, Any]] = []
        self.started_at = time.time()

    def subscribe(
        self,
        subscriber_id: str,
        handler: Handler,
        *,
        type_prefixes: tuple[str, ...] = (),
        project_id: str = "",
        actor: str = "",
        from_seq: int = 0,
    ) -> Subscription:
        sub = Subscription(
            subscriber_id=subscriber_id,
            handler=handler,
            type_prefixes=tuple(type_prefixes),
            project_id=project_id,
            actor=actor,
            from_seq=from_seq,
        )
        self._subs[subscriber_id] = sub
        return sub

    def unsubscribe(self, subscriber_id: str) -> None:
        self._subs.pop(subscriber_id, None)

    async def publish(self, event: dict[str, Any]) -> int:
        """把一条事件投给所有匹配的订阅者，返回成功投递数。"""
        self.published += 1
        self.recent.append(event)
        if len(self.recent) > RECENT_KEEP:
            del self.recent[: len(self.recent) - RECENT_KEEP]
        delivered = 0
        for sub in list(self._subs.values()):
            if not sub.matches(event):
                continue
            try:
                result = sub.handler(event)
                if inspect.isawaitable(result):
                    await result
                sub.delivered += 1
                delivered += 1
            except Exception:
                sub.failed += 1
                logger.warning(
                    "事件订阅者 %s 处理失败: %s",
                    sub.subscriber_id,
                    event.get("type"),
                    exc_info=True,
                )
        return delivered

    def stats(self) -> dict[str, Any]:
        last_seq = 0
        if self.recent:
            try:
                last_seq = int(self.recent[-1].get("seq") or 0)
            except (TypeError, ValueError):
                last_seq = 0
        return {
            "published": self.published,
            "lastSeq": last_seq,
            "uptimeSeconds": int(time.time() - self.started_at),
            "subscribers": [
                {
                    "subscriberId": s.subscriber_id,
                    "delivered": s.delivered,
                    "failed": s.failed,
                    "typePrefixes": list(s.type_prefixes),
                }
                for s in self._subs.values()
            ],
        }


class SelfCheckSubscriber:
    """内置自检订阅者：证明发布真的在通，且不产生任何副作用。

    没有它，「发布成功」只能靠看一张正在写入的表，无法区分布线正确与拉取断了。
    """

    def __init__(self) -> None:
        self.count = 0
        self.by_type: dict[str, int] = {}
        self.last_seq = 0

    async def __call__(self, event: dict[str, Any]) -> None:
        self.count += 1
        kind = str(event.get("type") or "")
        self.by_type[kind] = self.by_type.get(kind, 0) + 1
        try:
            self.last_seq = int(event.get("seq") or self.last_seq)
        except (TypeError, ValueError):
            pass


class EventPuller:
    """按 afterSeq 从 Host 增量拉事件，投给 EventBus。

    选 pull 而不是 Host 反向 push：现有方向本就是 sidecar 拉 Host，pull 自带断点续传
    与离线补偿，Host 侧不必为投递失败准备缓冲队列。
    """

    def __init__(self, bus: EventBus, *, cursor_path: Path | None = None) -> None:
        self._bus = bus
        self._cursor_path = cursor_path or (_data_root() / "events" / "cursor.json")
        self._task: asyncio.Task[None] | None = None
        self._stop = asyncio.Event()
        self.pulled = 0
        self.last_error = ""

    @property
    def cursor(self) -> int:
        try:
            data = json.loads(self._cursor_path.read_text(encoding="utf-8"))
            return int(data.get("seq") or 0)
        except (OSError, ValueError, TypeError):
            return 0

    def _save_cursor(self, seq: int) -> None:
        try:
            self._cursor_path.parent.mkdir(parents=True, exist_ok=True)
            self._cursor_path.write_text(
                json.dumps({"seq": int(seq), "updatedAt": int(time.time())}),
                encoding="utf-8",
            )
        except OSError:
            logger.debug("事件位点写入失败", exc_info=True)

    async def start(self) -> None:
        if self._task is not None:
            return
        self._stop.clear()
        self._task = asyncio.create_task(self._run(), name="event-puller")

    async def stop(self) -> None:
        self._stop.set()
        task, self._task = self._task, None
        if task is not None:
            task.cancel()
            try:
                await task
            except (asyncio.CancelledError, Exception):
                pass

    async def pull_once(self) -> int:
        """拉一轮，返回本次拉到的事件数。供测试与手动触发。"""
        seq = self.cursor
        data = await asyncio.to_thread(
            host_client.list_app_events, after_seq=seq, limit=PAGE_SIZE
        )
        events = data.get("events") or []
        if not isinstance(events, list):
            return 0
        last = seq
        for event in events:
            if not isinstance(event, dict):
                continue
            await self._bus.publish(event)
            try:
                last = int(event.get("seq") or last)
            except (TypeError, ValueError):
                continue
        if last > seq:
            self._save_cursor(last)
            self.pulled += len(events)
        self.last_error = ""
        return len(events)

    async def _run(self) -> None:
        delay = POLL_INTERVAL
        while not self._stop.is_set():
            try:
                count = await self.pull_once()
                delay = POLL_INTERVAL if count else min(delay * 2, IDLE_MAX_INTERVAL)
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # Host 未就绪 / 重启中：退避重试，不刷屏
                self.last_error = str(exc)[:200]
                delay = IDLE_MAX_INTERVAL
                logger.debug("事件拉取失败，稍后重试", exc_info=True)
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=delay)
            except asyncio.TimeoutError:
                continue


class EventReporter:
    """同步调用点的非阻塞上报器。

    ``ChatRunStore`` / 日程 ``store`` 都是同步代码，在这些地方直接发 HTTP 会阻塞
    事件循环。这里只入队，由单线程后台消费；队列满就丢弃——事件是 best-effort，
    绝不能因为上报把真实动作拖慢或拖失败。
    """

    def __init__(self, maxsize: int = 1000) -> None:
        self._queue: queue.Queue[dict[str, Any]] = queue.Queue(maxsize=maxsize)
        self._thread: threading.Thread | None = None
        self.sent = 0
        self.dropped = 0

    def submit(self, **kwargs: Any) -> None:
        self._ensure_thread()
        try:
            self._queue.put_nowait(kwargs)
        except queue.Full:
            self.dropped += 1

    def _ensure_thread(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._thread = threading.Thread(
            target=self._loop, name="event-reporter", daemon=True
        )
        self._thread.start()

    def _loop(self) -> None:
        while True:
            item = self._queue.get()
            try:
                host_client.record_app_event(**item)
                self.sent += 1
            except Exception:
                logger.debug("事件上报失败: %s", item.get("kind"), exc_info=True)


_reporter: EventReporter | None = None


def get_event_reporter() -> EventReporter:
    global _reporter
    if _reporter is None:
        _reporter = EventReporter()
    return _reporter


_bus: EventBus | None = None
_puller: EventPuller | None = None
_self_check: SelfCheckSubscriber | None = None


def get_event_bus() -> EventBus:
    global _bus
    if _bus is None:
        _bus = EventBus()
    return _bus


def get_event_puller() -> EventPuller:
    global _puller
    if _puller is None:
        _puller = EventPuller(get_event_bus())
    return _puller


def get_self_check_subscriber() -> SelfCheckSubscriber:
    global _self_check
    if _self_check is None:
        _self_check = SelfCheckSubscriber()
    return _self_check


async def start_event_bus() -> None:
    """启动总线：挂上内置自检订阅者，再开拉取循环。"""
    bus = get_event_bus()
    if "self-check" not in bus._subs:  # noqa: SLF001 - 同一模块内的注册防重
        bus.subscribe("self-check", get_self_check_subscriber())
    await get_event_puller().start()


async def stop_event_bus() -> None:
    await get_event_puller().stop()


def event_bus_stats() -> dict[str, Any]:
    bus = get_event_bus()
    puller = get_event_puller()
    self_check = get_self_check_subscriber()
    return {
        "bus": bus.stats(),
        "puller": {
            "cursor": puller.cursor,
            "pulled": puller.pulled,
            "lastError": puller.last_error,
            "running": puller._task is not None and not puller._task.done(),  # noqa: SLF001
        },
        "selfCheck": {
            "count": self_check.count,
            "lastSeq": self_check.last_seq,
            "byType": dict(self_check.by_type),
        },
    }
