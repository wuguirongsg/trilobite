"""core memory 存储与预算（REQ-165）。"""

import pytest

from tlb_agent.memory.core_store import (
    CORE_BUDGETS,
    CoreMemoryOverBudget,
    CoreMemoryStore,
    estimate_tokens,
)


def _store(tmp_path):
    return CoreMemoryStore(tmp_path)


def test_core_roundtrip(tmp_path):
    store = _store(tmp_path)
    assert store.read("memory")["text"] == ""
    result = store.write("memory", "## 决策\n- 用两层记忆")
    assert result["chars"] == len("## 决策\n- 用两层记忆")
    assert result["over_budget"] is False
    assert store.read("memory")["text"] == "## 决策\n- 用两层记忆"


def test_core_over_budget_raises_and_keeps_old_file(tmp_path):
    store = _store(tmp_path)
    store.write("user", "原内容")
    budget = CORE_BUDGETS["user"]
    with pytest.raises(CoreMemoryOverBudget) as exc:
        store.write("user", "x" * (budget + 1))
    assert exc.value.code == "core_memory_over_budget"
    assert exc.value.chars == budget + 1
    # 超限不落盘：旧内容仍在
    assert store.read("user")["text"] == "原内容"


def test_core_at_exact_budget_is_allowed(tmp_path):
    store = _store(tmp_path)
    budget = CORE_BUDGETS["memory"]
    assert store.write("memory", "y" * budget)["over_budget"] is False
    assert store.read("memory")["remaining"] == 0


def test_unknown_kind_rejected(tmp_path):
    with pytest.raises(ValueError):
        _store(tmp_path).path("whatever")


def test_daily_write_read_list(tmp_path):
    store = _store(tmp_path)
    assert store.read_day("2026-11-01") is None
    store.write_day("2026-11-01", "第一天")
    store.write_day("2026-11-02", "第二天")
    assert store.read_day("2026-11-01") == "第一天"
    assert store.list_days() == ["2026-11-02", "2026-11-01"]


def test_daily_same_day_rewrite_is_idempotent(tmp_path):
    store = _store(tmp_path)
    store.write_day("2026-11-02", "草稿")
    store.write_day("2026-11-02", "定稿")
    assert store.read_day("2026-11-02") == "定稿"
    assert store.list_days() == ["2026-11-02"]


def test_daily_rejects_bad_date(tmp_path):
    with pytest.raises(ValueError):
        _store(tmp_path).write_day("2026-13-40", "x")


def test_render_empty_returns_blank(tmp_path):
    assert _store(tmp_path).render() == ""


def test_render_prefers_user_block_and_respects_budget(tmp_path):
    store = _store(tmp_path)
    store.write("user", "## 偏好\n- 简短")
    store.write("memory", "## 决策\n" + "很长的历史" * 50)
    full = store.render()
    assert full.startswith("## 偏好")  # 偏好在前
    narrow = store.render(budget_chars=60)
    assert narrow.startswith("## 偏好")
    assert len(narrow) < len(full)


def test_estimate_tokens_counts_cjk_higher():
    assert estimate_tokens("") == 0
    assert estimate_tokens("abc") >= 1
    assert estimate_tokens("中文" * 100) > estimate_tokens("ab" * 100)
