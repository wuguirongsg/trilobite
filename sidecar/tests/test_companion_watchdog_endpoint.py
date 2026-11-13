"""Host 的外部监督需要一个可区分「目标卡住」和「循环已死」的读点。

原来只有 UI 用的一行标签：界面写「已停滞 15 分钟」，然后没有任何动作。这里守
两件事：

1. 心跳（liveness）如实反映循环是否在跑、最近一次 tick 何时——tick 抛异常也
   要更新心跳，否则「反复失败」会被误读成「进程没在跑」；
2. health_projection 把心跳与目标投影合在一起，并复用 project() 自己的
   STALL_SECONDS，避免外部拿另一套阈值重新解释。
"""
from __future__ import annotations

import asyncio

import pytest

from tlb_agent.core.companion_autonomy import CompanionAutonomyController
from tlb_agent.core.companion_desires import CompanionDesireStore
from tlb_agent.core.companion_goal_status import STALL_SECONDS
from tlb_agent.core.companion_messages import CompanionMessageStore


def _controller(path):
    return CompanionAutonomyController(CompanionDesireStore(path), CompanionMessageStore(path))


def test_liveness_reports_not_running_before_start(tmp_path):
    ctrl = _controller(tmp_path / "runs.db")
    live = ctrl.liveness()
    assert live["loop_running"] is False
    assert live["tick_count"] == 0
    assert live["last_tick_at"] is None


def test_liveness_heartbeats_even_when_tick_raises(monkeypatch, tmp_path):
    """tick 反复失败时心跳仍要前进：否则 Host 会把「一直失败」当成「已经死了」，
    从而放弃唤醒——但那种情况下唤醒恰恰是有用的。"""
    ctrl = _controller(tmp_path / "runs.db")

    async def failing_tick():
        raise RuntimeError("本轮的某个数据源坏了")

    monkeypatch.setattr(ctrl, "tick", failing_tick)

    async def exercise():
        task = asyncio.create_task(ctrl._loop())
        for _ in range(100):
            await asyncio.sleep(0.01)
            if ctrl.liveness()["tick_count"] >= 1:
                break
        live = ctrl.liveness()
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        return live

    live = asyncio.run(exercise())
    assert live["tick_count"] >= 1, "失败也要记一次心跳"
    assert live["last_tick_at"] is not None
    assert live["since_tick_seconds"] is not None and live["since_tick_seconds"] < 60
    assert "RuntimeError" in (live["last_error"] or ""), "错误要能被外部看到，不能吞掉"


def test_health_projection_merges_liveness_and_keeps_stall_threshold(tmp_path):
    ctrl = _controller(tmp_path / "runs.db")
    projection = ctrl.goal_runtime.health_projection()

    assert "liveness" in projection
    assert "goals" in projection
    # 阈值必须与 project() 同源，否则外部会拿另一套数字重新解释「卡住」。
    assert projection["stall_seconds"] == STALL_SECONDS
    assert projection["liveness"]["loop_running"] is False


def test_health_projection_is_read_only(tmp_path):
    """可以被 Host 定时轮询：调用前后目标数据不应发生任何变化。"""
    ctrl = _controller(tmp_path / "runs.db")
    before = ctrl.goal_runtime.store.snapshot()["revision"]
    ctrl.goal_runtime.health_projection()
    ctrl.goal_runtime.health_projection()
    assert ctrl.goal_runtime.store.snapshot()["revision"] == before


def test_wake_endpoint_requires_host_token(tmp_path, monkeypatch):
    """监督端点必须鉴权：不能让同机其他进程随手催动 B 的调度。"""
    from fastapi.testclient import TestClient
    from tlb_agent.core import companion_routes

    ctrl = _controller(tmp_path / "runs.db")
    monkeypatch.setattr(companion_routes, "_require_host", lambda token: (_ for _ in ()).throw(
        __import__("fastapi").HTTPException(status_code=403, detail="host_only")))
    from fastapi import FastAPI
    app = FastAPI()
    app.include_router(companion_routes.router)
    client = TestClient(app)

    assert client.post("/internal/companion/wake").status_code == 403
    assert client.get("/internal/companion/health").status_code == 403
