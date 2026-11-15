"""长期记忆检索与写入工具（REQ-168 / REQ-247 / REQ-248）。"""

import json

from tlb_agent.memory.core_store import CORE_BUDGETS, CoreMemoryStore
from tlb_agent.tools import long_term_memory as ltm


def _tools(tmp_path, monkeypatch):
    store = CoreMemoryStore(tmp_path)
    monkeypatch.setattr(ltm, "get_store", lambda: store)
    # 强制关键词降级路径，不依赖本地嵌入模型
    monkeypatch.setattr(ltm, "_vectors", lambda chunks: None)
    monkeypatch.setattr(ltm, "_query_vector", lambda query: None)
    search, read_day, write_memory = ltm.build_long_term_memory_tools()
    return store, search, read_day, write_memory


def test_empty_archive(tmp_path, monkeypatch):
    _store, search, _, _ = _tools(tmp_path, monkeypatch)
    result = json.loads(search.invoke({"query": "记忆"}))
    assert result["mode"] == "empty" and result["results"] == []


def test_keyword_search_hits_the_right_day(tmp_path, monkeypatch):
    store, search, _, _ = _tools(tmp_path, monkeypatch)
    store.write_day("2026-11-01", "# 2026-11-01\n\n## 踩过的坑\n- 采购尺寸表缺码")
    store.write_day("2026-11-02", "# 2026-11-02\n\n## 重大决策\n- 改用两层记忆")
    result = json.loads(search.invoke({"query": "采购尺寸表"}))
    assert result["mode"] == "keyword"
    assert result["results"][0]["day"] == "2026-11-01"
    assert result["results"][0]["section"] == "踩过的坑"


def test_long_day_tail_is_retrievable(tmp_path, monkeypatch):
    """一天日记超过单次嵌入窗口时，后半段也必须能命中（REQ-247）。"""
    store, search, _, _ = _tools(tmp_path, monkeypatch)
    filler = "## 经验\n" + "\n".join(
        f"- 填充条目第 {index} 条，用来把后面的小节推出前 2000 字符之外" for index in range(120)
    )
    tail = "## 客观事实\n- 部署机碳纤维支架的采购口径是每套二十七元\n"
    body = f"# 2026-11-13\n\n{filler}\n\n{tail}"
    assert len(body) > 2500
    store.write_day("2026-11-13", body)
    result = json.loads(search.invoke({"query": "碳纤维支架"}))
    assert result["results"][0]["day"] == "2026-11-13"
    assert result["results"][0]["section"] == "客观事实"
    assert "碳纤维" in result["results"][0]["snippet"]


def test_search_keeps_one_hit_per_day(tmp_path, monkeypatch):
    store, search, _, _ = _tools(tmp_path, monkeypatch)
    store.write_day(
        "2026-11-05",
        "# 2026-11-05\n\n## 经验\n- 采购尺寸表要核码\n\n## 踩过的坑\n- 采购尺寸表又缺码",
    )
    result = json.loads(search.invoke({"query": "采购尺寸表"}))
    assert len(result["results"]) == 1
    assert result["results"][0]["day"] == "2026-11-05"


def test_read_day_and_error_paths(tmp_path, monkeypatch):
    store, _, read_day, _ = _tools(tmp_path, monkeypatch)
    store.write_day("2026-11-02", "正文")
    ok = json.loads(read_day.invoke({"day": "2026-11-02"}))
    assert ok["ok"] is True and ok["text"] == "正文"
    missing = json.loads(read_day.invoke({"day": "2026-11-03"}))
    assert missing["error"] == "not_found"
    invalid = json.loads(read_day.invoke({"day": "2026-13-01"}))
    assert invalid["error"] == "invalid_day"


def test_write_memory_append_replace_remove(tmp_path, monkeypatch):
    store, _, _, write_memory = _tools(tmp_path, monkeypatch)
    first = json.loads(write_memory.invoke({"text": "记忆一", "op": "append"}))
    assert first["ok"] is True and "- 记忆一" in first["text"]
    second = json.loads(write_memory.invoke({"text": "记忆二", "op": "append"}))
    assert "记忆二" in second["text"]

    duplicate = json.loads(write_memory.invoke({"text": "记忆一", "op": "append"}))
    assert duplicate["ok"] is True and duplicate["duplicated"] is True

    replaced = json.loads(
        write_memory.invoke({"op": "replace", "old": "记忆一", "text": "记忆一改"})
    )
    assert "记忆一改" in replaced["text"]
    assert "- 记忆一\n" not in replaced["text"] + "\n"

    removed = json.loads(write_memory.invoke({"op": "remove", "old": "记忆二"}))
    assert "记忆二" not in removed["text"]
    assert "记忆一改" in store.read("memory")["text"]


def test_write_memory_rejects_over_budget(tmp_path, monkeypatch):
    store, _, _, write_memory = _tools(tmp_path, monkeypatch)
    near_full = CORE_BUDGETS["memory"] - 10
    store.write("memory", "x" * near_full)
    result = json.loads(
        write_memory.invoke({"text": "这一条会把预算撑爆", "op": "append"})
    )
    assert result["ok"] is False
    assert result["code"] == "core_memory_over_budget"
    assert result["text"].startswith("x")
    assert store.read("memory")["chars"] == near_full


def test_write_memory_rejects_missing_old(tmp_path, monkeypatch):
    store, _, _, write_memory = _tools(tmp_path, monkeypatch)
    store.write("user", "- 喜欢简洁")
    result = json.loads(write_memory.invoke({"op": "remove", "old": "不存在的条目"}))
    assert result["ok"] is False and result["error"] == "old_not_found"
    assert store.read("user")["text"] == "- 喜欢简洁"
