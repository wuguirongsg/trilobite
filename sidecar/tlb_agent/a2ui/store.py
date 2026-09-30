"""会话级 A2UI surface 状态：组件树 + 数据模型 + revision。

与 `analysis.outline.AnalysisOutlineStore` 同构（进程内单例 + reset() 供测试）。
surface 归属会话，不跨会话/项目共享；revision 单调递增，供 L2 的 action 门控使用。
"""

from __future__ import annotations

from typing import Any


class SurfaceStore:
    _instance: "SurfaceStore | None" = None

    def __init__(self) -> None:
        self._by_conversation: dict[str, dict[str, dict[str, Any]]] = {}

    @classmethod
    def get(cls) -> "SurfaceStore":
        if cls._instance is None:
            cls._instance = SurfaceStore()
        return cls._instance

    @classmethod
    def reset(cls) -> None:
        cls._instance = None

    def bucket(self, conversation_id: str) -> dict[str, dict[str, Any]]:
        return self._by_conversation.setdefault(str(conversation_id), {})

    def get_record(self, conversation_id: str, surface_id: str) -> dict[str, Any] | None:
        return self._by_conversation.get(str(conversation_id), {}).get(str(surface_id))

    def put(self, conversation_id: str, record: dict[str, Any]) -> dict[str, Any]:
        self.bucket(conversation_id)[str(record["surface_id"])] = record
        return record

    def delete(self, conversation_id: str, surface_id: str) -> bool:
        return self._by_conversation.get(str(conversation_id), {}).pop(str(surface_id), None) is not None

    def list_records(self, conversation_id: str) -> list[dict[str, Any]]:
        return list(self._by_conversation.get(str(conversation_id), {}).values())

    def count(self, conversation_id: str) -> int:
        return len(self._by_conversation.get(str(conversation_id), {}))
