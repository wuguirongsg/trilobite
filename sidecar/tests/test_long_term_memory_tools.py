"""长期记忆检索工具（REQ-168）。"""

import json

from tlb_agent.memory.core_store import CoreMemoryStore
from tlb_agent.tools import long_term_memory as ltm


def _tools(tmp_path, monkeypatch):
    store = CoreMemoryStore(tmp_path)
    monkeypatch.setattr(ltm, "get_store", lambda: store)
    # 强制关键词降级路径，不依赖本地嵌入模型
    monkeypatch.setattr(ltm, "_vectors", lambda docs: None)
    monkeypatch.setattr(ltm, "_query_vector", lambda query: None)
    search, read_day = ltm.build_long_term_memory_tools()
    return store, search, read_day


def test_empty_archive(tmp_path, monkeypatch):
    _store, search, _ = _tools(tmp_path, monkeypatch)
    result = json.loads(search.invoke({"query": "记忆"}))
    assert result["mode"] == "empty" and result["results"] == []


def test_keyword_search_hits_the_right_day(tmp_path, monkeypatch):
    store, search, _ = _tools(tmp_path, monkeypatch)
    store.write_day("2026-11-01", "# 2026-11-01\n\n## 踩过的坑\n- 采购尺寸表缺码")
    store.write_day("2026-11-02", "# 2026-11-02\n\n## 重大决策\n- 改用两层记忆")
    result = json.loads(search.invoke({"query": "采购尺寸表"}))
    assert result["mode"] == "keyword"
    assert result["results"][0]["day"] == "2026-11-01"


def test_read_day_and_error_paths(tmp_path, monkeypatch):
    store, _, read_day = _tools(tmp_path, monkeypatch)
    store.write_day("2026-11-02", "正文")
    ok = json.loads(read_day.invoke({"day": "2026-11-02"}))
    assert ok["ok"] is True and ok["text"] == "正文"
    missing = json.loads(read_day.invoke({"day": "2026-11-03"}))
    assert missing["error"] == "not_found"
    invalid = json.loads(read_day.invoke({"day": "2026-13-01"}))
    assert invalid["error"] == "invalid_day"
