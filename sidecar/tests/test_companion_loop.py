"""CompanionLoopController 单测：mock runner 下验证最小欲望自循环命题。

覆盖 REQ-DESIRE-1 的验收标准：
- 形成单个 DesireState；
- 完成 >=2 cycle；
- tension 随结果变化；
- 领域事件 seq 单调、可重放。

约定：沿用项目现有写法，用 asyncio.run() 包裹，不依赖 pytest-asyncio。
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator

from tlb_agent.core.companion_loop import (
    CYCLE_EVALUATED,
    CYCLE_REFLECTION,
    CYCLE_STARTED,
    DESIRE_FORMED,
    DESIRE_SATISFIED,
    LOOP_PAUSED,
    LOOP_STARTED,
    CompanionLoopController,
    _LoopHandle,
)
from tlb_agent.core.models import ChatMessage, ChatRequest


class _FakeStructured:
    """按 schema 名称返回预设结构化输出，替代真实 LLM。"""

    def __init__(self, evals: list[dict]) -> None:
        self._evals = list(evals)

    async def __call__(self, llm, schema, messages, **kwargs):
        name = schema.__name__
        if name == "DesireFormation":
            value = schema(
                statement="弄清伙伴窗口为何在刷新后丢失轨迹",
                why_now="用户已报告刷新后轨迹消失",
                success_signal="确认存在 after_seq 重放路径且事件不重复",
                initial_tension=0.8,
            )
        elif name == "_ReflectionOut":
            value = schema(
                summary="先定位事件重放入口",
                hypothesis="轨迹丢失源于前端未使用 after_seq",
                next_action="搜索前端 SSE 客户端实现",
            )
        elif name == "_EvaluationOut":
            spec = self._evals.pop(0) if self._evals else {}
            value = schema(**spec)
        else:
            value = schema()
        return type("R", (), {"value": value, "mode": "fake", "model_calls": 1})()


def _make_runner(tool_calls: int = 1):
    """构造 mock runner：每轮产出 token/tool_start/tool_end/done。"""

    async def runner(req: ChatRequest) -> AsyncIterator[dict]:
        yield {"type": "token", "content": f"结果 for {req.turn_id}"}
        if tool_calls > 0:
            yield {
                "type": "tool_start",
                "name": "search_files",
                "input": {"query": "after_seq"},
            }
            yield {
                "type": "tool_end",
                "name": "search_files",
                "status": "done",
                "output": "found",
            }
        yield {"type": "done"}

    return runner


def _make_req() -> ChatRequest:
    return ChatRequest(
        messages=[ChatMessage(role="user", content="伙伴在做什么")],
        session_id="companion:test-conv",
        project_id="proj-1",
    )


def _bind_emit(controller: CompanionLoopController):
    """把控制器的 _emit 绑定到内存事件账本，模拟 chat_run_events。"""
    events: list[dict] = []

    def emit(run_id: str, event: dict) -> int:
        seq = len(events) + 1
        events.append({**event, "seq": seq})
        return seq

    controller._emit_impl = emit
    return events


def test_loop_completes_two_cycles_and_tension_changes():
    async def exercise() -> None:
        evals = [
            {
                "result_summary": "找到入口",
                "evidence_refs": ["search_files"],
                "tension_after": 0.5,
                "decision": "continue",
                "reason": "还需确认",
            },
            {
                "result_summary": "确认重放可用",
                "evidence_refs": ["after_seq"],
                "tension_after": 0.1,
                "decision": "satisfied",
                "reason": "满足信号出现",
            },
        ]
        controller = CompanionLoopController(
            runner=_make_runner(), structured=_FakeStructured(evals)
        )
        events = _bind_emit(controller)
        handle = _LoopHandle(
            conversation_id="companion:test-conv", desire_id="", run_id="run-1"
        )
        await controller.run_loop(_make_req(), handle)

        types = [e["type"] for e in events]
        assert LOOP_STARTED in types
        assert types.count(CYCLE_STARTED) == 2  # >=2 cycle
        assert types.count(CYCLE_REFLECTION) == 2
        assert types.count(CYCLE_EVALUATED) == 2
        assert DESIRE_SATISFIED in types
        assert types.count(DESIRE_FORMED) == 1  # 只有一个欲望身份

        # 只有一个 desire_id，跨循环保持同一 identity
        desire_ids = {e["desire_id"] for e in events if "desire_id" in e}
        assert len(desire_ids) == 1

        # tension 随结果变化（0.8 → 0.5 → 0.1）
        tensions = [e["tension_after"] for e in events if e["type"] == CYCLE_EVALUATED]
        assert tensions == [0.5, 0.1]

        # seq 单调递增且无重复
        seqs = [e["seq"] for e in events]
        assert seqs == sorted(seqs) == list(range(1, len(seqs) + 1))

        # 真实工具调用被记录
        assert any(e["type"] == "tool_start" for e in events)

    asyncio.run(exercise())


def test_loop_pauses_on_auth_required():
    async def exercise() -> None:
        async def runner(req: ChatRequest) -> AsyncIterator[dict]:
            yield {"type": "token", "content": "需要授权"}
            yield {"type": "auth_required", "tool": "shell_exec"}
            yield {"type": "done"}

        controller = CompanionLoopController(
            runner=runner,
            structured=_FakeStructured(
                [{"result_summary": "x", "tension_after": 0.5, "decision": "continue"}]
            ),
        )
        events = _bind_emit(controller)
        handle = _LoopHandle(
            conversation_id="companion:test-conv", desire_id="", run_id="run-2"
        )
        await controller.run_loop(_make_req(), handle)

        types = [e["type"] for e in events]
        assert LOOP_PAUSED in types
        # auth_required 后不应继续下一轮
        assert types.count(CYCLE_STARTED) == 1
        assert CYCLE_EVALUATED not in types

    asyncio.run(exercise())


def test_pause_requested_stops_before_next_cycle():
    async def exercise() -> None:
        controller = CompanionLoopController(
            runner=_make_runner(),
            structured=_FakeStructured(
                [{"result_summary": "x", "tension_after": 0.6, "decision": "continue"}]
            ),
        )
        events = _bind_emit(controller)
        handle = _LoopHandle(
            conversation_id="companion:test-conv", desire_id="", run_id="run-3"
        )

        # 第 1 轮结束后请求暂停：在下一轮边界生效
        orig_eval = controller.evaluate_cycle

        async def eval_then_pause(*args, **kwargs):
            result = await orig_eval(*args, **kwargs)
            handle.pause_requested = True
            return result

        controller.evaluate_cycle = eval_then_pause  # type: ignore[assignment]
        await controller.run_loop(_make_req(), handle)

        types = [e["type"] for e in events]
        assert types.count(CYCLE_STARTED) == 1
        assert LOOP_PAUSED in types

    asyncio.run(exercise())
