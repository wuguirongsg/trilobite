"""P0 剩余三条的回归：云端超时、轮次墙钟上限、每轮成本口径。

这三条的共同前提是「出问题时能被看见」：请求不会永远挂着、一轮不会无限期占住
调度、每轮花了多少有数可查。测试因此盯行为，而不是盯常量本身。
"""
from __future__ import annotations

import asyncio
import json
import time

import pytest

from tlb_agent.core import chat_run_supervisor as sup
from tlb_agent.core.llm import (
    _CLOUD_REQUEST_TIMEOUT_SECONDS,
    _CLOUD_STREAM_CHUNK_TIMEOUT_SECONDS,
    _build_chat_model,
    _cloud_timeouts,
)


# --- 云端请求超时 ---------------------------------------------------------

def test_cloud_clients_get_a_request_deadline():
    """云端三家都必须有请求时限；本地分支早在 _openai_compatible_kwargs 里设过。"""
    for provider, model, base, field in [
        ("deepseek", "deepseek-chat", "https://api.deepseek.com", "request_timeout"),
        ("openai", "gpt-5", None, "request_timeout"),
        ("anthropic", "claude-sonnet-4-5", None, "default_request_timeout"),
    ]:
        client = _build_chat_model(provider, model, "key", base)
        assert field in type(client).model_fields, f"{provider} 缺少 {field}"
        assert getattr(client, field) == _CLOUD_REQUEST_TIMEOUT_SECONDS


def test_openai_style_clients_also_bound_stalled_streams():
    """总时限管不住「一直有输出但永不结束」的慢速流，必须另有 chunk 间隔上限。"""
    client = _build_chat_model("openai", "gpt-5", "key", None)
    assert client.stream_chunk_timeout == _CLOUD_STREAM_CHUNK_TIMEOUT_SECONDS


def test_timeout_fields_do_not_leak_into_model_kwargs():
    """每个 SDK 字段名不同；把三家字段一起传会以未知参数发给 provider。"""
    for client in ("anthropic", "gemini", "openai"):
        kwargs = _cloud_timeouts(client)
        leaked = [k for k in kwargs if k not in {"request_timeout", "default_request_timeout",
                                                 "timeout", "stream_chunk_timeout"}]
        assert not leaked

    built = _build_chat_model("anthropic", "claude-sonnet-4-5", "key", None)
    extra = getattr(built, "model_kwargs", {}) or {}
    assert not [k for k in extra if "timeout" in k], "超时字段不该进 model_kwargs"


def test_local_model_keeps_its_tighter_timeout():
    """本地是 120 秒 + 不重试；别被云端默认值悄悄放宽。"""
    client = _build_chat_model("ollama", "qwen3:8b", "", "http://localhost:11434/v1")
    assert client.request_timeout == 120
    assert client.max_retries == 0


# --- 每轮成本口径 ---------------------------------------------------------

def _store(tmp_path):
    return sup.ChatRunStore(tmp_path / "runs.db")


def _run(store, run_id="run-1", lane="companion_b"):
    store.create_run(sup.ChatRunRecord(
        run_id=run_id, conversation_id="companion:b:home", turn_id="b-goal:g:1:1",
        status="running", created_at=time.time(), lane_kind=lane, lane_id="x",
    ))


def _usage(store, run_id, *, source, total=None, phase="tool_selection"):
    """写一条 context_usage 事件，形态与 ContextUsageTracker 产出一致。"""
    current = {"input_tokens": 100, "output_tokens": None if source == "estimate" else 20,
               "total_tokens": None if source == "estimate" else 120, "source": source}
    event = {"type": "context_usage", "phase": phase, "current": current}
    if total is not None:
        event["run_total"] = total
    store.append_event(run_id, event)


def test_model_calls_counts_call_starts_not_finishes(tmp_path):
    """调用次数按 estimate 计：每次调用先 begin(estimate) 再 finish(exact)，两者成对出现。"""
    store = _store(tmp_path)
    _run(store)
    for _ in range(3):
        _usage(store, "run-1", source="estimate")
        _usage(store, "run-1", source="exact", total={"input_tokens": 300, "output_tokens": 60,
                                                      "total_tokens": 360})

    cost = store.record_cost("run-1")
    assert cost["model_calls"] == 3
    assert cost["input_tokens"] == 300
    assert cost["output_tokens"] == 60


def test_cost_uses_last_run_total_not_a_sum(tmp_path):
    """run_total 是累计值；累加它会把同一批 token 重复计数。"""
    store = _store(tmp_path)
    _run(store)
    _usage(store, "run-1", source="estimate")
    _usage(store, "run-1", source="exact",
           total={"input_tokens": 1000, "output_tokens": 100, "total_tokens": 1100})
    _usage(store, "run-1", source="estimate")
    _usage(store, "run-1", source="exact",
           total={"input_tokens": 5000, "output_tokens": 400, "total_tokens": 5400})

    cost = store.record_cost("run-1")
    assert cost["model_calls"] == 2
    assert cost["input_tokens"] == 5000, "应取末条累计值，而不是 1000+5000"


def test_cost_is_persisted_and_readable_from_the_record(tmp_path):
    """落库而不是现算：跨轮聚合要按列查询，不能每次都扫事件表。"""
    store = _store(tmp_path)
    _run(store)
    _usage(store, "run-1", source="estimate")
    _usage(store, "run-1", source="exact", total={
        "input_tokens": 777, "output_tokens": 88, "cache_read_tokens": 555})

    store.record_cost("run-1")
    record = store.get_run("run-1")
    assert record.model_calls == 1
    assert record.input_tokens == 777
    assert record.output_tokens == 88
    assert record.cache_read_tokens == 555


def test_run_without_model_calls_stays_unmeasured(tmp_path):
    """没有模型调用的轮次留 None，与「真的花了 0」区分开，否则平均值会被拉低。"""
    store = _store(tmp_path)
    _run(store)

    cost = store.record_cost("run-1")
    assert cost["model_calls"] == 0
    record = store.get_run("run-1")
    assert record.model_calls is None
    assert store.cost_summary(["run-1"])["measured_runs"] == 0


def test_cost_summary_aggregates_across_runs_and_ignores_unmeasured(tmp_path):
    store = _store(tmp_path)
    for run_id in ("run-1", "run-2", "run-3"):
        _run(store, run_id)
    for run_id in ("run-1", "run-2"):
        _usage(store, run_id, source="estimate")
        _usage(store, run_id, source="exact",
               total={"input_tokens": 100, "output_tokens": 10, "total_tokens": 110})
        store.record_cost(run_id)

    summary = store.cost_summary(["run-1", "run-2", "run-3"])
    assert summary["runs"] == 3
    assert summary["measured_runs"] == 2
    assert summary["model_calls"] == 2
    assert summary["input_tokens"] == 200


def test_cost_summary_tolerates_empty_input(tmp_path):
    assert _store(tmp_path).cost_summary([])["runs"] == 0


# --- 轮次墙钟上限 ---------------------------------------------------------

def test_wall_clock_only_covers_companion_lanes():
    """用户自己的对话不该因为跑得久而被打断。"""
    assert set(sup._WALL_CLOCK_LANES) == {"companion_a", "companion_b"}
    assert "chat" not in sup._WALL_CLOCK_LANES


@pytest.mark.parametrize("outcome", ["wall_clock", "user_cancel"])
def test_overrunning_and_cancelled_runs_are_distinguished(tmp_path, monkeypatch, outcome):
    """超时与用户取消必须分开记：前者要重试，后者不能自作主张恢复。

    仓库约定不依赖 pytest-asyncio，与 test_companion_loop.py 一致用 asyncio.run。
    """
    monkeypatch.setattr(sup, "_COMPANION_TURN_WALL_CLOCK_SECONDS",
                        0.05 if outcome == "wall_clock" else 30)
    supervisor = sup.ChatRunSupervisor(tmp_path / "runs.db")
    _run(supervisor._store, lane="companion_b")

    req = type("Req", (), {"run_id": "run-1", "session_id": "companion:b:home"})()

    async def scenario():
        started = asyncio.Event()

        async def runner(_req):
            started.set()
            await asyncio.sleep(30)
            yield {"type": "done"}

        task = asyncio.create_task(supervisor._run(req, _Admission(), runner))
        supervisor._tasks["run-1"] = task
        await asyncio.wait_for(started.wait(), timeout=5)
        if outcome == "user_cancel":
            await supervisor.cancel("run-1")
        await asyncio.wait_for(asyncio.shield(task), timeout=5)

    asyncio.run(scenario())
    record = supervisor.get_run("run-1")

    if outcome == "wall_clock":
        assert req._wall_clock_exceeded is True
        assert record.status == "failed", "超时应记为 failed 以进入退避重试"
        assert "墙钟上限" in (record.error or "")
    else:
        assert getattr(req, "_wall_clock_exceeded", False) is False
        assert record.status == "cancelled"


class _Admission:
    status = "running"
    position = 0


def test_goal_cost_reaches_the_read_model(tmp_path, monkeypatch):
    """桌面端读的是 goal_state；成本必须出现在那里，而不只是投影函数里。"""
    from types import SimpleNamespace

    from tlb_agent.core import companion_routes
    from tlb_agent.core.companion_goals import CompanionGoalStore

    path = tmp_path / "state.db"
    CompanionGoalStore(path).save_user(
        statement="交付报告", success_signal="证据可回查", start_enabled=True)
    monkeypatch.setattr(
        companion_routes, "get_companion_desire_store",
        lambda: SimpleNamespace(db_path=path, state=lambda: {"enabled": True}),
    )

    state = companion_routes.goal_state()

    assert state["cost"] is not None
    assert "model_calls" in state["cost"]
    for goal in state["goal_agenda"]["goals"]:
        assert "cost" in goal, "每个目标都要能被单独度量，否则无法定位是哪个目标在烧钱"
