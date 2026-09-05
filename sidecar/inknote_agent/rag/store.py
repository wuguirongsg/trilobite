"""LanceDB 笔记语义索引（feat-023）。

只在 Python sidecar 内独占使用，落盘于当前 vault 的
`.inknote/agent-scratch/lancedb`，符合架构 2.0「单写入者 / Python 仅独占
LanceDB，不直接写笔记库」约束。

embedding 使用本地 fastembed BGE-small-zh（ONNX），模型首次使用时按需下载到
fastembed 缓存目录，符合「核心功能离线即用、AI 资源按需下载」原则。
"""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Optional

from inknote_agent.core.settings import AgentSettings

_MODEL_NAME = "BAAI/bge-small-zh-v1.5"
_VECTOR_DIM = 512
_TABLE = "note_chunks"
_CHUNK_SIZE = 500   # 每块约 500 字符（中文）
_CHUNK_OVERLAP = 80  # 超长段落定长切分时的重叠


class NoteIndex:
    """LanceDB 表 + fastembed embedder 的薄封装（sidecar 进程内单例）。

    懒加载：首次 `get()` 时才连接 LanceDB 并初始化 embedder，避免 import
    阶段触发模型下载阻塞 sidecar 启动。
    """

    _instance: Optional["NoteIndex"] = None
    _lock = threading.Lock()

    def __init__(self) -> None:
        import lancedb
        import pyarrow as pa
        from fastembed import TextEmbedding

        settings = AgentSettings()
        vault = Path(settings.inknote_vault_path or ".")
        db_dir = vault / ".inknote" / "agent-scratch" / "lancedb"
        db_dir.mkdir(parents=True, exist_ok=True)

        self._embedder = TextEmbedding(model_name=_MODEL_NAME)
        self._db = lancedb.connect(str(db_dir))

        schema = pa.schema(
            [
                pa.field("chunk_id", pa.string()),
                pa.field("note_id", pa.string()),
                pa.field("title", pa.string()),
                pa.field("text", pa.string()),
                pa.field("vector", pa.list_(pa.float32(), _VECTOR_DIM)),
            ]
        )
        if _TABLE in self._db.table_names():
            self._table = self._db.open_table(_TABLE)
        else:
            self._table = self._db.create_table(_TABLE, schema=schema)

    @classmethod
    def get(cls) -> "NoteIndex":
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = cls()
        return cls._instance

    def _embed(self, texts: list[str]) -> list[list[float]]:
        return [vec.tolist() for vec in self._embedder.embed(texts)]

    def index_note(self, note_id: str, title: str, content: str) -> int:
        """重建单篇笔记的索引：先删旧 chunk，再分块向量化写入。返回 chunk 数。"""
        self.delete_note(note_id)
        chunks = _chunk_text(content)
        if not chunks:
            return 0
        # 标题拼进每块，提升短笔记/标题命中
        vectors = self._embed([f"{title}\n{chunk}" for chunk in chunks])
        rows = [
            {
                "chunk_id": f"{note_id}::{i}",
                "note_id": note_id,
                "title": title,
                "text": chunk,
                "vector": vec,
            }
            for i, (chunk, vec) in enumerate(zip(chunks, vectors))
        ]
        self._table.add(rows)
        return len(rows)

    def delete_note(self, note_id: str) -> None:
        escaped = note_id.replace("'", "''")
        self._table.delete(f"note_id = '{escaped}'")

    def search(self, query: str, k: int = 5) -> list[dict]:
        if self._table.count_rows() == 0:
            return []
        qv = self._embed([query])[0]
        rows = self._table.search(qv).limit(k).to_list()
        return [
            {
                "note_id": r["note_id"],
                "title": r["title"],
                "text": r["text"],
                "distance": r.get("_distance"),
            }
            for r in rows
        ]


def _chunk_text(text: str) -> list[str]:
    """按段落聚合为约 _CHUNK_SIZE 字符的块；超长段落定长切分并重叠。"""
    text = (text or "").strip()
    if not text:
        return []
    paras = [p.strip() for p in text.split("\n\n") if p.strip()]
    chunks: list[str] = []
    buf = ""
    for para in paras:
        if len(buf) + len(para) + 1 <= _CHUNK_SIZE:
            buf = f"{buf}\n{para}" if buf else para
            continue
        if buf:
            chunks.append(buf)
            buf = ""
        if len(para) <= _CHUNK_SIZE:
            buf = para
        else:
            step = _CHUNK_SIZE - _CHUNK_OVERLAP
            for i in range(0, len(para), step):
                chunks.append(para[i : i + _CHUNK_SIZE])
    if buf:
        chunks.append(buf)
    return chunks
