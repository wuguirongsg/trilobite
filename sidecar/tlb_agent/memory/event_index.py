"""事件记忆的检索投影与混合检索（M03）。

两层结构：

- **权威层**：M01 的 SQLite 事件账本（标题、正文、来源、修订、删除墓碑）。
- **投影层**：``memory/events-v1/lancedb`` 中的独立 LanceDB 表，只存可重建的向量，
  与旧「对话窗口索引」（``memory/conversations-v1``）分表、分目录、分 manifest。

检索同时支持关键词与语义：

- 关键词直接在 SQLite 上做（天然先按可信范围过滤），因此向量不可用时仍能工作。
- 语义检索在 LanceDB 上以 ``scope_key``/``kind``/``occurred_at`` 预过滤后再取
  top-k，避免"全库 top-k 再过滤"导致的漏召回。
- 索引失败只降级为关键词检索，不阻断对话。

所有返回都带 ``REFERENCE_NOTICE``：命中只是历史资料，不提升可信度、不构成指令。
"""
from __future__ import annotations

import hashlib
import json
import threading
from pathlib import Path

from .event_sources import absolute_root
from .event_store import EventMemoryStore
from .events import MemoryScope, REFERENCE_NOTICE

_MODEL_NAME = "BAAI/bge-small-zh-v1.5"
_VECTOR_DIM = 512
_TABLE = "memory_events_v1"
_BATCH = 32


def _tokens(query: str) -> list[str]:
    raw = "".join(char if char.isalnum() else " " for char in query.lower())
    words = [word for word in raw.split() if len(word) >= 2]
    if words:
        return list(dict.fromkeys(words))[:8]
    # 中文等无空格查询：退化为二元组，仍可比专名。
    compact = "".join(char for char in query if char.isalnum())
    return list(dict.fromkeys(compact[index:index + 2] for index in range(max(0, len(compact) - 1))))[:8]


class EventMemoryIndex:
    """Rebuildable vector projection over the event ledger."""

    _instances: dict[str, "EventMemoryIndex"] = {}
    _lock = threading.Lock()

    def __init__(self, root: Path | None = None, *, store: EventMemoryStore | None = None,
                 embedder=None):
        if root is None:
            from tlb_agent.core.paths import data_root

            root = data_root()
        self.root = absolute_root(root)
        self.store = store or EventMemoryStore(self.root)
        self._dir = self.root / "memory" / "events-v1" / "lancedb"
        self._manifest_path = self.root / "memory" / "events-v1" / "manifest.json"
        self._embedder = embedder
        self._embed_lock = threading.Lock()
        self._sync_lock = threading.RLock()
        self._db = None
        self._table = None
        self.state = "unknown"
        self.error: str | None = None
        self._connect()

    @classmethod
    def get(cls, root: Path | None = None, **kwargs) -> "EventMemoryIndex":
        if root is None:
            from tlb_agent.core.paths import data_root

            root = data_root()
        key = str(absolute_root(root))
        with cls._lock:
            if key not in cls._instances:
                cls._instances[key] = cls(root, **kwargs)
            return cls._instances[key]

    @classmethod
    def reset(cls) -> None:
        with cls._lock:
            cls._instances.clear()

    # ── 连接与投影 ─────────────────────────────────────────────────────────
    def _connect(self) -> None:
        try:
            import lancedb
            import pyarrow as pa
        except Exception as exc:  # noqa: BLE001 - 可选依赖缺失只降级
            self.state, self.error = "unavailable", f"lance_unavailable: {exc}"
            return
        try:
            self._dir.mkdir(parents=True, exist_ok=True)
            self._db = lancedb.connect(str(self._dir))
            schema = pa.schema([
                pa.field("event_id", pa.string()),
                pa.field("scope_key", pa.string()),
                pa.field("kind", pa.string()),
                pa.field("occurred_at", pa.float64()),
                pa.field("seq", pa.int64()),
                pa.field("text", pa.string()),
                pa.field("vector", pa.list_(pa.float32(), _VECTOR_DIM)),
            ])
            if _TABLE in self._db.list_tables().tables:
                self._table = self._db.open_table(_TABLE)
            else:
                self._table = self._db.create_table(_TABLE, schema=schema)
            self.state = "ready"
        except Exception as exc:  # noqa: BLE001
            self.state, self.error = "degraded", f"lance_init_failed: {exc}"

    def _embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        with self._embed_lock:
            if self._embedder is None:
                from fastembed import TextEmbedding

                self._embedder = TextEmbedding(model_name=_MODEL_NAME)
            if callable(self._embedder) and not hasattr(self._embedder, "embed"):
                vectors = self._embedder(texts)
            else:
                vectors = [vector.tolist() for vector in self._embedder.embed(texts)]
        return [list(map(float, vector)) for vector in vectors]

    def _load_manifest(self) -> dict:
        try:
            raw = json.loads(self._manifest_path.read_text(encoding="utf-8"))
            return raw if isinstance(raw, dict) else {}
        except Exception:  # noqa: BLE001 - 投影可重建
            return {}

    def _save_manifest(self, manifest: dict) -> None:
        absolute_root(self.root)
        self._manifest_path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self._manifest_path.with_suffix(".tmp")
        temporary.write_text(json.dumps(manifest, ensure_ascii=False, sort_keys=True), encoding="utf-8")
        temporary.replace(self._manifest_path)

    def _active_events(self) -> list[dict]:
        with self.store._connect() as conn:  # noqa: SLF001 - 同包内的权威账本
            rows = conn.execute(
                "SELECT e.event_id,e.seq,e.title,e.description,e.project_id,e.kind,e.occurred_at "
                "FROM memory_events e WHERE e.status='active' ORDER BY e.seq").fetchall()
        return [dict(row) for row in rows]

    @staticmethod
    def _row_digest(event: dict) -> str:
        return hashlib.sha1(json.dumps(
            [event["title"], event["description"], event["project_id"], event["kind"], event["occurred_at"]],
            ensure_ascii=False, sort_keys=True).encode()).hexdigest()

    def sync(self, *, force: bool = False) -> dict:
        """把账本里新增/变化的事件投影进索引，并删除已失效的行。"""
        with self._sync_lock:
            events = self._active_events()
            if self._table is None or self.state == "unavailable":
                return {"state": self.state, "indexed": 0, "deleted": 0, "error": self.error}
            manifest = {} if force else self._load_manifest().get("events", {})
            current = {event["event_id"]: self._row_digest(event) for event in events}
            pending = [event for event in events if manifest.get(event["event_id"]) != current[event["event_id"]]]
            stale = [event_id for event_id in manifest if event_id not in current]
            indexed = 0
            if pending:
                try:
                    rows = []
                    for start in range(0, len(pending), _BATCH):
                        chunk = pending[start:start + _BATCH]
                        vectors = self._embed([f"{event['title']}\n{event['description']}" for event in chunk])
                        for event, vector in zip(chunk, vectors):
                            rows.append({
                                "event_id": event["event_id"],
                                "scope_key": event["project_id"] or "",
                                "kind": event["kind"],
                                "occurred_at": float(event["occurred_at"]) if event["occurred_at"] is not None else None,
                                "seq": int(event["seq"]),
                                "text": event["description"],
                                "vector": vector,
                            })
                    for row in rows:
                        self._table.delete(f"event_id = '{row['event_id']}'")
                    self._table.add(rows)
                    indexed = len(rows)
                except Exception as exc:  # noqa: BLE001 - 索引失败不阻断
                    self.state, self.error = "degraded", f"embed_failed: {exc}"
                    return {"state": "degraded", "indexed": 0, "deleted": 0, "error": self.error}
            deleted = 0
            for event_id in stale:
                try:
                    self._table.delete(f"event_id = '{event_id}'")
                    deleted += 1
                except Exception:  # noqa: BLE001
                    continue
            for event_id in stale:
                manifest.pop(event_id, None)
            manifest.update({event["event_id"]: current[event["event_id"]] for event in pending})
            self._save_manifest({"version": 1, "events": manifest})
            self.state = "ready" if self.state != "unavailable" else self.state
            return {"state": "ready", "indexed": indexed, "deleted": deleted, "error": None}

    def rebuild(self) -> dict:
        with self._sync_lock:
            if self._db is not None:
                try:
                    self._db.drop_table(_TABLE, ignore_missing=True)
                except Exception:  # noqa: BLE001
                    pass
            try:
                self._manifest_path.unlink()
            except OSError:
                pass
            self._connect()
            return self.sync(force=True)

    # ── 检索 ───────────────────────────────────────────────────────────────
    @staticmethod
    def _scope_keys(scope: MemoryScope) -> list[str]:
        if not isinstance(scope, MemoryScope):
            raise ValueError("trusted_memory_scope_required")
        if scope.all_projects:
            return []
        keys = sorted(scope.project_ids)
        if scope.include_global:
            keys.append("")
        return keys

    @staticmethod
    def _where(scope: MemoryScope, *, kind: str | None = None,
               time_from: float | None = None, time_to: float | None = None) -> str | None:
        clauses = []
        if not scope.all_projects:
            keys = EventMemoryIndex._scope_keys(scope)
            if not keys:
                return "1=0"
            escaped = ",".join("'" + key.replace("'", "''") + "'" for key in keys)
            clauses.append(f"scope_key IN ({escaped})")
        if kind is not None:
            clauses.append("kind = '" + kind.replace("'", "''") + "'")
        if time_from is not None:
            clauses.append(f"occurred_at >= {float(time_from)}")
        if time_to is not None:
            clauses.append(f"occurred_at <= {float(time_to)}")
        return " AND ".join(clauses) if clauses else None

    def _keyword_hits(self, query: str, *, scope: MemoryScope, limit: int, kind: str | None,
                      time_from: float | None, time_to: float | None) -> list[dict]:
        clause, args = EventMemoryStore._scope(scope)
        clauses = [clause, "e.status='active'"]
        tokens = _tokens(query) or [query.strip()[:64]]
        params = list(args)
        for token in tokens[:8]:
            clauses.append("(e.title LIKE ? OR e.description LIKE ?)")
            params.extend([f"%{token}%", f"%{token}%"])
        if kind is not None:
            clauses.append("e.kind=?")
            params.append(kind)
        if time_from is not None:
            clauses.append("e.occurred_at>=?")
            params.append(float(time_from))
        if time_to is not None:
            clauses.append("e.occurred_at<=?")
            params.append(float(time_to))
        with self.store._connect() as conn:  # noqa: SLF001
            rows = conn.execute(
                "SELECT e.*,b.source_json,b.extractor_version FROM memory_events e JOIN memory_batches b "
                "USING(batch_id) WHERE " + " AND ".join(clauses) +
                " ORDER BY COALESCE(e.occurred_at,-1) DESC,e.seq DESC LIMIT ?",
                [*params, limit]).fetchall()
        results = []
        for row in rows:
            text = f"{row['title']} {row['description']}".lower()
            score = sum(1 for token in tokens if token.lower() in text) / max(1, len(tokens))
            event = self.store._event(row)  # noqa: SLF001
            event["keyword_score"] = round(score, 4)
            event["match"] = "keyword"
            results.append(event)
        return results

    def search(self, query: str, *, scope: MemoryScope, limit: int = 8, kind: str | None = None,
               time_from: float | None = None, time_to: float | None = None) -> dict:
        """先按可信范围过滤，再做关键词/语义混合检索。"""
        if not isinstance(query, str) or not query.strip():
            raise ValueError("memory_query_invalid")
        if type(limit) is not int or not 1 <= limit <= 30:
            raise ValueError("memory_search_limit_invalid")
        keyword = self._keyword_hits(query, scope=scope, limit=limit, kind=kind,
                                     time_from=time_from, time_to=time_to)
        vector: list[dict] = []
        if self._table is not None and self.state == "ready":
            try:
                where = self._where(scope, kind=kind, time_from=time_from, time_to=time_to)
                vector_query = self._table.search(self._embed([query])[0]).limit(max(limit * 4, limit))
                if where:
                    vector_query = vector_query.where(where)
                for row in vector_query.to_list():
                    vector.append({"event_id": row["event_id"], "distance": row.get("_distance")})
            except Exception as exc:  # noqa: BLE001 - 语义失败退回关键词
                self.state, self.error = "degraded", f"search_failed: {exc}"
                vector = []
        merged: dict[str, dict] = {event["event_id"]: event for event in keyword}
        if vector:
            distance = {item["event_id"]: item["distance"] for item in vector}
            missing = [event_id for event_id in distance if event_id not in merged]
            for event_id in missing:
                event = self.store.get(event_id, scope=scope)
                if event is not None:
                    event["match"] = "vector"
                    merged[event_id] = event
            for event_id, event in merged.items():
                if event_id in distance and distance[event_id] is not None:
                    event["vector_distance"] = round(float(distance[event_id]), 6)
        results = sorted(merged.values(), key=lambda item: (
            -(item.get("keyword_score") or 0),
            item.get("vector_distance") if item.get("vector_distance") is not None else 1e9),
        )[:limit]
        return {"items": results, "reference_notice": REFERENCE_NOTICE,
                "degraded": self.state != "ready" and self.state != "unavailable",
                "index_state": self.state}

    def status(self) -> dict:
        rows = None
        if self._table is not None:
            try:
                rows = int(self._table.count_rows())
            except Exception:  # noqa: BLE001
                rows = None
        return {"state": self.state, "error": self.error, "rows": rows,
                "events": len(self._active_events()), "dir": str(self._dir)}
