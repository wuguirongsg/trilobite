"""M02: continuous capture, durable cursors/queue and recoverable extraction."""
from __future__ import annotations

import asyncio
import json
import sqlite3

from tlb_agent.memory.event_capture import (
    CaptureService,
    CompanionScanner,
    ConversationScanner,
    MemoryEventExtractor,
    ProjectRecordScanner,
    RunErrorScanner,
    record_voice_turn,
)
from tlb_agent.memory.event_queue import memory_db_path
from tlb_agent.memory.event_store import EventMemoryStore
from tlb_agent.memory.events import MemoryScope, MemorySource

ALL = MemoryScope(all_projects=True)
BASE = 1_700_000_000  # 秒


def msg(message_id, role, content, seconds=None):
    """会话消息用毫秒 createdAt（与 Rust 侧一致）。"""
    created = None if seconds is None else int(seconds * 1000)
    return {"messageId": message_id, "role": role, "content": content, "createdAt": created}


def write_conversations(root, messages, *, project="p1", conversation_id="c1", updated=None):
    directory = root / "conversations"
    directory.mkdir(parents=True, exist_ok=True)
    stamp = int((updated if updated is not None else BASE) * 1000)
    (directory / "_index.json").write_text(json.dumps([
        {"id": conversation_id, "updatedAt": stamp,
         **({"projectBinding": {"projectId": project}} if project else {})},
    ]), encoding="utf-8")
    (directory / f"{conversation_id}.json").write_text(json.dumps(messages), encoding="utf-8")


class FakeExtractor:
    """Deterministic stand-in for the LLM path; records what it was asked to do."""

    extractor_version = "test-v1"

    def __init__(self, *, fail=False):
        self.seen = []
        self.fail = fail

    async def digest(self, transcript, **kwargs):
        self.seen.append("digest")
        if self.fail:
            raise RuntimeError("model unavailable")
        return MemoryEventExtractor().digest_fallback(transcript), "fake"

    async def extract(self, source):
        self.seen.append(source.kind)
        if self.fail:
            raise RuntimeError("model unavailable")
        return MemoryEventExtractor().deterministic(source), "fake"


def service(root, *, scanners=None, extractor=None):
    # 测试里把「静置多久才算告一段落」设为 0：任何会话都可立即归纳。
    return CaptureService(root, extractor=extractor or FakeExtractor(),
                          max_digest_age=0.0,
                          scanners=scanners or [ConversationScanner(root)])


def test_bootstrap_skips_history_then_captures_new_message(tmp_path):
    write_conversations(tmp_path, [msg("m1", "user", "历史：之前讨论过离线运行。", BASE)])
    capture = service(tmp_path)
    first = capture.scan()
    assert first["conversation_message"]["state"] == "initialized"
    assert first["conversation_message"]["queued"] == 0
    assert capture.queue.pending_count() == 0

    # 新消息追加到同一会话：updatedAt 前进，只入队新内容（旧消息被队列身份去重）。
    write_conversations(tmp_path, [
        msg("m1", "user", "历史：之前讨论过离线运行。", BASE),
        msg("m2", "user", "用户要求：必须在离线环境运行。", BASE + 100),
    ], updated=BASE + 200)
    second = capture.scan()
    assert second["conversation_message"]["queued"] == 1
    result = asyncio.run(capture.process())
    assert result["processed"] == 1
    items = CaptureService(tmp_path).store.list(scope=ALL)["items"]
    # 整段会话作为归纳输入后，bootstrap 跳过的历史也会进入上下文
    assert len(items) == 1
    assert "必须在离线环境运行" in items[0]["description"]
    event = items[0]
    # 日记式条目代表整段会话，因此来源是会话区间、角色是系统归纳者
    assert event["actor"] == "runtime" and event["project_id"] == "p1"
    assert event["occurred_at"] == BASE + 100 and event["time_precision"] == "second"
    assert event["source_refs"][0]["kind"] == "conversation_digest"
    assert "仅供参考" in event["reference_notice"]


def test_repeated_scan_and_process_is_idempotent(tmp_path):
    write_conversations(tmp_path, [])
    capture = service(tmp_path)
    capture.scan()
    write_conversations(tmp_path, [
        msg("m1", "assistant", "我已报告完成，尚未核验。", BASE + 100),
    ], updated=BASE + 300)
    capture.scan()
    asyncio.run(capture.process())
    capture.scan()
    again = asyncio.run(capture.process())
    assert again["claimed"] == 0
    items = capture.store.list(scope=ALL)["items"]
    assert len(items) == 1 and items[0]["evidence_state"] == "reported"
    assert capture.queue.get_state("last_extract_mode") in {"digest:fake", "fake", "deterministic", None}


def test_unknown_time_is_kept_and_never_backfilled(tmp_path):
    write_conversations(tmp_path, [])
    capture = service(tmp_path)
    capture.scan()
    write_conversations(tmp_path, [msg("m9", "user", "时间未知的一条记录。", None)], updated=BASE + 400)
    capture.scan()
    asyncio.run(capture.process())
    event = capture.store.list(scope=ALL)["items"][0]
    assert event["occurred_at"] is None and event["time_precision"] == "unknown"


def test_crash_recovery_requeues_accepted_records(tmp_path):
    write_conversations(tmp_path, [])
    capture = service(tmp_path)
    capture.scan()
    write_conversations(tmp_path, [
        msg("m1", "user", "崩溃前已接受的记录。", BASE + 100),
    ], updated=BASE + 500)
    capture.scan()
    claimed = capture.queue.claim(limit=1)
    assert len(claimed) == 1
    # 模拟进程在抽取中途退出：running 残留。
    assert capture.queue.stats()["states"]["running"] == 1
    fresh = CaptureService(tmp_path, extractor=FakeExtractor(), max_digest_age=0.0,
                           scanners=[ConversationScanner(tmp_path)])
    assert fresh.queue.recover_running() == 1
    result = asyncio.run(fresh.process())
    assert result["processed"] == 1
    assert len(fresh.store.list(scope=ALL)["items"]) == 1


def test_failed_extraction_retries_then_stays_visible(tmp_path):
    write_conversations(tmp_path, [])
    capture = service(tmp_path, extractor=FakeExtractor(fail=True))
    capture.scan()
    write_conversations(tmp_path, [
        msg("m1", "user", "模型不可用时也不能丢记录。", BASE + 100),
    ], updated=BASE + 600)
    capture.scan()
    for _ in range(capture.queue.max_attempts):
        asyncio.run(capture.process())
    stats = capture.queue.stats()
    assert stats["states"].get("failed") == 1
    assert "model unavailable" in stats["failed"][0]["error"]
    # 失败后仍可显式重试，且不重复产生事件。
    assert capture.queue.retry_failed() == 1
    healthy = CaptureService(tmp_path, extractor=FakeExtractor(), max_digest_age=0.0,
                             scanners=[ConversationScanner(tmp_path)])
    asyncio.run(healthy.process())
    assert len(healthy.store.list(scope=ALL)["items"]) == 1


def test_source_change_after_enqueue_uses_latest_revision(tmp_path):
    write_conversations(tmp_path, [])
    capture = service(tmp_path)
    capture.scan()
    write_conversations(tmp_path, [
        msg("m1", "user", "第一版内容。", BASE + 100),
    ], updated=BASE + 700)
    capture.scan()
    # 原文在抽取前被编辑：旧修订作废，改以最新内容重新排队。
    write_conversations(tmp_path, [
        msg("m1", "user", "第二版内容（已修订）。", BASE + 100),
    ], updated=BASE + 800)
    result = asyncio.run(capture.process())
    assert result["skipped"] == 1
    asyncio.run(capture.process())
    items = capture.store.list(scope=ALL)["items"]
    assert [item["description"] for item in items] == ["第二版内容（已修订）。"]


def test_missing_source_is_suppressed_not_fabricated(tmp_path):
    write_conversations(tmp_path, [])
    capture = service(tmp_path)
    capture.scan()
    write_conversations(tmp_path, [
        msg("m1", "user", "这条会被删除。", BASE + 100),
    ], updated=BASE + 900)
    capture.scan()
    (tmp_path / "conversations" / "c1.json").unlink()
    result = asyncio.run(capture.process())
    assert result["skipped"] == 1
    assert capture.store.list(scope=ALL)["items"] == []
    assert capture.queue.stats()["states"]["suppressed"] == 1


def test_companion_sender_and_readonly_ledger(tmp_path):
    directory = tmp_path / "trilobite-chat"
    directory.mkdir(parents=True)
    path = directory / "runs.db"
    with sqlite3.connect(path) as conn:
        conn.execute("CREATE TABLE companion_messages (message_id TEXT PRIMARY KEY, sender TEXT, content TEXT, "
                     "project_id TEXT, created_at REAL)")
        conn.execute("INSERT INTO companion_messages VALUES ('b1','agent_b','B 报告：已派发任务。','p1',100.0)")
        conn.execute("INSERT INTO companion_messages VALUES ('u1','user','用户插话：先别改。','p1',101.0)")
        conn.execute("INSERT INTO companion_messages VALUES ('x1','system','内部消息',NULL,102.0)")
    capture = service(tmp_path, scanners=[CompanionScanner(tmp_path)])
    capture.scan()  # bootstrap 到当前末尾
    with sqlite3.connect(path) as conn:
        conn.execute("INSERT INTO companion_messages VALUES ('b2','agent_b','B 报告：任务已完成，未核验。','p1',103.0)")
    capture.scan()
    asyncio.run(capture.process())
    items = {item["actor"]: item for item in capture.store.list(scope=ALL)["items"]}
    assert set(items) == {"agent_b"}
    assert items["agent_b"]["evidence_state"] == "reported"
    assert items["agent_b"]["occurred_at"] == 103.0


def test_project_records_report_state_and_read_back_identical(tmp_path):
    with sqlite3.connect(tmp_path / "trilobite.db") as conn:
        conn.execute("CREATE TABLE requirements (id TEXT, project_id TEXT, title TEXT, description TEXT, "
                     "acceptance_criteria TEXT, status TEXT, created_at TEXT, updated_at TEXT)")
        conn.execute("INSERT INTO requirements VALUES ('r1','p1','离线运行','系统需离线可用','断网可用','ready',"
                     "'2026-01-01T00:00:00+00:00','2026-01-02T00:00:00+00:00')")
    capture = service(tmp_path, scanners=[ProjectRecordScanner(tmp_path)])
    capture.scan()
    with sqlite3.connect(tmp_path / "trilobite.db") as conn:
        conn.execute("UPDATE requirements SET status='done', updated_at='2026-01-03T00:00:00+00:00' WHERE id='r1'")
    capture.scan()
    asyncio.run(capture.process())
    event = capture.store.list(scope=ALL)["items"][0]
    assert event["kind"] == "requirement" and event["evidence_state"] == "stated"
    assert event["project_id"] == "p1"
    assert event["occurred_at"] == 1767398400.0
    read = capture.store.read_source(event["event_id"], scope=ALL)
    # 扫描器与回读适配器必须构造同一份原文，否则修订永远失效。
    assert read["state"] == "ready", read
    assert "系统需离线可用" in read["text"]


def test_run_error_is_verified_and_thoughts_are_ignored(tmp_path):
    directory = tmp_path / "trilobite-chat"
    directory.mkdir(parents=True)
    path = directory / "runs.db"
    with sqlite3.connect(path) as conn:
        conn.execute("CREATE TABLE chat_runs (run_id TEXT PRIMARY KEY, conversation_id TEXT)")
        conn.execute("CREATE TABLE chat_run_events (run_id TEXT, seq INTEGER, event TEXT, created_at REAL)")
        conn.execute("INSERT INTO chat_runs VALUES ('r1','c1')")
    capture = service(tmp_path, scanners=[RunErrorScanner(tmp_path)])
    capture.scan()  # bootstrap：历史不回填
    with sqlite3.connect(path) as conn:
        conn.execute("INSERT INTO chat_run_events VALUES ('r1',1,?,100.0)",
                     (json.dumps({"type": "thought", "content": "内部推理"}),))
        conn.execute("INSERT INTO chat_run_events VALUES ('r1',2,?,101.0)",
                     (json.dumps({"type": "error", "code": "tool_failed", "message": "测试命令退出码 1"}),))
    capture.scan()
    asyncio.run(capture.process())
    items = capture.store.list(scope=ALL)["items"]
    assert len(items) == 1
    assert items[0]["kind"] == "error" and items[0]["evidence_state"] == "verified"
    assert "内部推理" not in json.dumps(items, ensure_ascii=False)


def test_voice_turn_is_persisted_once_and_readable(tmp_path):
    first = record_voice_turn(tmp_path, turn_id="t1", role="user", text="语音里我说要查天气。", project_id="p1")
    again = record_voice_turn(tmp_path, turn_id="t1", role="user", text="语音里我说要查天气。", project_id="p1")
    assert first is not None and again is not None
    lines = (tmp_path / "memory" / "events-v1" / "voice-turns.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    capture = service(tmp_path, scanners=[])
    capture.queue.enqueue([first])
    asyncio.run(capture.process())
    event = capture.store.list(scope=ALL)["items"][0]
    assert event["actor"] == "user" and event["description"] == "语音里我说要查天气。"
    assert capture.store.read_source(event["event_id"], scope=ALL)["state"] == "ready"


def test_extractor_degrades_on_bad_model_output_and_never_upgrades_evidence():
    source = MemorySource("conversation_message", {"conversation_id": "c1", "message_id": "m1"}, "user",
                          "用户要求离线运行。", "p1", BASE, "second")

    class Bad:
        async def ainvoke(self, *_args, **_kwargs):
            return type("R", (), {"content": "not json"})()

    extractor = MemoryEventExtractor(llm_factory=lambda: Bad())
    drafts, mode = asyncio.run(extractor.extract(source))
    assert mode in {"fallback", "fallback_empty"} and drafts and drafts[0].description == "用户要求离线运行。"

    class ClaimsVerified:
        async def ainvoke(self, *_args, **_kwargs):
            return type("R", (), {"content": json.dumps([
                {"key": "k1", "title": "离线", "description": "用户要求离线运行。",
                 "kind": "requirement", "evidence_state": "verified"}])})()

    extractor = MemoryEventExtractor(llm_factory=lambda: ClaimsVerified())
    drafts, mode = asyncio.run(extractor.extract(source))
    assert mode == "llm" and drafts[0].evidence_state == "observed"


def test_long_source_is_split_not_silently_truncated():
    text = "。".join([f"第{i}段说明" for i in range(80)])
    source = MemorySource("conversation_message", {"conversation_id": "c1", "message_id": "m1"}, "user",
                          text, "p1", BASE, "second")
    drafts = MemoryEventExtractor().deterministic(source)
    assert len(drafts) > 1
    assert all(len(draft.description) <= 300 for draft in drafts)
    assert "片段" in drafts[0].title


def test_worker_cycle_scans_and_processes_in_background_shape(tmp_path):
    write_conversations(tmp_path, [])
    capture = service(tmp_path)
    capture.scan()
    write_conversations(tmp_path, [
        msg("m1", "user", "启动后必须被记录下来。", BASE + 100),
    ], updated=BASE + 1000)
    result = asyncio.run(capture.run_once())
    assert result["process"]["processed"] == 1
    status = capture.status()
    assert status["worker"]["running"] is False
    assert status["queue"]["states"]["done"] == 1
    assert status["last_scan_at"] is not None


def test_queue_only_stores_identity_not_source_body(tmp_path):
    write_conversations(tmp_path, [])
    capture = service(tmp_path)
    capture.scan()
    secret = "用户口令 password=hunter2 不要入库"
    write_conversations(tmp_path, [
        msg("m1", "user", secret, BASE + 100),
    ], updated=BASE + 1100)
    capture.scan()
    with sqlite3.connect(memory_db_path(tmp_path)) as conn:
        dumped = json.dumps(conn.execute("SELECT * FROM memory_extract_queue").fetchall(), ensure_ascii=False)
    assert "hunter2" not in dumped



def test_ledger_and_run_events_are_not_memorized():
    """账本与运行日志不进事件记忆：它们本身可查询，复制进来只是噪音。"""
    from tlb_agent.memory.events import MemorySource

    extractor = MemoryEventExtractor()
    run_error = MemorySource("run_event", {"run_id": "r1", "seq": "1"}, "runtime",
                             "review_read_budget_exhausted", None, None, "unknown")
    drafts, mode = asyncio.run(extractor.extract(run_error))
    assert drafts == [] and mode == "not_memorable"

    record = MemorySource("project_record",
                          {"project_id": "p1", "record_kind": "requirement", "record_id": "r1"},
                          "runtime", "需求一：做某事", "p1", None, "unknown")
    drafts, mode = asyncio.run(extractor.extract(record))
    assert drafts == [] and mode == "not_memorable"
