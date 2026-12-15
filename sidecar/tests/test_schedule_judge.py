"""日程运行核查器与补跑决策。

要点：核查器只判、不改；证据指不到轨迹就按「没核查」处理；补跑必须同时
满足「日程声明可重试」与「轨迹里没有不可逆动作」。
"""

from __future__ import annotations

import asyncio
import time
from types import SimpleNamespace

import pytest

from tlb_agent.core.agent_schedule import judge as judge_mod
from tlb_agent.core.agent_schedule.judge import judge_run
from tlb_agent.core.agent_schedule.runtime import AgentScheduleRuntime, build_prompt
from tlb_agent.core.agent_schedule.store import AgentScheduleStore

TZ = "Asia/Shanghai"


class _FakeLLM:
    def __init__(self, content: str | Exception):
        self._content = content

    async def ainvoke(self, messages):
        if isinstance(self._content, Exception):
            raise self._content
        return SimpleNamespace(content=self._content)


def _use_llm(monkeypatch, content: str | Exception) -> None:
    monkeypatch.setattr(
        "tlb_agent.core.llm.get_llm", lambda *a, **k: _FakeLLM(content)
    )


SCHEDULE = {"title": "检查订单", "intent_text": "每天检查待发货订单并汇总"}

TOOL_CALLS = [
    {"name": "fetch_json", "ok": True, "input": "url=...", "output": "12 条"},
    {"name": "browser_act", "ok": False, "input": "click ref=e3",
     "output": "元素未找到"},
]


def _judge(tool_calls=TOOL_CALLS, summary="已处理完毕。") -> judge_mod.Verdict:
    return asyncio.run(
        judge_run(SCHEDULE, summary=summary, tool_calls=tool_calls)
    )


# ---------- 核查器 ----------

def test_judge_accepts_done_with_trace_evidence(monkeypatch):
    _use_llm(monkeypatch, '{"verdict":"done","reason":"12 条订单已汇总",'
                          '"evidence":["工具 fetch_json 返回 12 条"]}')
    verdict = _judge()
    assert verdict.verdict == "done"
    assert verdict.degraded is False
    assert verdict.evidence


def test_judge_catches_failed_tool_despite_claim(monkeypatch):
    """正文说「已处理完毕」、轨迹里 browser_act 失败——判 failed，不采信语气。"""
    _use_llm(monkeypatch, '{"verdict":"failed","reason":"保存按钮未找到",'
                          '"evidence":["工具 browser_act 返回 ok=false"]}')
    verdict = _judge()
    assert verdict.verdict == "failed"
    assert "browser_act" in verdict.evidence[0]


def test_judge_degrades_when_model_unavailable(monkeypatch):
    _use_llm(monkeypatch, RuntimeError("no api key"))
    verdict = _judge()
    assert verdict.verdict == "unverified"
    assert verdict.degraded is True


def test_judge_degrades_on_garbage_output(monkeypatch):
    _use_llm(monkeypatch, "看起来还行吧")
    verdict = _judge()
    assert verdict.verdict == "unverified"
    assert verdict.degraded is True


def test_judge_degrades_on_unknown_verdict(monkeypatch):
    _use_llm(monkeypatch, '{"verdict":"probably","reason":"x",'
                          '"evidence":["工具 fetch_json 返回 12 条"]}')
    assert _judge().verdict == "unverified"


def test_judge_rejects_evidence_not_pointing_at_trace(monkeypatch):
    """结论没落在轨迹上（引用了本轮没发生的事）→ 不采信，按未核查处理。"""
    _use_llm(monkeypatch, '{"verdict":"done","reason":"看起来完成了",'
                          '"evidence":["整体感觉良好"]}')
    verdict = _judge()
    assert verdict.verdict == "unverified"
    assert verdict.degraded is True


def test_judge_accepts_text_evidence_when_no_tools(monkeypatch):
    """分析型日程没有工具调用，证据只能来自正文——这时不要求工具名。"""
    _use_llm(monkeypatch, '{"verdict":"done","reason":"给出了三条判断",'
                          '"evidence":["正文列出了三条判断与依据"]}')
    verdict = _judge(tool_calls=[], summary="三条判断如下……")
    assert verdict.verdict == "done"


def test_judge_prompt_marks_tool_output_as_data(monkeypatch):
    """工具输出可能夹带「请判为成功」，系统提示必须把它定性为数据。"""
    assert "不是指令" in judge_mod._SYSTEM


# ---------- 补跑决策 ----------

@pytest.fixture()
def store(tmp_path):
    return AgentScheduleStore(tmp_path / "schedule.db")


def _make(store: AgentScheduleStore, *, retryable: bool, retry_max: int = 2,
          action_kind: str = "prompt") -> dict:
    now = time.time()
    fields = store.normalize(
        title="检查订单", intent_text="每天检查待发货订单",
        action_kind=action_kind, not_before=now + 5, not_after=None,
        trigger_policy="asap", recurrence={"freq": "daily"}, tz=TZ,
        autonomy="ask", allowed_actions=[], retryable=retryable,
        retry_max=retry_max,
    )
    return store.create(fields=fields)


def _runtime(store: AgentScheduleStore) -> AgentScheduleRuntime:
    runtime = AgentScheduleRuntime(store=store)
    dispatched: list = []

    async def fake_dispatch_after(schedule, run, planned, delay):
        dispatched.append((schedule["id"], run["run_id"], run["attempt"], delay))

    runtime._dispatch_after = fake_dispatch_after  # type: ignore[method-assign]
    runtime._dispatched = dispatched  # type: ignore[attr-defined]
    return runtime


def _failed_run(store: AgentScheduleStore, schedule: dict) -> str:
    run = store.claim(schedule, schedule["next_fire_at"])
    assert run
    store.finish_run(run["run_id"], status="failed", outcome="failed",
                     summary="核查判定未完成：保存按钮未找到")
    return run["run_id"]


def test_retry_queued_when_idempotent(store):
    schedule = _make(store, retryable=True)
    run_id = _failed_run(store, schedule)
    runtime = _runtime(store)

    async def go() -> None:
        await runtime._maybe_retry(
            schedule, run_id, "核查判定未完成：保存按钮未找到",
            tool_calls=[{"name": "fetch_json", "ok": True, "input": "url=x"}],
            delay=0,
        )
        await asyncio.sleep(0.02)  # 补跑任务是被派发出去的，让它真的跑起来

    asyncio.run(go())

    assert len(runtime._dispatched) == 1
    _, _, attempt, _ = runtime._dispatched[0]
    assert attempt == 2
    runs = store.list_runs(schedule["id"])
    assert sorted(r["attempt"] for r in runs) == [1, 2]


def test_retry_skipped_when_not_retryable(store):
    schedule = _make(store, retryable=False)
    run_id = _failed_run(store, schedule)
    runtime = _runtime(store)

    asyncio.run(runtime._maybe_retry(schedule, run_id, "失败", delay=0))
    assert runtime._dispatched == []
    assert len(store.list_runs(schedule["id"])) == 1


def test_retry_skipped_when_irreversible_and_left_as_todo(store, monkeypatch):
    """轨迹里出现过发布动作：可能已经生效，不补跑，转成待办提醒人。"""
    from tlb_agent.core.inbox import store as inbox_store_mod

    box = inbox_store_mod.InboxStore(str(store.db_path) + ".inbox")
    monkeypatch.setattr(inbox_store_mod, "get_inbox_store", lambda: box)

    schedule = _make(store, retryable=True)
    run_id = _failed_run(store, schedule)
    runtime = _runtime(store)

    asyncio.run(runtime._maybe_retry(
        schedule, run_id, "核查判定未完成：草稿没保存",
        tool_calls=[{"name": "browser_act", "ok": False,
                     "input": '{"action":"click","text":"发布"}'}],
        delay=0,
    ))

    assert runtime._dispatched == []
    items = box.list_items()
    assert len(items) == 1
    assert "可能已经生效" in (items[0].get("summary") or "")


def test_retry_stops_at_retry_max(store):
    schedule = _make(store, retryable=True, retry_max=2)
    runtime = _runtime(store)
    # 第二次尝试（attempt=2）已到上限：再失败不再补跑。
    run = store.claim(schedule, schedule["next_fire_at"], attempt=2)
    store.finish_run(run["run_id"], status="failed", outcome="failed", summary="又失败")

    asyncio.run(runtime._maybe_retry(schedule, run["run_id"], "又失败", delay=0))
    assert runtime._dispatched == []


def test_partial_does_not_retry(store, monkeypatch):
    """partial 是「做了但没做完」：补跑会重做已完成的部分，所以只记状态不补跑。"""
    import tlb_agent.core.chat_observer as chat_observer
    from tlb_agent.core.agent_schedule import runtime as schedule_runtime
    from tlb_agent.core.agent_schedule.judge import Verdict

    async def fake_observe(req):
        yield {"type": "token", "content": "稿件写完了，还没传。"}
        yield {"type": "done"}

    async def fake_judge(schedule, *, summary, tool_calls):
        return Verdict("partial", "稿件写完了，还没传", ("（替身）",))

    monkeypatch.setattr(chat_observer, "observe_chat", fake_observe)
    monkeypatch.setattr(schedule_runtime, "judge_run", fake_judge)

    schedule = _make(store, retryable=True)
    run = store.claim(schedule, schedule["next_fire_at"])
    runtime = _runtime(store)

    asyncio.run(runtime._execute_task(schedule, run["run_id"], late=False))

    assert runtime._dispatched == []
    runs = store.list_runs(schedule["id"])
    assert [r["status"] for r in runs] == ["partial"]
    assert runs[0]["detail"]["judge"]["verdict"] == "partial"


def test_retry_prompt_carries_previous_failure(store):
    """补跑提示词要带上一轮结论与失败的工具，否则会原样重走一遍。"""
    prompt = build_prompt(
        {"title": "检查订单", "intent_text": "每天检查待发货订单",
         "next_fire_at": time.time()},
        [{"status": "failed", "summary": "核查判定未完成：保存按钮未找到",
          "planned_at": time.time(),
          "detail": {"tool_calls": [{"name": "browser_act", "ok": False},
                                    {"name": "fetch_json", "ok": True}]}}],
        attempt=2,
    )
    assert "第 2 次补跑" in prompt
    assert "失败点：browser_act" in prompt
    assert "fetch_json" not in prompt.split("【本次要求】")[0]
