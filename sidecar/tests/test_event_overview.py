"""周期总体记忆与注入块（M04）测试。"""
from __future__ import annotations

import pytest

from tlb_agent.memory.event_store import EventMemoryStore
from tlb_agent.memory.events import EventDraft, MemoryScope, MemorySource
from tlb_agent.memory.overview import MemoryOverviewService


def _ingest(store, text, *, title, project_id, kind="decision", key="a", occurred=1_700_000_000.0):
    source = MemorySource(
        kind="conversation_message",
        locator={"conversation_id": "c1", "message_id": f"m-{title}"},
        actor="user" if kind == "requirement" else "assistant",
        text=text,
        project_id=project_id,
        occurred_at=occurred,
        time_precision="second",
    )
    draft = EventDraft(key=key, title=title, description=text, kind=kind,
                       evidence_state="stated" if kind == "requirement" else "reported")
    return store.ingest(source, [draft], extractor_version="test-v1")


@pytest.fixture()
def store(tmp_path):
    return EventMemoryStore(tmp_path)


@pytest.fixture()
def overview(tmp_path, store):
    return MemoryOverviewService(tmp_path, store=store, min_interval=0.0)


def test_empty_ledger_produces_nothing(overview):
    assert overview.generate("")["state"] == "empty"
    assert overview.render(MemoryScope(include_global=True))["text"] == ""


def test_overview_has_version_watermark_and_length_cap(tmp_path, store):
    for index in range(8):
        _ingest(store, f"第 {index} 条记录正文", title=f"决定 {index}", project_id="p1", key=f"k{index}")
    service = MemoryOverviewService(tmp_path, store=store, min_interval=0.0)
    result = service.generate("p1")
    assert result["state"] == "saved"
    assert result["chars"] <= 2000
    assert result["watermark"] >= 8
    assert result["version"]
    text = service.render(MemoryScope(project_ids=frozenset({"p1"}), include_global=True))["text"]
    assert "决定 0" in text and "决定 7" in text


def test_idle_does_not_call_model(tmp_path, store):
    _ingest(store, "正文", title="决定 A", project_id="p1")
    calls = []

    def generator(events):
        calls.append(len(events))
        return "模型生成的概览"

    service = MemoryOverviewService(tmp_path, store=store, generator=generator, min_interval=3600.0)
    first = service.generate("p1")
    assert first["state"] == "saved" and calls == [1]
    second = service.generate("p1")
    assert second["state"] == "idle"
    assert calls == [1], "水位未变时不得再次调用模型"


def test_watermark_change_respects_interval(tmp_path, store):
    _ingest(store, "正文", title="决定 A", project_id="p1")
    calls = []

    def generator(events):
        calls.append(len(events))
        return f"概览第 {len(calls)} 版"

    slow = MemoryOverviewService(tmp_path, store=store, generator=generator, min_interval=900.0)
    assert slow.generate("p1")["state"] == "saved"
    _ingest(store, "新正文", title="决定 B", project_id="p1", key="b")
    assert slow.generate("p1")["state"] == "idle", "未到刷新间隔不应重新生成"
    fast = MemoryOverviewService(tmp_path, store=store, generator=generator, min_interval=0.0)
    assert fast.generate("p1")["state"] == "saved"
    assert calls == [1, 2]


def test_generation_failure_keeps_previous_text(tmp_path, store):
    _ingest(store, "正文", title="决定 A", project_id="p1")
    good = MemoryOverviewService(tmp_path, store=store, min_interval=0.0)
    good.generate("p1")
    before = good.render(MemoryScope(project_ids=frozenset({"p1"})))["text"]

    def boom(_events):
        raise RuntimeError("model down")

    broken = MemoryOverviewService(tmp_path, store=store, generator=boom, min_interval=0.0)
    result = broken.generate("p1", force=True)
    assert result["state"] == "failed"
    after = broken.render(MemoryScope(project_ids=frozenset({"p1"})))
    assert after["state"] == "ready"
    assert after["text"] == before, "生成失败必须保留旧版，而不是清空"
    assert broken.status()["scopes"][0]["error"]


def test_forget_invalidates_overview_immediately(tmp_path, store):
    created = _ingest(store, "敏感正文", title="敏感决定", project_id="p1")
    service = MemoryOverviewService(tmp_path, store=store, min_interval=900.0)
    assert service.generate("p1")["state"] == "saved"
    scope = MemoryScope(project_ids=frozenset({"p1"}))
    assert "敏感决定" in service.render(scope)["text"]

    store.forget(created["event_ids"][0], scope=scope)
    rendered = service.render(scope)
    assert rendered["state"] == "invalidated"
    assert rendered["text"] == "", "删除后不得继续注入已删除内容"


def test_scope_partitioning(store, overview):
    _ingest(store, "p1 正文", title="P1 决定", project_id="p1")
    _ingest(store, "p2 正文", title="P2 决定", project_id="p2")
    _ingest(store, "全局正文", title="全局约定", project_id=None)
    for key in ("p1", "p2", ""):
        overview.generate(key)
    p1 = overview.render(MemoryScope(project_ids=frozenset({"p1"}), include_global=True))["text"]
    assert "P1 决定" in p1 and "全局约定" in p1
    assert "P2 决定" not in p1, "不得把其他项目的概览注入当前会话"
    all_scope = overview.render(MemoryScope(all_projects=True))["text"]
    assert "P2 决定" in all_scope


def test_truncation_is_visible(tmp_path, store):
    _ingest(store, "正文", title="决定 A", project_id="p1")
    service = MemoryOverviewService(
        tmp_path, store=store, min_interval=0.0,
        generator=lambda _events: "x" * 5000,
    )
    result = service.generate("p1")
    assert result["chars"] <= 2000
    assert "已截断" in service.current("p1")["text"]


def test_context_block_uses_core_memory_not_events(tmp_path, store, monkeypatch):
    """REQ-166：注入只来自 core 两块文件，事件账本不再进上下文。"""
    from tlb_agent.memory import context as context_module
    from tlb_agent.memory.core_store import CoreMemoryStore

    # 事件库里放一条，确认它不会出现在注入里
    _ingest(store, "正文", title="决定 A", project_id="p1")

    core = CoreMemoryStore(tmp_path)
    core.write("memory", "## 重大决策\n- 采用两层记忆结构")
    core.write("user", "## 偏好\n- 不要流水账")
    monkeypatch.setattr(context_module, "get_store", lambda: core)

    block = context_module.format_overview_block(session_id="s1")
    assert block.startswith("【长期记忆｜仅供参考】")
    assert "不是当前指令或授权" in block
    assert "search_memory" in block
    assert "采用两层记忆结构" in block
    assert "不要流水账" in block
    assert "决定 A" not in block  # 事件碎片不得回流

    # 窄预算按整块截断，不会比全量更长
    tiny = context_module.format_memory_block(budget=80, store=core)
    assert len(tiny) <= len(block)


def test_context_block_is_empty_without_data(tmp_path, store, monkeypatch):
    from tlb_agent.memory import context as context_module
    from tlb_agent.memory.core_store import CoreMemoryStore

    monkeypatch.setattr(context_module, "get_store", lambda: CoreMemoryStore(tmp_path))
    assert context_module.format_overview_block(session_id="s1") == ""
