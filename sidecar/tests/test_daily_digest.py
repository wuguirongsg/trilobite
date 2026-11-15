"""每日归纳：惰性补跑、幂等、失败不推进水位（REQ-167）。"""

import asyncio
import json
import threading
import time
from datetime import datetime

from tlb_agent.memory.core_store import CORE_BUDGETS, CoreMemoryStore
from tlb_agent.memory.daily_digest import EMPTY_DAY_TEXT, DailyDigestService


class _Msg:
    def __init__(self, content):
        self.content = content


class _LLM:
    def __init__(self, content):
        self.content = content
        self.calls = 0

    async def ainvoke(self, _messages):
        self.calls += 1
        return _Msg(self.content)


def _service(tmp_path, llm=None):
    core = CoreMemoryStore(tmp_path)
    factory = (lambda: llm) if llm is not None else (lambda: _LLM("## 重大决策\n- 无"))
    return DailyDigestService(tmp_path, core=core, llm_factory=factory), core


def _seed_conversation(tmp_path, day="2026-11-09", text="我们改成两层记忆", title="记忆改造"):
    directory = tmp_path / "conversations"
    directory.mkdir(exist_ok=True)
    (directory / "_index.json").write_text(
        json.dumps([{"id": "c1", "title": title}]), encoding="utf-8")
    stamp = int(datetime.fromisoformat(f"{day}T10:00:00").timestamp() * 1000)
    (directory / "c1.json").write_text(
        json.dumps({"messages": [{"role": "user", "content": text, "createdAt": stamp}]}),
        encoding="utf-8")


def test_pending_days_caps_at_three(tmp_path):
    service, _ = _service(tmp_path)
    now = datetime(2026, 11, 10, 9, 0)
    assert service.pending_days(now) == ["2026-11-07", "2026-11-08", "2026-11-09"]


def test_watermark_shrinks_pending(tmp_path):
    service, _ = _service(tmp_path)
    now = datetime(2026, 11, 10, 9, 0)
    service._advance("2026-11-09")
    assert service.pending_days(now) == []


def test_empty_day_is_legal_output(tmp_path):
    service, core = _service(tmp_path)
    result = asyncio.run(service.run(days=["2026-11-09"]))
    assert result["days"][0]["written"] is True
    assert core.read_day("2026-11-09").strip().endswith(EMPTY_DAY_TEXT)
    assert result["watermark"] == "2026-11-09"


def test_digest_written_and_idempotent(tmp_path):
    llm = _LLM("## 重大决策\n- 采用两层记忆结构")
    service, core = _service(tmp_path, llm)
    _seed_conversation(tmp_path)
    first = asyncio.run(service.run(days=["2026-11-09"]))
    assert first["days"][0]["mode"] == "llm"
    body = core.read_day("2026-11-09")
    assert "采用两层记忆结构" in body
    asyncio.run(service.run(days=["2026-11-09"]))
    assert core.read_day("2026-11-09") == body  # 同日重写内容一致


def test_llm_failure_does_not_advance_watermark(tmp_path):
    class Boom:
        async def ainvoke(self, _messages):
            raise RuntimeError("model down")

    service, core = _service(tmp_path, Boom())
    _seed_conversation(tmp_path, text="随便说点")
    result = asyncio.run(service.run(days=["2026-11-09"]))
    assert result["days"][0]["mode"] == "failed"
    assert result["watermark"] is None
    assert core.read_day("2026-11-09") is None


def test_promote_writes_core(tmp_path):
    llm = _LLM(
        "## 经验\n- 先跑测试\n\n"
        '```json\n{"promote": [{"kind": "memory", "text": "改动先跑回归"}]}\n```'
    )
    service, core = _service(tmp_path, llm)
    _seed_conversation(tmp_path, text="记住先跑回归")
    result = asyncio.run(service.run(days=["2026-11-09"]))
    assert result["days"][0]["promoted"] == 1
    assert "改动先跑回归" in core.read("memory")["text"]


def test_promote_queues_when_core_over_budget(tmp_path):
    service, core = _service(tmp_path)
    full = "x" * CORE_BUDGETS["memory"]
    core.write("memory", full)
    applied, queued = service._promote([{"kind": "memory", "text": "新条目"}], day="2026-11-09")
    assert applied == 0 and queued == 1
    assert core.read("memory")["text"] == full  # core 不变
    assert core.read_pending() == [
        {"kind": "memory", "text": "新条目", "day": "2026-11-09"}
    ]  # 但内容进了队列，没有被丢掉
    assert core.append_pending([{"kind": "memory", "text": "新条目"}]) == 0  # 不重复入队


def test_drain_pending_refills_core(tmp_path):
    service, core = _service(tmp_path)
    core.write("memory", "- 旧条目")
    core.append_pending([{"kind": "memory", "text": "待整合条目", "day": "2026-11-09"}])
    assert service._drain_pending() == 1
    assert "待整合条目" in core.read("memory")["text"]
    assert core.read_pending() == []


def test_drain_pending_keeps_items_that_still_do_not_fit(tmp_path):
    service, core = _service(tmp_path)
    core.write("memory", "x" * (CORE_BUDGETS["memory"] - 2))
    core.append_pending([{"kind": "memory", "text": "很长很长的待整合条目", "day": "2026-11-09"}])
    assert service._drain_pending() == 0
    assert len(core.read_pending()) == 1


def test_run_reports_promote_queued(tmp_path):
    llm = _LLM(
        "## 经验\n- 一条\n\n"
        '```json\n{"promote": [{"kind": "memory", "text": "预算爆了也要留下"}]}\n```'
    )
    service, core = _service(tmp_path, llm)
    _seed_conversation(tmp_path, text="随便说点")
    core.write("memory", "x" * CORE_BUDGETS["memory"])
    result = asyncio.run(service.run(days=["2026-11-09"]))
    assert result["days"][0]["written"] is True
    assert result["days"][0]["promote_queued"] == 1
    assert [item["text"] for item in core.read_pending()] == ["预算爆了也要留下"]


def test_kick_if_due_is_cheap_when_nothing_pending(tmp_path):
    from tlb_agent.memory.daily_digest import kick_if_due

    service, _ = _service(tmp_path)
    service._advance(datetime.now().date().isoformat())  # 水位已到今天
    result = kick_if_due(root=tmp_path)
    assert result["kicked"] is False and result["reason"] == "nothing_due"


def test_kick_if_due_runs_when_pending(tmp_path):
    from tlb_agent.memory import daily_digest

    service, _core = _service(tmp_path)
    _seed_conversation(tmp_path, text="随便说点")
    kicked = daily_digest.kick_if_due(
        root=tmp_path, llm_factory=lambda: _LLM("## 经验\n- 一条")
    )
    assert kicked["kicked"] is True
    # 后台线程执行；轮询等待水位推进，而不是假设立刻完成
    for _ in range(200):
        if service.watermark() is not None:
            break
        time.sleep(0.05)
    assert service.watermark() is not None


def test_parse_ignores_broken_json_block(tmp_path):
    service, _ = _service(tmp_path)
    markdown, promote = service._parse("## 经验\n- 一条\n\n```json\nnot json\n```")
    assert promote == []
    assert markdown.startswith("## 经验")



def test_kick_if_due_is_mutually_exclusive(tmp_path):
    """并发触发时只有一份归纳在跑，其余立即让路（REQ-246）。"""
    from tlb_agent.memory import daily_digest as dd

    _seed_conversation(tmp_path, text="随便说点")
    gate = threading.Event()

    class Slow:
        async def ainvoke(self, _messages):
            gate.wait(10)
            return _Msg("## 经验\n- 一条")

    try:
        first = dd.kick_if_due(root=tmp_path, llm_factory=lambda: Slow())
        assert first["kicked"] is True
        second = dd.kick_if_due(root=tmp_path, llm_factory=lambda: Slow())
        assert second["kicked"] is False and second["reason"] == "already_running"
    finally:
        gate.set()
