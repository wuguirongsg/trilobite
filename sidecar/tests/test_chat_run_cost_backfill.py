"""历史成本回填：让成本在时间轴上连续，但不能造出精确的假数据。

背景：record_cost 在 2026-11-13 22:29 才接入 run 收尾，此前每一轮都没有成本列。
若直接上界面，会把「没记账」显示成「没花钱」——看起来做完了，实际是错的。

回填的边界比「尽量多补」更重要：模型调用次数是能按既有口径复算的，补；
复算不出来的（有 token 输出却缺 context_usage 事件），保持 NULL 才诚实。
"""
from __future__ import annotations

import time

import pytest

from tlb_agent.core import chat_run_supervisor as sup


def _store(tmp_path):
    return sup.ChatRunStore(tmp_path / "runs.db")


def _run(store, run_id, *, lane="companion_b"):
    store.create_run(sup.ChatRunRecord(
        run_id=run_id, conversation_id="companion:b:home", turn_id=f"b:{run_id}:1",
        status="completed", created_at=time.time(), finished_at=time.time(),
        lane_kind=lane, lane_id="x",
    ))


def _usage(store, run_id, *, source, total=None):
    current = {"input_tokens": 100, "output_tokens": None if source == "estimate" else 20,
               "total_tokens": None if source == "estimate" else 120, "source": source}
    event = {"type": "context_usage", "phase": "tool_selection", "current": current}
    if total is not None:
        event["run_total"] = total
    store.append_event(run_id, event)


def _legend_run(store, run_id, *, calls, input_tokens, output_tokens):
    """造一个「调用 calls 次、末条累计如给定」的完整 run。"""
    _run(store, run_id)
    for i in range(calls):
        _usage(store, run_id, source="estimate")
        _usage(store, run_id, source="exact", total={
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "total_tokens": input_tokens + output_tokens,
        })


def test_backfill_fills_runs_that_have_usage_events(tmp_path):
    store = _store(tmp_path)
    _legend_run(store, "old-1", calls=3, input_tokens=900, output_tokens=120)
    _legend_run(store, "old-2", calls=1, input_tokens=250, output_tokens=30)

    assert store.get_run("old-1").model_calls is None, "前提：回填前是未结算状态"

    result = store.backfill_cost()

    assert result["filled"] == 2
    assert result["model_calls"] == 4
    assert store.get_run("old-1").model_calls == 3
    assert store.get_run("old-1").input_tokens == 900
    assert store.get_run("old-2").model_calls == 1


def test_previews_and_missing_provider_usage_do_not_add_phantom_calls(tmp_path):
    from langchain_core.messages import AIMessage, HumanMessage
    from tlb_agent.core.context_usage import ContextUsageTracker
    store = _store(tmp_path)
    _run(store, "compacted")
    tracker = ContextUsageTracker(1048576)
    store.append_event("compacted", tracker.preview([HumanMessage(content="raw history")]))
    aux = tracker.record_auxiliary({"input_tokens": 500, "output_tokens": 60, "source": "exact"})
    store.append_event("compacted", aux)
    assert aux["preserve_current"]
    store.append_event("compacted", tracker.begin("tool_selection", [HumanMessage(content="compacted")]))
    # Provider returns no usage; finish and final are still estimates, not new calls.
    store.append_event("compacted", tracker.finish("tool_selection", AIMessage(content="ok")))
    store.append_event("compacted", tracker.final())
    cost = store.record_cost("compacted")
    assert cost["model_calls"] == 2
    assert cost["input_tokens"] == tracker.final()["run_total"]["input_tokens"]
    assert cost["output_tokens"] == 60


def test_legacy_preparation_event_is_not_miscounted_as_an_invocation(tmp_path):
    store = _store(tmp_path)
    _run(store, "preview-only")
    store.append_event("preview-only", {"type": "context_usage", "phase": "context_preparation",
        "current": {"source": "estimate", "input_tokens": 150000}, "run_total": {"input_tokens": 0}})
    assert store.record_cost("preview-only")["model_calls"] == 0


def test_completed_call_is_accounted_even_if_run_stops_before_final_event(tmp_path):
    from langchain_core.messages import AIMessage, HumanMessage
    from tlb_agent.core.context_usage import ContextUsageTracker
    store = _store(tmp_path)
    _run(store, "stopped-after-result")
    tracker = ContextUsageTracker(128000)
    store.append_event("stopped-after-result", tracker.begin("tool_selection", [HumanMessage(content="question")]))
    store.append_event("stopped-after-result", tracker.finish("tool_selection", AIMessage(content="ok", usage_metadata={
        "input_tokens": 100, "output_tokens": 20, "total_tokens": 120})))
    assert store.record_cost("stopped-after-result")["input_tokens"] == 100
    assert store.record_cost("stopped-after-result")["output_tokens"] == 20


def test_backfill_matches_record_cost_exactly(tmp_path):
    """回填必须与实时记账同一口径，否则历史与新数据在图上接不上。"""
    store = _store(tmp_path)
    _legend_run(store, "live", calls=2, input_tokens=400, output_tokens=50)
    _legend_run(store, "replayed", calls=2, input_tokens=400, output_tokens=50)

    live = store.record_cost("live")
    store.backfill_cost()

    replayed = store.get_run("replayed")
    assert live["model_calls"] == replayed.model_calls
    assert live["input_tokens"] == replayed.input_tokens
    assert live["output_tokens"] == replayed.output_tokens


def test_backfill_is_idempotent(tmp_path):
    store = _store(tmp_path)
    _legend_run(store, "old-1", calls=2, input_tokens=300, output_tokens=40)

    first = store.backfill_cost()
    second = store.backfill_cost()

    assert first["filled"] == 1
    assert second["filled"] == 0, "已补过的 run 不该被重复计入"
    assert second["candidates"] == 0
    assert store.get_run("old-1").input_tokens == 300, "重复执行不能改已有值"


def test_backfill_leaves_runs_without_usage_events_unknown(tmp_path):
    """缺 context_usage 事件的 run 复算不出成本，必须保持 NULL。

    这类 run 里既有「一次都没调用模型」的（在进入循环前就结束了），也有
    「有 token 输出但没留 usage」的。今天无法区分，写 0 会变成精确的错误。
    """
    store = _store(tmp_path)
    _legend_run(store, "measurable", calls=1, input_tokens=100, output_tokens=10)
    _run(store, "unmeasurable")
    store.append_event("unmeasurable", {"type": "token", "content": "我已经列出了可选项目。"})

    result = store.backfill_cost()

    assert result["filled"] == 1
    assert store.get_run("unmeasurable").model_calls is None
    # 关键：NULL 不计入 measured_runs，平均值不会被假的 0 拉低。
    summary = store.cost_summary(["unmeasurable"])
    assert summary["measured_runs"] == 0
    assert summary["model_calls"] == 0


def test_backfill_does_not_touch_already_settled_runs(tmp_path):
    store = _store(tmp_path)
    _legend_run(store, "settled", calls=2, input_tokens=500, output_tokens=60)
    store.record_cost("settled")
    # 再追加事件让「重算值」与已存值不同；回填不该覆盖它。
    _usage(store, "settled", source="estimate")
    _usage(store, "settled", source="exact", total={"input_tokens": 9999, "output_tokens": 999})

    store.backfill_cost()

    assert store.get_run("settled").input_tokens == 500, "已结算的 run 不该被回填改写"


def test_backfill_makes_goal_cost_continuous(tmp_path):
    """回填的直接目的：按目标汇总成本时，历史轮次不再被当成零花费。"""
    store = _store(tmp_path)
    for i in range(3):
        _legend_run(store, f"g1-{i}", calls=2, input_tokens=200, output_tokens=25)

    before = store.cost_summary(["g1-0", "g1-1", "g1-2"])
    assert before["measured_runs"] == 0

    store.backfill_cost()

    after = store.cost_summary(["g1-0", "g1-1", "g1-2"])
    assert after["measured_runs"] == 3
    assert after["model_calls"] == 6
    assert after["input_tokens"] == 600


def test_backfill_limit_bounds_a_single_pass(tmp_path):
    """limit 让回填可以分次做，避免一次性长时间占住写锁。"""
    store = _store(tmp_path)
    for i in range(5):
        _legend_run(store, f"r{i}", calls=1, input_tokens=100, output_tokens=10)

    first = store.backfill_cost(limit=2)
    assert first["candidates"] == 2
    assert first["filled"] == 2

    rest = store.backfill_cost()
    assert rest["candidates"] == 3
    assert rest["filled"] == 3
