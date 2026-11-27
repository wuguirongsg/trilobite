"""按语音会话段持久化情绪状态（REQ-EMO-2）。

## 为什么落盘

情绪要跨轮，而一轮语音对话完全可能跨进程：用户骂完关掉应用，明天再打开。
不落盘的结果是每次启动都从基线开始——刚被骂过的一秒后又在笑，那不是情绪，
是失忆。反过来，落盘但按墙上时间衰减，又让「隔了一天」自然回到基线，不需要
额外写「该不该记仇」的规则：时间自己会处理。

## 时间用 epoch 秒

快照里的 `at` 是 epoch 秒，`load()` 直接按「现在 − at」做一次衰减。
这样「关掉两小时」和「聊了两小时」走同一条代码路径，也顺带挡住了时钟回拨
（`affect.decay` 对负 dt 只更新时间戳）。

## 失败一律降级

读坏、写不进去都只是「这次没有情绪」，绝不能因为情绪存储出问题而中断一轮
对话。这和 `VoiceThreadStore` 的取舍一致：宁可丢边界，不要让语音起不来。
"""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path

from . import affect

_PARTS = ("voice", "affect.json")
# 只保留最近活跃的这些会话段。语音线程本身会累积（每段一次新记录），
# 不设上限的话这个小文件会一直长下去，而旧段的情绪早就衰减到基线了。
MAX_THREADS = 64


class AffectStore:
    """一个 ``voice/affect.json`` 的小索引，原子替换写入。"""

    def __init__(self, root: Path | str):
        self.root = Path(root)
        self._lock = threading.Lock()

    @property
    def path(self) -> Path:
        return self.root.joinpath(*_PARTS)

    def _read(self) -> dict:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {"threads": {}}
        if not isinstance(data, dict):
            return {"threads": {}}
        threads = data.get("threads")
        if not isinstance(threads, dict):
            return {"threads": {}}
        return {
            "threads": {
                key: value
                for key, value in threads.items()
                if isinstance(key, str) and isinstance(value, dict)
            }
        }

    def _write(self, data: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.path)

    def load(self, thread_id: str | None, *, now: float | None = None) -> affect.AffectState:
        """读取并衰减到当下。没有记录就是基线，不是错误。"""
        moment = time.time() if now is None else now
        if not thread_id:
            return affect.neutral(moment)
        entry = self._read()["threads"].get(thread_id)
        if not entry:
            return affect.neutral(moment)
        return affect.decay(affect.from_snapshot(entry), moment)

    def save(self, thread_id: str | None, state: affect.AffectState) -> None:
        if not thread_id:
            return
        with self._lock:
            data = self._read()
            data["threads"][thread_id] = affect.snapshot(state)
            if len(data["threads"]) > MAX_THREADS:
                ordered = sorted(
                    data["threads"].items(),
                    key=lambda item: float(item[1].get("at") or 0) if isinstance(item[1], dict) else 0.0,
                    reverse=True,
                )
                data["threads"] = dict(ordered[:MAX_THREADS])
            try:
                self._write(data)
            except OSError:
                return

    def forget(self, thread_id: str) -> None:
        """删除一段的情绪（会话段被删/被合并时用）。"""
        if not thread_id:
            return
        with self._lock:
            data = self._read()
            if thread_id in data["threads"]:
                data["threads"].pop(thread_id, None)
                try:
                    self._write(data)
                except OSError:
                    return


def affect_store_for(service) -> AffectStore:
    """按服务数据根取（并缓存）一个 store。"""
    cached = getattr(service, "_affect_store", None)
    if isinstance(cached, AffectStore):
        return cached
    from tlb_agent.core.paths import data_root

    base = Path(service.settings.tlb_app_data_dir).expanduser() if service.settings.tlb_app_data_dir else data_root()
    store = AffectStore(base)
    service._affect_store = store
    return store
