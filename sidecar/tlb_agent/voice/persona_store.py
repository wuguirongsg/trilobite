"""偏好记忆的落盘（REQ-EMO-3）。

**为什么不分会话。** 偏好是伙伴级的东西：换个对话窗口、隔一周再来，它的好恶不该
重置。所以只有一个 ``voice/persona.json``，不像情绪那样按 thread 分开存——情绪是
这一段聊天的状态，偏好是这个伙伴的性格。

**为什么不在这里衰减。** 条目保留原始的 at，权重在每次 render/note 时按「现在」
现算。好处是「一个月没用过」也能自然生效，不需要定时任务去跑衰减，也不会因为
进程没启动而少衰减几天。
"""

from __future__ import annotations

import json
import threading
from pathlib import Path

from . import persona

_PARTS = ("voice", "persona.json")


class PersonaStore:
    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)
        self._lock = threading.Lock()

    @property
    def path(self) -> Path:
        return self.root.joinpath(*_PARTS)

    def _read(self) -> tuple[persona.Preference, ...]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            # 读不到或者读坏了都当「还没形成偏好」处理：偏好缺一天不影响对话，
            # 为了它中断一轮语音才是真事故。
            return ()
        return persona.from_snapshot(data)

    def load(self) -> tuple[persona.Preference, ...]:
        return self._read()

    def save(self, items: tuple[persona.Preference, ...] | list[persona.Preference]) -> None:
        payload = persona.snapshot(tuple(items))
        with self._lock:
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                tmp = self.path.with_suffix(".json.tmp")
                tmp.write_text(
                    json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
                )
                tmp.replace(self.path)
            except OSError:
                # 写失败就只影响「下次还记不记得」，不该让这轮对话失败。
                return



def persona_store_for(service) -> PersonaStore:
    """按服务数据根取（并缓存）一个 store。

    与 affect_store_for 同构，但**不带 thread_id**：偏好是伙伴级的，换会话不重置。
    """
    cached = getattr(service, "_persona_store", None)
    if isinstance(cached, PersonaStore):
        return cached
    from tlb_agent.core.paths import data_root

    base = (
        Path(service.settings.tlb_app_data_dir).expanduser()
        if service.settings.tlb_app_data_dir
        else data_root()
    )
    store = PersonaStore(base)
    service._persona_store = store
    return store
