"""日记式事件记忆（REQ-164）：会话聚合归纳，不记执行细节。"""
from __future__ import annotations

import asyncio
import json

import pytest

from tlb_agent.memory.event_capture import (
    MAX_DIGEST_AGE,
    MIN_DIGEST_TURNS,
    CaptureService,
    MemoryEventExtractor,
)
from tlb_agent.memory.event_queue import CaptureQueue
from tlb_agent.memory.event_sources import MemorySourceReader
from tlb_agent.memory.event_store import EventMemoryStore
from tlb_agent.memory.events import EventDraft, MemoryScope


def _write_conversation(root, messages, *, conversation_id="c1", project_id="p1"):
    base = root / "conversations"
    base.mkdir(parents=True, exist_ok=True)
    entry = {"id": conversation_id, "updatedAt": 1_700_000_000_000}
    if project_id:
        entry["projectBinding"] = {"projectId": project_id}
    (base / "_index.json").write_text(json.dumps([entry]), encoding="utf-8")
    payload = [
        {"messageId": f"m{index}", "role": role, "content": content,
         "createdAt": 1_700_000_000_000 + index * 1000}
        for index, (role, content) in enumerate(messages)
    ]
    (base / f"{conversation_id}.json").write_text(json.dumps(payload), encoding="utf-8")


class _StubExtractor(MemoryEventExtractor):
    """只替换归纳结果，其余（解析、兜底）走真实实现。"""

    def __init__(self, drafts):
        super().__init__()
        self._drafts = drafts
        self.transcript = ""

    async def digest(self, transcript, **kwargs):
        self.transcript = transcript
        return list(self._drafts), "llm"


def _service(tmp_path, extractor, *, max_digest_age=0.0):
    queue = CaptureQueue(db_path=tmp_path / "memory" / "events-v1" / "events.db")
    return CaptureService(tmp_path, store=EventMemoryStore(tmp_path), queue=queue,
                          scanners=[], extractor=extractor, max_digest_age=max_digest_age), queue


def _enqueue_conversation(tmp_path, queue, messages, *, conversation_id="c1"):
    reader = MemorySourceReader(tmp_path)
    sources = [reader.conversation(conversation_id, f"m{index}") for index in range(len(messages))]
    return queue.enqueue(sources)


SPEC = [
    ("user", "帮我把事件记忆改成像写日记那样"),
    ("assistant", "我先看现有抽取粒度。"),
    ("assistant", "执行 ls 确认文件已不存在，rm /Users/x/scratch/memory/user_memory.jsonl 已执行。"),
    ("assistant", "全数据根扫描无残留。"),
    ("user", "对，只记核心事件就行"),
    ("assistant", "明白，一次工作留一条主线。"),
]


def test_session_is_digested_into_one_diary_entry_without_command_details(tmp_path):
    _write_conversation(tmp_path, SPEC)
    drafts = [EventDraft(key="d1", title="事件记忆改为日记式粒度",
                         description="用户要求记忆像日记：一次工作只留核心主线，已完成 M1–M5 并移除旧记忆模式。",
                         kind="requirement", evidence_state="reported")]
    extractor = _StubExtractor(drafts)
    service, queue = _service(tmp_path, extractor)
    assert _enqueue_conversation(tmp_path, queue, SPEC)["queued"] == len(SPEC)

    result = asyncio.run(service.digest_sessions(limit=2))

    assert result["processed"] == 1
    items = EventMemoryStore(tmp_path).list(scope=MemoryScope(all_projects=True))["items"]
    assert len(items) == 1, "一次会话只应产出一条日记条目"
    blob = items[0]["title"] + items[0]["description"]
    for detail in ("rm ", "/Users/", "ls ", "扫描"):
        assert detail not in blob, f"日记条目不应包含执行细节：{detail}"
    assert items[0]["project_id"] == "p1"
    # 归纳输入是带角色的转录，而不是单条消息
    assert "用户：" in extractor.transcript and "助手：" in extractor.transcript


def test_no_progress_session_produces_no_events(tmp_path):
    chat = [("user", "好"), ("assistant", "收到。")] * 3
    _write_conversation(tmp_path, chat)
    service, queue = _service(tmp_path, _StubExtractor([]))
    _enqueue_conversation(tmp_path, queue, chat)

    result = asyncio.run(service.digest_sessions(limit=2))

    assert result["processed"] == 1
    assert EventMemoryStore(tmp_path).list(scope=MemoryScope(all_projects=True))["items"] == []
    assert queue.stats()["states"].get("pending", 0) == 0, "消费过的消息不应留在队列里反复重试"


def test_short_session_waits_until_it_settles(tmp_path):
    chat = SPEC[:2]
    _write_conversation(tmp_path, chat)
    service, queue = _service(tmp_path, _StubExtractor([]), max_digest_age=MAX_DIGEST_AGE)
    _enqueue_conversation(tmp_path, queue, chat)

    assert asyncio.run(service.digest_sessions(limit=2))["processed"] == 0
    assert len(service.pending_sessions()) == 0

    # 静置超过阈值后，即使条数不足也会归纳
    with queue._connect() as conn:  # noqa: SLF001 - 测试直接改老化时间
        conn.execute("UPDATE memory_extract_queue SET created_at=created_at-?",
                     (MAX_DIGEST_AGE + 60,))
    groups = service.pending_sessions()
    assert len(groups) == 1 and len(groups[0]["rows"]) == len(chat)
    assert MIN_DIGEST_TURNS > len(chat)


def test_digest_source_reads_back_the_whole_range(tmp_path):
    _write_conversation(tmp_path, SPEC)
    reader = MemorySourceReader(tmp_path)
    source = reader.conversation_digest("c1", "m0", "m3")

    assert source.kind == "conversation_digest"
    assert source.project_id == "p1"
    assert "帮我把事件记忆改成像写日记那样" in source.text
    assert "全数据根扫描无残留" in source.text
    assert "对，只记核心事件就行" not in source.text, "区间外的消息不应进入来源原文"
    assert reader.load("conversation_digest", dict(source.locator)).text == source.text

    # 端点顺序无关：反向给出同一区间应得到同一段原文
    assert reader.conversation_digest("c1", "m3", "m0").text == source.text



def test_clear_drops_events_and_keeps_them_from_coming_back(tmp_path):
    store = EventMemoryStore(tmp_path)
    _write_conversation(tmp_path, SPEC)
    source = MemorySourceReader(tmp_path).conversation("c1", "m0")
    draft = EventDraft(key="a", title="旧条目", description="旧的细碎事件",
                       kind="decision", evidence_state="reported")
    store.ingest(source, [draft], extractor_version="test-v1")
    assert store.list(scope=MemoryScope(all_projects=True))["items"]

    assert store.clear(scope=MemoryScope(all_projects=True)) >= 1
    assert store.list(scope=MemoryScope(all_projects=True))["items"] == []

    again = store.ingest(source, [draft], extractor_version="test-v1")
    assert again["state"] == "suppressed", "被清空的来源不应被回填或重放复活"



def test_digest_input_is_the_whole_conversation(tmp_path):
    """归纳输入是整段会话，而不是当前窗口——先通读再决定记什么。"""
    _write_conversation(tmp_path, SPEC)
    stub = _StubExtractor([])
    service, queue = _service(tmp_path, stub)
    reader = MemorySourceReader(tmp_path)
    # 只把最后两条入队（模拟窗口），归纳时仍应看到整段会话
    queue.enqueue([reader.conversation("c1", f"m{index}") for index in (4, 5)])

    assert asyncio.run(service.digest_sessions(limit=2))["processed"] == 1
    assert SPEC[0][1] in stub.transcript
    assert SPEC[2][1] in stub.transcript
    assert SPEC[5][1] in stub.transcript
