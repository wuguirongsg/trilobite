import asyncio
import json
import logging
import time
from types import SimpleNamespace

from tlb_agent.core.chat_admission import chat_admission
from tlb_agent.core.chat_run_supervisor import (
    ChatRunRecord,
    ChatRunStore,
    ChatRunSupervisor,
)
from tlb_agent.core.observability import configure_logging


def make_req(run_id: str, conversation_id: str, turn_id: str) -> SimpleNamespace:
    return SimpleNamespace(run_id=run_id, session_id=conversation_id, turn_id=turn_id)


def runner_from(events):
    async def runner(_req):
        for event in events:
            yield event

    return runner


def test_events_persist_and_replay_by_seq(tmp_path):
    async def exercise() -> None:
        chat_admission.reset()
        supervisor = ChatRunSupervisor(
            tmp_path / "runs.db",
            runner_from([{"type": "token", "content": "hi"}, {"type": "done"}]),
        )
        result = await supervisor.start(make_req("r1", "c1", "t1"), provider="openai")
        assert result.kind == "started"
        await asyncio.sleep(0.05)

        record = supervisor.get_run("r1")
        assert record is not None
        assert record.status == "completed"
        assert record.last_event_seq == 2

        events = supervisor.events_after("r1", 0)
        assert [event["type"] for event in events] == ["token", "done"]
        assert [event["seq"] for event in events] == [1, 2]
        assert supervisor.events_after("r1", 1) == [events[1]]
        assert supervisor.get_run_event("r1", 2) == events[1]
        assert supervisor.get_run_event("r1", 9) is None
        assert supervisor.get_run_event("other", 2) is None

    asyncio.run(exercise())


def test_unsubscribe_does_not_cancel_the_run(tmp_path):
    async def exercise() -> None:
        chat_admission.reset()

        async def pending_runner(_req):
            await asyncio.Event().wait()
            yield {"type": "done"}

        supervisor = ChatRunSupervisor(tmp_path / "runs.db", pending_runner)
        await supervisor.start(make_req("r1", "c1", "t1"), provider="openai")
        await asyncio.sleep(0.02)

        queue = supervisor.subscribe("r1")
        supervisor.unsubscribe("r1", queue)
        assert supervisor.get_run("r1").status == "running"

        assert await supervisor.cancel("r1") is True
        assert await supervisor.cancel("r1") is False
        await asyncio.sleep(0.02)
        assert supervisor.get_run("r1").status == "cancelled"

    asyncio.run(exercise())


def test_same_conversation_second_turn_is_busy(tmp_path):
    async def exercise() -> None:
        chat_admission.reset()

        async def pending_runner(_req):
            await asyncio.Event().wait()
            yield {"type": "done"}

        supervisor = ChatRunSupervisor(tmp_path / "runs.db", pending_runner)
        await supervisor.start(make_req("r1", "c1", "t1"), provider="openai")
        busy = await supervisor.start(make_req("r2", "c1", "t2"), provider="openai")
        assert busy.kind == "busy"
        assert busy.run is None
        await supervisor.cancel("r1")
        await asyncio.sleep(0.02)

    asyncio.run(exercise())


def test_duplicate_turn_returns_existing_run(tmp_path):
    async def exercise() -> None:
        chat_admission.reset()
        supervisor = ChatRunSupervisor(
            tmp_path / "runs.db", runner_from([{"type": "done"}])
        )
        first = await supervisor.start(make_req("r1", "c1", "t1"), provider="openai")
        assert first.kind == "started"
        await asyncio.sleep(0.05)

        again = await supervisor.start(make_req("r2", "c1", "t1"), provider="openai")
        assert again.kind == "duplicate"
        assert again.run is not None
        assert again.run.run_id == "r1"

    asyncio.run(exercise())


def test_restart_marks_active_runs_interrupted(tmp_path):
    async def exercise() -> None:
        chat_admission.reset()

        async def pending_runner(_req):
            await asyncio.Event().wait()
            yield {"type": "done"}

        db_path = tmp_path / "runs.db"
        first = ChatRunSupervisor(db_path, pending_runner)
        await first.start(make_req("r1", "c1", "t1"), provider="openai")
        await asyncio.sleep(0.02)
        assert first.get_run("r1").status == "running"

        second = ChatRunSupervisor(db_path, pending_runner)
        assert second.interrupted_count == 1
        assert second.get_run("r1").status == "interrupted"
        assert second.active_runs() == []

        await first.cancel("r1")
        await asyncio.sleep(0.02)

    asyncio.run(exercise())


def test_run_lifecycle_logs_carry_correlation_ids(tmp_path, monkeypatch):
    monkeypatch.setenv("TRILOBITE_DATA_DIR", str(tmp_path))
    handler = configure_logging("sidecar")
    try:
        async def exercise() -> None:
            chat_admission.reset()
            supervisor = ChatRunSupervisor(
                tmp_path / "runs.db", runner_from([{"type": "done"}])
            )
            await supervisor.start(make_req("r1", "c1", "t1"), provider="openai")
            await asyncio.sleep(0.05)

        asyncio.run(exercise())
        handler.flush()

        path = tmp_path / "logs" / "sidecar" / "trilobite.jsonl"
        events = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
        started = [event for event in events if event.get("event") == "chat.run.started"]
        completed = [event for event in events if event.get("event") == "chat.run.completed"]
        assert started and started[0]["run_id"] == "r1"
        assert started[0]["conversation_id"] == "c1"
        assert completed and completed[0]["run_id"] == "r1"
    finally:
        logging.getLogger().handlers = []
        logging.getLogger("tlb_agent.chat_runs").handlers = []


def test_restart_retains_events_without_replaying_side_effects(tmp_path):
    async def exercise() -> None:
        chat_admission.reset()
        gate = asyncio.Event()
        calls = {"count": 0}

        async def runner(_req):
            calls["count"] += 1
            yield {"type": "token", "content": "side-effect"}
            await gate.wait()
            yield {"type": "done"}

        db_path = tmp_path / "runs.db"
        first = ChatRunSupervisor(db_path, runner)
        await first.start(make_req("r1", "c1", "t1"), provider="openai")
        await asyncio.sleep(0.02)
        assert [event["type"] for event in first.events_after("r1", 0)] == ["token"]

        second = ChatRunSupervisor(db_path, runner)
        assert second.get_run("r1").status == "interrupted"
        assert [event["type"] for event in second.events_after("r1", 0)] == ["token"]
        assert second.active_runs() == []
        assert calls["count"] == 1

        await first.cancel("r1")
        await asyncio.sleep(0.02)

    asyncio.run(exercise())


class _UpstreamError(Exception):
    def __init__(self, message: str, status_code: int):
        super().__init__(message)
        self.status_code = status_code


def test_runner_failure_carries_provider_specific_hint(tmp_path):
    """OpenCode 的空正文 500 要带上“Key 可能过期”的可执行提示。"""

    async def exercise() -> None:
        chat_admission.reset()

        async def failing_runner(_req):
            raise _UpstreamError("Error code: 500", 500)
            yield  # pragma: no cover - 保持异步生成器语义

        supervisor = ChatRunSupervisor(tmp_path / "runs.db", failing_runner)
        req = make_req("r1", "c1", "t1")
        req._run_llm_config = {
            "provider": "opencode",
            "baseUrl": "https://opencode.ai/inference/go/openai/v1",
        }
        result = await supervisor.start(req, provider="opencode")
        assert result.kind == "started"
        await asyncio.sleep(0.05)

        record = supervisor.get_run("r1")
        assert record is not None and record.status == "failed"
        assert "API Key" in record.error
        events = supervisor.events_after("r1", 0)
        assert events[-1]["type"] == "error"
        assert events[-1]["message"].startswith("Error code: 500")
        assert "opencode.ai/console" in events[-1]["message"]

    asyncio.run(exercise())

def test_consecutive_thoughts_are_merged_into_one_event(tmp_path):
    """逐 token 的 thought 必须合并落库，否则事件表会被碎片撑爆。"""

    async def exercise() -> None:
        chat_admission.reset()

        async def runner(_req):
            for piece in ("先读", "目录", "再", "决定"):
                yield {"type": "thought", "content": piece, "source": "model_reasoning"}
            yield {"type": "token", "content": "hi"}
            yield {"type": "done"}

        supervisor = ChatRunSupervisor(tmp_path / "runs.db", runner)
        await supervisor.start(make_req("r1", "c1", "t1"), provider="openai")
        await asyncio.sleep(0.05)

        events = supervisor.events_after("r1", 0)
        # 非 thought 事件到来时必须先 flush，因此顺序与 seq 保持单调。
        assert [event["type"] for event in events] == ["thought", "token", "done"]
        assert [event["seq"] for event in events] == [1, 2, 3]
        assert events[0]["content"] == "先读目录再决定"
        assert events[0]["source"] == "model_reasoning"

    asyncio.run(exercise())


def test_thought_batches_do_not_mix_sources(tmp_path):
    """模型推理与 agent 旁白是两个语义来源，不能合并成同一条。"""

    async def exercise() -> None:
        chat_admission.reset()

        async def runner(_req):
            yield {"type": "thought", "content": "推理", "source": "model_reasoning"}
            yield {"type": "thought", "content": "旁白", "source": "agent_narration"}
            yield {"type": "done"}

        supervisor = ChatRunSupervisor(tmp_path / "runs.db", runner)
        await supervisor.start(make_req("r1", "c1", "t1"), provider="openai")
        await asyncio.sleep(0.05)

        thoughts = [e for e in supervisor.events_after("r1", 0) if e["type"] == "thought"]
        assert [(e["content"], e["source"]) for e in thoughts] == [
            ("推理", "model_reasoning"),
            ("旁白", "agent_narration"),
        ]

    asyncio.run(exercise())


def test_prune_drops_only_old_terminal_run_thoughts_and_keeps_tail(tmp_path):
    """裁剪只动终态旧 run 的 thought，并保留每个 run 的末条事件。"""
    store = ChatRunStore(tmp_path / "runs.db")
    now = time.time()
    old = now - 30 * 86400
    store.create_run(ChatRunRecord(
        run_id="old", conversation_id="c1", turn_id="t1",
        status="completed", created_at=old, finished_at=old,
    ))
    store.create_run(ChatRunRecord(
        run_id="recent", conversation_id="c2", turn_id="t2",
        status="completed", created_at=now, finished_at=now,
    ))
    store.create_run(ChatRunRecord(
        run_id="live", conversation_id="c3", turn_id="t3",
        status="running", created_at=old,
    ))
    for run_id in ("old", "recent", "live"):
        store.append_event(run_id, {"type": "thought", "content": "推理"})
        store.append_event(run_id, {"type": "done"})

    assert store.prune_thought_events(keep_days=7) == 1
    assert [e["type"] for e in store.events_after("old", 0)] == ["done"]
    assert [e["type"] for e in store.events_after("recent", 0)] == ["thought", "done"]
    assert [e["type"] for e in store.events_after("live", 0)] == ["thought", "done"]
    # has_more 依赖 events[-1].seq 与 last_event_seq 一致，末条必须留下。
    assert store.get_run("old").last_event_seq == 2

def test_malformed_event_row_does_not_hide_the_rest(tmp_path, caplog):
    """一条坏行不能让整轮事件不可读。

    真实场景：runs.db 里 8 行恢复残留写成了裸字符串（如 ``ui_action:...``）
    而不是 JSON，``_events`` 裸 json.loads 直接抛 JSONDecodeError，导致这些
    run 的事件页永久 500——取证、复审、进度摘要全部连带失效。
    """
    db_path = tmp_path / "runs.db"
    store = ChatRunStore(db_path)
    store.create_run(ChatRunRecord(
        run_id="r1", conversation_id="c1", turn_id="t1",
        status="running", created_at=time.time(),
    ))
    store.append_event("r1", {"type": "thought", "content": "一"})
    store.append_event("r1", {"type": "token", "content": "二"})
    # 直接写入一行非法 JSON，模拟恢复残留。
    with store._connect() as conn:
        conn.execute(
            "INSERT INTO chat_run_events (run_id, seq, event, created_at) VALUES (?, ?, ?, ?)",
            ("r1", 3, "ui_action:p0_review:act:1:choose", time.time()),
        )
    store.append_event("r1", {"type": "done"})

    with caplog.at_level(logging.WARNING, logger="tlb_agent.chat_runs"):
        events = store.events_after("r1", 0)

    # 坏行被跳过，其余事件按原 seq 返回（seq 不重排，否则前端增量拉取会漏）。
    assert [event["type"] for event in events] == ["thought", "token", "done"]
    assert [event["seq"] for event in events] == [1, 2, 4]
    # bad row 记了 warning，且带 run_id 与 seq，便于定位脏数据。
    assert any("r1" in r.message and "seq=3" in r.message for r in caplog.records)


def test_get_run_event_returns_none_on_malformed_row(tmp_path):
    """单条读取同样容错：坏行视为「该事件不存在」，不向调用方抛异常。"""
    db_path = tmp_path / "runs.db"
    store = ChatRunStore(db_path)
    store.create_run(ChatRunRecord(
        run_id="r1", conversation_id="c1", turn_id="t1",
        status="running", created_at=time.time(),
    ))
    with store._connect() as conn:
        conn.execute(
            "INSERT INTO chat_run_events (run_id, seq, event, created_at) VALUES (?, ?, ?, ?)",
            ("r1", 1, "not-json-at-all", time.time()),
        )

    assert store.get_run_event("r1", 1) is None



def test_main_lane_applies_conversation_bound_inference(tmp_path, monkeypatch):
    """主 Agent 车道也要应用对话绑定的生成参数。

    回归：合并只对 companion 车道做过，主 Agent 会丢掉绑定的上下文窗口，
    状态栏便一直显示默认 128K（而本地服务实际只开了 32K）。
    """
    from tlb_agent.core.models import ChatRequest

    async def exercise() -> None:
        chat_admission.reset()
        seen: dict = {}

        async def bound_llm(req):
            config = {
                "provider": "llamacpp",
                "model": "tlb-qwen3-5-4b-q4km",
                "baseUrl": "http://127.0.0.1:17648/v1",
                "reasoningEffort": "provider_default",
                "contextWindowTokens": 32_000,
            }
            req._run_llm_config = config
            return config

        async def capture(req):
            seen["inference"] = req.inference.model_dump()
            yield {"type": "done"}

        monkeypatch.setattr(
            "tlb_agent.core.chat_run_supervisor.prepare_run_llm", bound_llm,
        )
        supervisor = ChatRunSupervisor(tmp_path / "runs.db", capture)
        req = ChatRequest(
            messages=[{"role": "user", "content": "你好"}],
            session_id="c-main", run_id="r-main", turn_id="t1",
        )
        result = await supervisor.start(req, provider="llamacpp")
        assert result.kind == "started"
        await asyncio.sleep(0.05)

        assert seen["inference"]["context_window_tokens"] == 32_000
        assert seen["inference"]["reasoning_effort"] == "provider_default"

    asyncio.run(exercise())
