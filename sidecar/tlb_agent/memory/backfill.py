"""历史回填（M06）：存量来源盘点、可暂停续跑的全量回填与覆盖报告。

设计要点：

- **盘点**：真实来源清单覆盖主对话、伙伴 B/A 消息、项目账本、运行错误、旧记忆、已存语音，
  给出每类可回填条目数与当前覆盖水位。旧记忆模式已移除，盘点里明确标为 removed 而不是 0。
- **单元**：主对话按会话切段（每段 ``MAX_TURNS_PER_SEGMENT`` 条可见消息），其余来源按单条。
  单元顺序是确定性的，因此"已处理到第 N 个"可以安全地当作续跑游标。
- **幂等**：每个单元先算来源身份；账本里该来源已有事件就跳过。重复执行不重复计费、
  不产生重复事件，删除过（墓碑）的来源也不会复活。
- **部分完成**：失败逐条记录，报告里 ``partial`` 明确为真，不冒充完成。
"""
from __future__ import annotations

import asyncio
import json
import logging
import sqlite3
import threading
import time
from contextlib import closing
from pathlib import Path

from .event_capture import MemoryEventExtractor
from .event_sources import MemorySourceReader, SourceUnavailable, absolute_root
from .event_store import EventMemoryStore
from .events import MemoryScope

logger = logging.getLogger(__name__)

MAX_TURNS_PER_SEGMENT = 40
MAX_FAILURES_KEPT = 50
MAX_UNITS_PER_RUN = 5000

_SCHEMA = """
CREATE TABLE IF NOT EXISTS memory_backfill (
  scope_key TEXT PRIMARY KEY,
  status TEXT NOT NULL,
  cursor INTEGER NOT NULL DEFAULT 0,
  total INTEGER NOT NULL DEFAULT 0,
  processed INTEGER NOT NULL DEFAULT 0,
  skipped INTEGER NOT NULL DEFAULT 0,
  failed INTEGER NOT NULL DEFAULT 0,
  failures_json TEXT NOT NULL DEFAULT '[]',
  inventory_json TEXT NOT NULL DEFAULT '{}',
  started_at REAL,
  updated_at REAL NOT NULL,
  error TEXT
);
"""


def _clean(text: str) -> str:
    return (text or "").strip()


def _segment(conversation_id: str, messages: list[dict]) -> list[tuple[str, str]]:
    """把一条会话的可见消息切成 [(from_message_id, to_message_id)] 段。"""
    visible: list[str] = []
    for ordinal, message in enumerate(messages):
        if not isinstance(message, dict):
            continue
        if message.get("role") not in {"user", "assistant"}:
            continue
        if not isinstance(message.get("content"), str) or not _clean(message["content"]):
            continue
        identity = message.get("messageId")
        if not identity:
            identity = f"legacy-{conversation_id}-{ordinal}"
        visible.append(str(identity))
    if not visible:
        return []
    spans = []
    for start in range(0, len(visible), MAX_TURNS_PER_SEGMENT):
        chunk = visible[start:start + MAX_TURNS_PER_SEGMENT]
        spans.append((chunk[0], chunk[-1]))
    return spans


class BackfillService:
    """可暂停、可续跑、幂等的历史回填。"""

    _instances: dict[str, "BackfillService"] = {}
    _lock = threading.Lock()

    def __init__(self, root: Path | None = None, *, store: EventMemoryStore | None = None,
                 extractor: MemoryEventExtractor | None = None, db_path: Path | None = None,
                 finish_side_effects: bool = True):
        if root is None:
            from tlb_agent.core.paths import data_root

            root = data_root()
        self.root = absolute_root(root)
        self.store = store or EventMemoryStore(self.root)
        self.extractor = extractor or MemoryEventExtractor()
        self.finish_side_effects = bool(finish_side_effects)
        self.path = Path(db_path) if db_path else self.root / "memory" / "events-v1" / "events.db"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._thread: threading.Thread | None = None
        with self._connect() as conn:
            conn.executescript(_SCHEMA)

    @classmethod
    def get(cls, root: Path | None = None, **kwargs) -> "BackfillService":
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

    # ── 存储 ───────────────────────────────────────────────────────────────
    def _connect(self):
        # isolation_level=None：每条语句立即提交，避免 closing() 只关闭不回滚/提交导致进度丢失。
        conn = sqlite3.connect(str(self.path), timeout=15.0, isolation_level=None)
        conn.row_factory = sqlite3.Row
        return closing(conn)

    def _row(self, scope_key: str) -> dict | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM memory_backfill WHERE scope_key=?", (scope_key,)).fetchone()
        return dict(row) if row is not None else None

    def _save(self, scope_key: str, **fields) -> None:
        now = time.time()
        current = self._row(scope_key) or {
            "status": "idle", "cursor": 0, "total": 0, "processed": 0, "skipped": 0,
            "failed": 0, "failures_json": "[]", "inventory_json": "{}",
            "started_at": None, "error": None,
        }
        current.update(fields)
        current["updated_at"] = now
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO memory_backfill(scope_key,status,cursor,total,processed,skipped,"
                "failed,failures_json,inventory_json,started_at,updated_at,error) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(scope_key) DO UPDATE SET "
                "status=excluded.status,cursor=excluded.cursor,total=excluded.total,"
                "processed=excluded.processed,skipped=excluded.skipped,failed=excluded.failed,"
                "failures_json=excluded.failures_json,inventory_json=excluded.inventory_json,"
                "started_at=excluded.started_at,updated_at=excluded.updated_at,error=excluded.error",
                (scope_key, current["status"], int(current["cursor"] or 0), int(current["total"] or 0),
                 int(current["processed"] or 0), int(current["skipped"] or 0), int(current["failed"] or 0),
                 current["failures_json"], current["inventory_json"], current["started_at"],
                 current["updated_at"], current["error"]))

    # ── 盘点 ───────────────────────────────────────────────────────────────
    def _conversation_index(self) -> list[dict]:
        try:
            raw = json.loads((self.root / "conversations" / "_index.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        return [item for item in raw if isinstance(item, dict) and isinstance(item.get("id"), str)]

    def _conversation_messages(self, conversation_id: str) -> list[dict]:
        if "/" in conversation_id or "\\" in conversation_id or conversation_id in {".", ".."}:
            return []
        try:
            raw = json.loads(
                (self.root / "conversations" / f"{conversation_id}.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        messages = raw.get("messages") if isinstance(raw, dict) else raw
        return messages if isinstance(messages, list) else []

    def _runs_db(self) -> Path:
        return self.root / "trilobite-chat" / "runs.db"

    def _ledger_db(self) -> Path:
        return self.root / "trilobite.db"

    def _count(self, db_path: Path, sql: str, args: tuple = ()) -> int:
        if not db_path.exists():
            return 0
        try:
            conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=5.0)
        except sqlite3.Error:
            return 0
        try:
            row = conn.execute(sql, args).fetchone()
            return int(row[0]) if row and row[0] is not None else 0
        except sqlite3.Error:
            return 0
        finally:
            conn.close()

    def inventory(self) -> dict:
        """真实来源清单：每类的可回填条目数与状态。"""
        sessions = self._conversation_index()
        conversation_messages = 0
        conversation_segments = 0
        for entry in sessions:
            messages = self._conversation_messages(entry["id"])
            spans = _segment(entry["id"], messages)
            conversation_segments += len(spans)
            for message in messages:
                if isinstance(message, dict) and message.get("role") in {"user", "assistant"} \
                        and isinstance(message.get("content"), str) and _clean(message["content"]):
                    conversation_messages += 1
        runs = self._runs_db()
        ledger = self._ledger_db()
        voice_path = self.root / "memory" / "events-v1" / "voice-turns.jsonl"
        voice_rows = 0
        if voice_path.exists():
            try:
                with voice_path.open("r", encoding="utf-8") as handle:
                    voice_rows = sum(1 for line in handle if line.strip())
            except OSError:
                voice_rows = 0
        return {
            "generated_at": time.time(),
            "sources": {
                "conversation_message": {"state": "available", "unit": "segment",
                                         "sessions": len(sessions), "messages": conversation_messages,
                                         "units": conversation_segments},
                "companion_message": {"state": "available", "unit": "message",
                                      "units": self._count(runs, "SELECT count(*) FROM companion_messages")},
                "project_record": {"state": "available", "unit": "record",
                                   "requirements": self._count(ledger, "SELECT count(*) FROM requirements"),
                                   "tasks": self._count(ledger, "SELECT count(*) FROM tasks"),
                                   "dev_log": self._count(ledger, "SELECT count(*) FROM project_dev_log")},
                "run_event": {"state": "available", "unit": "event",
                              "units": self._count(runs, "SELECT count(*) FROM chat_run_events")},
                "legacy_user": {"state": "removed", "unit": "entry", "units": 0,
                                "note": "旧「Agent 记忆」模式已删除，不再有可回填数据"},
                "voice_turn": {"state": "available" if voice_rows else "empty", "unit": "turn",
                               "units": voice_rows},
            },
        }

    # ── 回填单元 ───────────────────────────────────────────────────────────
    def _units(self) -> list[dict]:
        units: list[dict] = []
        sessions = sorted(self._conversation_index(), key=lambda item: item["id"])
        for entry in sessions:
            conversation_id = entry["id"]
            for start, end in _segment(conversation_id, self._conversation_messages(conversation_id)):
                units.append({"kind": "conversation_segment", "conversation_id": conversation_id,
                              "from_message_id": start, "to_message_id": end})
        runs = self._runs_db()
        if runs.exists():
            try:
                conn = sqlite3.connect(f"file:{runs}?mode=ro", uri=True, timeout=5.0)
                conn.row_factory = sqlite3.Row
                for row in conn.execute(
                        "SELECT message_id FROM companion_messages ORDER BY created_at, message_id"):
                    units.append({"kind": "companion_message", "message_id": row["message_id"]})
                for row in conn.execute("SELECT run_id, seq FROM chat_run_events ORDER BY run_id, seq"):
                    units.append({"kind": "run_event", "run_id": row["run_id"], "seq": int(row["seq"])})
                conn.close()
            except sqlite3.Error:
                pass
        ledger = self._ledger_db()
        if ledger.exists():
            try:
                conn = sqlite3.connect(f"file:{ledger}?mode=ro", uri=True, timeout=5.0)
                conn.row_factory = sqlite3.Row
                for table, record_kind in (("requirements", "requirement"), ("tasks", "task"),
                                           ("project_dev_log", "dev_log")):
                    try:
                        for row in conn.execute(f"SELECT id, project_id FROM {table} ORDER BY id"):
                            units.append({"kind": "project_record", "project_id": row["project_id"],
                                          "record_kind": record_kind, "record_id": str(row["id"])})
                    except sqlite3.Error:
                        continue
                conn.close()
            except sqlite3.Error:
                pass
        voice_path = self.root / "memory" / "events-v1" / "voice-turns.jsonl"
        if voice_path.exists():
            try:
                with voice_path.open("r", encoding="utf-8") as handle:
                    for line in handle:
                        line = line.strip()
                        if not line:
                            continue
                        try:
                            payload = json.loads(line)
                        except ValueError:
                            continue
                        if isinstance(payload, dict) and isinstance(payload.get("turn_id"), str):
                            units.append({"kind": "voice_turn", "turn_id": payload["turn_id"]})
            except OSError:
                pass
        return units[:MAX_UNITS_PER_RUN]

    def _load(self, unit: dict):
        reader = MemorySourceReader(self.root)
        if unit["kind"] == "conversation_segment":
            return reader.conversation_digest(
                unit["conversation_id"], unit["from_message_id"], unit["to_message_id"])
        if unit["kind"] == "companion_message":
            return reader.companion(unit["message_id"])
        if unit["kind"] == "run_event":
            return reader.run_event(unit["run_id"], unit["seq"])
        if unit["kind"] == "project_record":
            return reader.project_record(unit["project_id"], unit["record_kind"], unit["record_id"])
        if unit["kind"] == "voice_turn":
            return reader.voice_turn(unit["turn_id"])
        raise ValueError(f"unknown backfill unit: {unit['kind']}")

    async def _apply(self, unit: dict) -> str:
        try:
            source = self._load(unit)
        except (SourceUnavailable, ValueError) as exc:
            logger.info("backfill source unavailable (%s): %s", unit, exc)
            return "skipped"
        descriptor = source.descriptor()
        if self.store.head(source.kind, descriptor["source_id"]):
            # 该来源已入账（含被删除的墓碑）：不重复计费，也不复活。
            return "skipped"
        if unit["kind"] == "conversation_segment":
            drafts, _mode = await self.extractor.digest(source.text)
        else:
            drafts, _mode = await self.extractor.extract(source)
        head = self.store.head(source.kind, descriptor["source_id"])
        self.store.ingest(source, drafts, extractor_version=self.extractor.extractor_version,
                          expected_head=head)
        return "processed"

    # ── 执行 ───────────────────────────────────────────────────────────────
    def status(self, scope_key: str = "") -> dict:
        row = self._row(scope_key) or {
            "scope_key": scope_key, "status": "idle", "cursor": 0, "total": 0,
            "processed": 0, "skipped": 0, "failed": 0, "failures_json": "[]",
            "inventory_json": "{}", "started_at": None, "updated_at": None, "error": None,
        }
        failures = json.loads(row.pop("failures_json") or "[]")
        inventory = json.loads(row.pop("inventory_json") or "{}")
        total = int(row.get("total") or 0)
        cursor = int(row.get("cursor") or 0)
        return {
            **row,
            "cursor": cursor,
            "total": total,
            "remaining": max(0, total - cursor),
            "partial": bool(row.get("failed")) or cursor < total,
            "failures": failures,
            "inventory": inventory,
            "worker_alive": bool(self._thread and self._thread.is_alive()),
        }

    def start(self, *, scope_key: str = "", dry_run: bool = False) -> dict:
        """开始（或从断点继续）回填。``dry_run`` 只做盘点，不调用模型。"""
        inventory = self.inventory()
        if dry_run:
            return {"state": "dry_run", "inventory": inventory, "status": self.status(scope_key)}
        units = self._units()
        current = self._row(scope_key) or {}
        cursor = int(current.get("cursor") or 0)
        if current.get("status") == "done" or cursor >= len(units):
            cursor = 0 if current.get("status") == "done" else cursor
        self._save(scope_key, status="running", cursor=cursor, total=len(units),
                   inventory_json=json.dumps(inventory, ensure_ascii=False),
                   started_at=time.time(), error=None)
        return {"state": "started", "total": len(units), "cursor": cursor, "inventory": inventory}

    def pause(self, *, scope_key: str = "") -> dict:
        self._save(scope_key, status="paused")
        return self.status(scope_key)

    def resume(self, *, scope_key: str = "") -> dict:
        current = self._row(scope_key) or {}
        if current.get("status") == "running":
            return self.status(scope_key)
        self._save(scope_key, status="running", error=None)
        return self.status(scope_key)

    async def run_chunk(self, *, scope_key: str = "", budget: int = 4,
                        time_budget: float = 120.0) -> dict:
        """处理一小批单元；返回本次增量与最新状态。"""
        row = self._row(scope_key)
        if row is None or row["status"] != "running":
            return {"state": "idle", "processed": 0, "skipped": 0, "failed": 0,
                    "status": self.status(scope_key)}
        units = self._units()
        cursor = int(row["cursor"] or 0)
        processed = int(row["processed"] or 0)
        skipped = int(row["skipped"] or 0)
        failed = int(row["failed"] or 0)
        failures = json.loads(row["failures_json"] or "[]")
        started = time.monotonic()
        batch = 0
        while cursor < len(units) and batch < max(1, budget):
            if time.monotonic() - started > time_budget:
                break
            latest = self._row(scope_key)
            if latest is None or latest["status"] != "running":
                break
            unit = units[cursor]
            try:
                outcome = await self._apply(unit)
            except Exception as exc:  # noqa: BLE001 - 单条失败不吞掉整批
                failed += 1
                if len(failures) < MAX_FAILURES_KEPT:
                    failures.append({"unit": unit, "error": str(exc)[:300]})
                logger.warning("backfill unit failed (%s): %s", unit, exc)
            else:
                if outcome == "skipped":
                    skipped += 1
                else:
                    processed += 1
            cursor += 1
            batch += 1
            self._save(scope_key, cursor=cursor, total=len(units), processed=processed,
                       skipped=skipped, failed=failed,
                       failures_json=json.dumps(failures, ensure_ascii=False))
        done = cursor >= len(units)
        self._save(scope_key, status="done" if done else "running", cursor=cursor,
                   total=len(units), processed=processed, skipped=skipped, failed=failed,
                   failures_json=json.dumps(failures, ensure_ascii=False))
        if done:
            await self._finish(scope_key)
        return {"state": "done" if done else "running", "processed": processed,
                "skipped": skipped, "failed": failed, "status": self.status(scope_key)}

    async def _finish(self, scope_key: str) -> None:
        """回填收尾：追平索引并让总体记忆重新生成。"""
        if not self.finish_side_effects:
            return
        try:
            from .event_index import EventMemoryIndex

            EventMemoryIndex.get(self.root).sync()
        except Exception:  # noqa: BLE001 - 索引失败不改变回填结论
            logger.warning("backfill index sync failed", exc_info=True)
        try:
            from .overview import MemoryOverviewService

            service = MemoryOverviewService.get(self.root)
            scopes = [scope_key] if scope_key else [""]
            for key in scopes:
                service.generate(key, force=True)
        except Exception:  # noqa: BLE001
            logger.warning("backfill overview generation failed", exc_info=True)

    async def run_until_stop(self, *, scope_key: str = "", budget: int = 4,
                             max_seconds: float = 3600.0) -> dict:
        started = time.monotonic()
        while time.monotonic() - started < max_seconds:
            result = await self.run_chunk(scope_key=scope_key, budget=budget)
            if result.get("state") != "running":
                break
            await asyncio.sleep(0.5)
        return self.status(scope_key)

    def start_background(self, *, scope_key: str = "", budget: int = 4) -> dict:
        """在后台线程里跑到完成/暂停；失败只记录不抛出。"""
        if self._thread and self._thread.is_alive():
            return {"state": "already_running", "status": self.status(scope_key)}
        started = self.start(scope_key=scope_key)

        def run() -> None:
            try:
                asyncio.run(self.run_until_stop(scope_key=scope_key, budget=budget))
            except Exception as exc:  # noqa: BLE001
                logger.exception("backfill failed")
                self._save(scope_key, status="failed", error=str(exc)[:300])

        self._thread = threading.Thread(target=run, name="memory-backfill", daemon=True)
        self._thread.start()
        return {**started, "state": "scheduled"}
