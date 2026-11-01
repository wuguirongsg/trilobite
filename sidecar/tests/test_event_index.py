"""事件记忆检索投影与工具（M03）测试。"""
from __future__ import annotations

import json
import math
import zlib

import pytest

from tlb_agent.memory.event_index import EventMemoryIndex
from tlb_agent.memory.event_store import EventMemoryStore
from tlb_agent.memory.events import EventDraft, MemoryScope, MemorySource


def _bag(text: str, dim: int = 512) -> list[float]:
    """确定性词袋向量：字面重叠越多越接近，不依赖模型下载。"""
    vector = [0.0] * dim
    for char in text:
        if char.isalnum():
            vector[zlib.crc32(char.encode()) % dim] += 1.0
    norm = math.sqrt(sum(value * value for value in vector)) or 1.0
    return [value / norm for value in vector]


def _source(text: str, *, project_id=None, occurred=1_700_000_000.0, actor="user",
            locator=None, kind="conversation_message") -> MemorySource:
    return MemorySource(
        kind=kind,
        locator=locator or {"conversation_id": "c1", "message_id": f"m-{zlib.crc32(text.encode())}"},
        actor=actor,
        text=text,
        project_id=project_id,
        occurred_at=occurred,
        time_precision="second",
    )


def _draft(key: str, title: str, description: str, kind="decision", evidence="stated") -> EventDraft:
    return EventDraft(key=key, title=title, description=description, kind=kind, evidence_state=evidence)


def _ingest(store: EventMemoryStore, text, drafts, **kwargs):
    return store.ingest(_source(text, **kwargs), drafts, extractor_version="test-v1")


@pytest.fixture()
def store(tmp_path):
    return EventMemoryStore(tmp_path)


@pytest.fixture()
def index(tmp_path, store):
    return EventMemoryIndex(tmp_path, store=store, embedder=lambda texts: [_bag(t) for t in texts])


@pytest.fixture()
def scope():
    return MemoryScope(project_ids=frozenset({"p1"}), include_global=True)


def _seed(store):
    _ingest(store, "我们把登录超时从 30 秒改成 8 秒",
            [_draft("a", "登录超时调整为 8 秒", "登录接口超时由 30 秒改为 8 秒，避免长时间挂起。")],
            project_id="p1")
    _ingest(store, "季度预算另行讨论",
            [_draft("b", "季度预算讨论", "季度预算在下次会上讨论，暂不结论。", kind="discussion")],
            project_id="p1")
    _ingest(store, "另一个项目的登录方案",
            [_draft("c", "外部项目登录方案", "外部项目使用短信验证码登录，与超时无关。")],
            project_id="p2")
    _ingest(store, "未绑定项目的通用约定",
            [_draft("d", "通用提交约定", "提交信息使用祈使句，说明改了什么。")],
            project_id=None)


def test_keyword_search_hits_and_returns_metadata(tmp_path, store, index, scope):
    _seed(store)
    result = index.search("登录超时", scope=scope)
    titles = [item["title"] for item in result["items"]]
    assert "登录超时调整为 8 秒" in titles
    assert result["index_state"] in {"ready", "degraded"}
    assert result["reference_notice"].startswith("历史记忆")
    hit = next(item for item in result["items"] if item["title"] == "登录超时调整为 8 秒")
    assert hit["project_id"] == "p1"
    assert hit["source_refs"][0]["kind"] == "conversation_message"


def test_scope_filter_excludes_other_project_before_topk(store, index):
    _seed(store)
    narrowed = index.search("登录", scope=MemoryScope(project_ids=frozenset({"p1"}), include_global=False))
    assert {item["project_id"] for item in narrowed["items"]} <= {"p1"}
    everything = index.search("登录", scope=MemoryScope(all_projects=True))
    assert "p2" in {item["project_id"] for item in everything["items"]}


def test_kind_and_time_filters(store, index, scope):
    _seed(store)
    only_discussion = index.search("讨论", scope=scope, kind="discussion")
    assert only_discussion["items"]
    assert {item["kind"] for item in only_discussion["items"]} == {"discussion"}
    none_in_window = index.search("登录", scope=scope, time_from=1_800_000_000.0)
    assert none_in_window["items"] == []
    with pytest.raises(ValueError):
        index.search("登录", scope=scope, limit=0)


def test_superseded_events_are_not_returned(tmp_path, store, index, scope):
    locator = {"conversation_id": "c1", "message_id": "m-supersede"}
    first_source = _source("我们把登录超时从 30 秒改成 8 秒", project_id="p1", locator=locator)
    first = store.ingest(first_source, [_draft("a", "旧结论登录超时 8 秒", "旧结论。")],
                         extractor_version="test-v1")
    second = store.ingest(_source("我们把登录超时从 30 秒改成 6 秒", project_id="p1", locator=locator),
                          [_draft("a", "新结论登录超时 6 秒", "新结论：改为 6 秒。")],
                          extractor_version="test-v1",
                          expected_head=store.head("conversation_message", first_source.source_id))
    assert second["state"] == "saved"
    old_event_id = first["event_ids"][0]
    old_event = store.get(old_event_id, scope=scope)
    assert old_event is None or old_event["status"] == "superseded"
    titles = [item["title"] for item in index.search("登录超时", scope=scope)["items"]]
    assert "新结论登录超时 6 秒" in titles
    assert "旧结论登录超时 8 秒" not in titles


def test_vector_projection_sync_and_rebuild(store, index, scope):
    _seed(store)
    synced = index.sync()
    assert synced["state"] == "ready"
    assert synced["indexed"] == 4
    assert index.status()["rows"] == 4
    again = index.sync()
    assert again["indexed"] == 0
    rebuilt = index.rebuild()
    assert rebuilt["state"] == "ready" and rebuilt["indexed"] == 4


def test_vector_search_returns_candidates_inside_scope(store, index):
    _seed(store)
    index.sync()
    result = index.search("登录超时", scope=MemoryScope(project_ids=frozenset({"p1"}), include_global=False))
    assert result["items"]
    assert {item["project_id"] for item in result["items"]} == {"p1"}


def test_index_failure_degrades_to_keyword(tmp_path, store, scope):
    def boom(_texts):
        raise RuntimeError("embedding unavailable")

    broken = EventMemoryIndex(tmp_path, store=store, embedder=boom)
    _seed(store)
    synced = broken.sync()
    assert synced["state"] == "degraded"
    result = broken.search("登录超时", scope=scope)
    assert result["items"], "索引失败时仍应返回关键词结果"
    assert result["degraded"] is True


def _write_conversation(root, *, conversation_id="c1", project_id="p1",
                        message_id="m1", content="原始一句话"):
    base = root / "conversations"
    base.mkdir(parents=True, exist_ok=True)
    entry = {"id": conversation_id, "title": "示例会话", "updatedAt": 1_700_000_100_000}
    if project_id:
        entry["projectBinding"] = {"projectId": project_id}
    (base / "_index.json").write_text(json.dumps([entry]), encoding="utf-8")
    (base / f"{conversation_id}.json").write_text(json.dumps([{
        "messageId": message_id, "role": "user", "content": content, "createdAt": 1_700_000_100_000,
    }], ensure_ascii=False), encoding="utf-8")


def test_run_once_syncs_new_events_into_index(tmp_path):
    import asyncio

    from tlb_agent.memory.event_capture import CaptureService
    from tlb_agent.memory.event_queue import CaptureQueue, memory_db_path

    store = EventMemoryStore(tmp_path)
    index = EventMemoryIndex(tmp_path, store=store, embedder=lambda texts: [_bag(t) for t in texts])
    service = CaptureService(tmp_path, store=store, queue=CaptureQueue(db_path=memory_db_path(tmp_path)),
                             scanners=[], index=index)
    _ingest(store, "决定统一用 8 秒超时", [_draft("a", "统一 8 秒超时", "统一超时为 8 秒。")], project_id="p1")
    result = asyncio.run(service.run_once())
    assert result["index"]["state"] == "ready"
    assert index.status()["rows"] == 1
    hits = index.search("超时", scope=MemoryScope(all_projects=True))["items"]
    assert [item["title"] for item in hits] == ["统一 8 秒超时"]


def test_run_once_keeps_events_when_index_fails(tmp_path):
    import asyncio

    from tlb_agent.memory.event_capture import CaptureService
    from tlb_agent.memory.event_queue import CaptureQueue, memory_db_path

    def boom(_texts):
        raise RuntimeError("no embedding backend")

    store = EventMemoryStore(tmp_path)
    index = EventMemoryIndex(tmp_path, store=store, embedder=boom)
    service = CaptureService(tmp_path, store=store, queue=CaptureQueue(db_path=memory_db_path(tmp_path)),
                             scanners=[], index=index)
    _ingest(store, "决定统一用 8 秒超时", [_draft("a", "统一 8 秒超时", "统一超时为 8 秒。")], project_id="p1")
    result = asyncio.run(service.run_once())
    assert result["index"]["state"] == "degraded"
    assert store.list(scope=MemoryScope(all_projects=True))["items"], "索引失败不得影响已入库事件"
    assert index.search("超时", scope=MemoryScope(all_projects=True))["items"]


def test_read_source_matches_and_reports_changes(tmp_path, store, scope):
    from tlb_agent.memory.event_sources import MemorySourceReader

    _write_conversation(tmp_path)
    source = MemorySourceReader(tmp_path).conversation("c1", "m1")
    result = store.ingest(source, [_draft("a", "原始结论", "摘自原始一句话。")], extractor_version="test-v1")
    event_id = result["event_ids"][0]
    read = store.read_source(event_id, scope=scope)
    assert read["state"] == "ready"
    assert read["text"] == "原始一句话"

    # 来源被改写后，抽取结果不得再冒充原文
    _write_conversation(tmp_path, content="原始一句话（已改写）")
    changed = store.read_source(event_id, scope=scope)
    assert changed["state"] == "source_changed"

    index = EventMemoryIndex(tmp_path, store=store, embedder=lambda texts: [_bag(t) for t in texts])
    from tlb_agent.tools import memory_events as tool_module

    monkey = tool_module.host_client.get_conversation_project_scope
    tool_module.host_client.get_conversation_project_scope = lambda _sid: {"projectId": "p1"}
    original_get = EventMemoryIndex.get
    EventMemoryIndex.get = classmethod(lambda cls, *a, **k: index)
    try:
        tools = {tool.name: tool for tool in tool_module.build_memory_event_tools("session-1")}
        out = tools["search_memory_events"].invoke({"query": "原始一句话"})
        assert "原始结论" in out and "历史记忆" in out
        detail = tools["read_memory_event"].invoke({"event_id": event_id})
        assert "原始结论" in detail
        source_text = tools["read_memory_source"].invoke({"event_id": event_id})
        assert "已被修改" in source_text, "来源改写后必须如实报告过期，而不是返回旧原文"
        assert tools["search_memory_events"].invoke({"query": "x", "kind": "nope"}).startswith("kind 取值无效")
    finally:
        tool_module.host_client.get_conversation_project_scope = monkey
        EventMemoryIndex.get = original_get


def test_tool_scope_rejects_other_project(tmp_path, store):
    _seed(store)
    index = EventMemoryIndex(tmp_path, store=store, embedder=lambda texts: [_bag(t) for t in texts])
    from tlb_agent.tools import memory_events as tool_module

    original_get = EventMemoryIndex.get
    monkey = tool_module.host_client.get_conversation_project_scope
    EventMemoryIndex.get = classmethod(lambda cls, *a, **k: index)
    tool_module.host_client.get_conversation_project_scope = lambda _sid: {"projectId": "p1"}
    try:
        tools = {tool.name: tool for tool in tool_module.build_memory_event_tools("session-1")}
        out = tools["search_memory_events"].invoke({"query": "登录"})
        assert "外部项目登录方案" not in out
        global_hit = tools["search_memory_events"].invoke({"query": "提交信息"})
        assert "通用提交约定" in global_hit
    finally:
        tool_module.host_client.get_conversation_project_scope = monkey
        EventMemoryIndex.get = original_get
