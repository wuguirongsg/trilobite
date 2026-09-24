"""内在智能体 A/B 双智能体循环的单元测试（mock LLM + mock runner）。

覆盖 REQ-INNER-AB / REQ-INNER-AB-COLLECT：
- B 在第一轮把模糊方向细化为欲望，并给出指令；
- A/B 交替 ≥2 cycle，B 能引用 A 上一轮的真实回传；
- B 结构化终止优先；
- A 仅产出工具事件时，narrative 不空白；
- B 的只读工具集不含写工具。
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from tlb_agent.core.inner_agent import (
    READ_ONLY_TOOL_NAMES,
    InnerAgentController,
    InnerLoopHandle,
    narrate_action,
)
from tlb_agent.core.models import ChatMessage, ChatRequest


def _make_controller(script, runner, events):
    """构造控制器：structured 按 script 顺序返回决策；emit 收集事件。"""

    class _Result:
        def __init__(self, value):
            self.value = value

    calls = {"i": 0}

    async def fake_structured(llm, schema, messages):
        idx = calls["i"]
        calls["i"] += 1
        return _Result(script[idx])

    ctrl = InnerAgentController(
        runner=runner,
        emit=lambda rid, ev: events.append(ev) or len(events),
        structured=fake_structured,
        llm_factory=lambda: object(),
    )
    return ctrl


async def _fake_runner_factory(texts):
    """返回一个 runner：每轮按顺序产出 token + tool 事件。"""
    state = {"i": 0}

    async def runner(req: ChatRequest):
        i = state["i"]
        state["i"] += 1
        yield {"type": "tool_start", "name": "read_file", "input": {"path": "x"}}
        yield {"type": "tool_end", "name": "read_file", "status": "done", "output": "ok"}
        yield {"type": "token", "content": texts[min(i, len(texts) - 1)]}

    return runner


def test_read_only_toolset_excludes_writes():
    forbidden = {
        "write_file", "edit_file", "shell_exec", "shell_exec_global",
        "curl_fetch", "wget_download", "playwright_interact",
        "capture_screen", "inspect_screen", "capture_camera", "inspect_camera",
        "start_python_job", "kill_job",
    }
    assert not (READ_ONLY_TOOL_NAMES & forbidden), "B 的只读工具集混入了写工具"
    # 方案 Y：允许沙箱计算
    assert "python_repl" in READ_ONLY_TOOL_NAMES


def test_narrate_action_never_blank():
    # 仅工具事件、无文本 → 必须给出明确占位，不静默空白
    out = narrate_action("", [{"name": "read_file"}])
    assert "执行过程" in out and "执行结果" in out
    assert "无自然语言输出" in out
    # 有文本 → 文本进入结果段
    out2 = narrate_action("结论是 X", [{"name": "read_file"}])
    assert "结论是 X" in out2


def test_ab_loop_two_cycles_and_terminate():
    events: list[dict] = []

    async def main():
        runner = await _fake_runner_factory(["第一轮结果", "第二轮结果"])
        # B 决策脚本：cycle1 给指令；cycle2 给指令；cycle3 终止 goal_reached
        script = [
            SimpleNamespace(reflection="细化目标", desire_statement="弄清 X",
                            next_instruction="去读文件 A", terminate="", terminate_reason=""),
            SimpleNamespace(reflection="有进展", desire_statement="",
                            next_instruction="去验证 B", terminate="", terminate_reason=""),
            SimpleNamespace(reflection="已达成", desire_statement="",
                            next_instruction="", terminate="goal_reached",
                            terminate_reason="证据充分"),
        ]
        ctrl = _make_controller(script, runner, events)
        req = ChatRequest(
            messages=[ChatMessage(role="user", content="大概研究一下 X")],
            session_id="conv1",
        )
        handle = InnerLoopHandle(
            conversation_id="conv1", run_id="run1",
            b_session_id="conv1:b", a_session_id="conv1:a",
        )
        await ctrl.run_loop(req, handle)
        return handle

    handle = asyncio.run(main())
    types = [e["type"] for e in events]
    assert "inner_ab_loop_started" in types
    # 至少完成 2 个 cycle
    assert handle.cycles_completed >= 2
    # B 终止事件存在且理由正确
    term = [e for e in events if e["type"] == "inner_b_terminated"]
    assert term and term[0]["terminate"] == "goal_reached"
    # 第一轮 B 把方向细化成了欲望
    first_decision = [e for e in events if e["type"] == "inner_b_decision"][0]
    assert first_decision["desire_statement"] == "弄清 X"
    # A 的文本化回传存在且含真实结果
    narratives = [e for e in events if e["type"] == "inner_a_result_narrated"]
    assert narratives and "第一轮结果" in narratives[0]["narrative"]


def test_b_references_prior_result():
    """B 第 2 轮的输入应包含 A 上一轮的真实回传。"""
    captured_users: list[str] = []

    class _Result:
        def __init__(self, v):
            self.value = v

    async def main():
        seq = [
            SimpleNamespace(reflection="", desire_statement="D",
                            next_instruction="step1", terminate="", terminate_reason=""),
            SimpleNamespace(reflection="", desire_statement="",
                            next_instruction="", terminate="abandon",
                            terminate_reason="无解"),
        ]
        i = {"n": 0}

        async def fake_structured(llm, schema, messages):
            captured_users.append(messages[-1].content)
            v = seq[min(i["n"], len(seq) - 1)]
            i["n"] += 1
            return _Result(v)

        async def runner(req):
            yield {"type": "token", "content": "唯一证据：42"}

        ctrl = InnerAgentController(
            runner=runner,
            emit=lambda rid, ev: 0,
            structured=fake_structured,
            llm_factory=lambda: object(),
        )
        req = ChatRequest(messages=[ChatMessage(role="user", content="方向")],
                          session_id="c2")
        handle = InnerLoopHandle(conversation_id="c2", run_id="r2",
                                 b_session_id="c2:b", a_session_id="c2:a")
        await ctrl.run_loop(req, handle)

    asyncio.run(main())
    # 第 2 次 B 决策的 user 输入应含 A 回传的真实内容
    assert len(captured_users) >= 2
    assert "唯一证据：42" in captured_users[1]


def test_pause_at_boundary():
    events: list[dict] = []

    async def main():
        runner = await _fake_runner_factory(["r"])

        class _Result:
            def __init__(self, v):
                self.value = v

        async def fake_structured(llm, schema, messages):
            return _Result(SimpleNamespace(
                reflection="", desire_statement="D", next_instruction="go",
                terminate="", terminate_reason=""))

        ctrl = InnerAgentController(
            runner=runner, emit=lambda rid, ev: events.append(ev) or 0,
            structured=fake_structured, llm_factory=lambda: object(), max_cycles=1,
        )
        req = ChatRequest(messages=[ChatMessage(role="user", content="g")],
                          session_id="c3")
        handle = InnerLoopHandle(conversation_id="c3", run_id="r3",
                                 b_session_id="c3:b", a_session_id="c3:a")
        handle.pause_requested = True  # 一开始就暂停
        task = asyncio.create_task(ctrl.run_loop(req, handle))
        for _ in range(50):
            if any(e["type"] == "inner_ab_loop_paused" for e in events):
                break
            await asyncio.sleep(0.01)
        assert not task.done(), "暂停不应终止并销毁循环"
        handle.pause_requested = False
        await task
        return handle

    handle = asyncio.run(main())
    assert any(e["type"] == "inner_ab_loop_paused" for e in events)
    assert handle.cycles_completed == 1



def test_inner_loop_routes_registered():
    """A/B 循环的生命周期端点已注册。"""
    from fastapi.routing import APIRoute

    from tlb_agent.server import app

    paths = {
        route.path
        for route in app.routes
        if isinstance(route, APIRoute)
    }
    assert "/companion/inner-loop/start" in paths
    assert "/companion/inner-loop/{run_id}/pause" in paths
    assert "/companion/inner-loop/{run_id}/resume" in paths
    assert "/companion/inner-loop/{run_id}/stop" in paths


def test_b_request_carries_readonly_allowlist():
    """启动 A/B 循环时，B 的 ChatRequest 必须携带只读工具白名单。"""
    from tlb_agent.core.inner_agent import READ_ONLY_TOOL_NAMES

    # 构造与端点等价的请求，验证白名单语义（不触发真实 LLM）。
    req = ChatRequest(
        messages=[ChatMessage(role="user", content="方向")],
        session_id="conv:b",
        origin="inner_b",
        tool_allowlist=sorted(READ_ONLY_TOOL_NAMES),
    )
    assert req.tool_allowlist is not None
    assert "write_file" not in req.tool_allowlist
    assert "shell_exec" not in req.tool_allowlist
    assert "python_repl" in req.tool_allowlist  # 方案 Y



def test_instruction_out_schema_matches_b_step_contract():
    """回归：_InstructionOut 必须提供 b_step 消费的全部字段。

    历史 bug：b_step 用 _InstructionOut 做结构化输出，却访问 out.desire_statement，
    因 schema 缺该字段导致启动即 AttributeError（'_InstructionOut' object has no
    attribute 'desire_statement'）。此处直接以真实 schema 驱动 b_step，防止再漂移。
    """
    from tlb_agent.core.inner_agent import _InstructionOut

    for field in ("reflection", "desire_statement", "success_signal",
                  "next_instruction", "terminate", "terminate_reason"):
        assert field in _InstructionOut.model_fields, f"schema 缺少字段: {field}"

    async def main():
        # 结构化输出返回真实 schema 实例（而非 SimpleNamespace）
        async def fake_structured(llm, schema, messages):
            class _R:
                value = _InstructionOut(
                    reflection="细化方向",
                    desire_statement="弄清 AB 循环是否稳定",
                    success_signal="出现连续两轮可复现的进展",
                    next_instruction="去读 inner_agent.py 的循环实现",
                )

            return _R()

        ctrl = InnerAgentController(
            runner=lambda req: None,  # b_step 不触发 runner
            emit=lambda rid, ev: 0,
            structured=fake_structured,
        )
        return await ctrl.b_step(
            goal="优化 AB 循环驱动",
            desire_statement="",
            success_signal="",
            last_narrative="",
            cycle_no=1,
            run_id="run1",
        )

    decision = asyncio.run(main())
    assert decision.desire_statement == "弄清 AB 循环是否稳定"
    assert decision.success_signal == "出现连续两轮可复现的进展"
    assert decision.next_instruction == "去读 inner_agent.py 的循环实现"



def test_a_stream_exposes_thought_and_token():
    """REQ-INNER-AB-UI2：A 的 thought/token 必须原样透传给 UI（带 speaker: A）。"""
    events: list[dict] = []
    runner_sessions: list[str] = []

    async def main():
        async def runner(req):
            runner_sessions.append(req.session_id)
            yield {"type": "thought", "content": "我先读文件"}
            yield {"type": "tool_start", "name": "read_file", "input": {"path": "a"}}
            yield {"type": "tool_end", "name": "read_file", "status": "done", "output": "ok"}
            yield {"type": "token", "content": "结果是 X"}

        ctrl = InnerAgentController(
            runner=runner,
            emit=lambda rid, ev: events.append(ev) or len(events),
            llm_factory=lambda: object(),
        )
        req = ChatRequest(messages=[ChatMessage(role="user", content="去读 a")],
                          session_id="c3:a", project_id="p1")
        handle = InnerLoopHandle(conversation_id="c3", run_id="r3",
                                 b_session_id="c3:b", a_session_id="c3:a")
        await ctrl.run_a(
            ctrl._build_a_request(req, handle, "去读 a", 1),
            run_id="r3", cycle_no=1,
        )

    asyncio.run(main())
    kinds = [e["type"] for e in events]
    assert "thought" in kinds, "A 的思考过程应透传给 UI"
    assert "token" in kinds, "A 的文本产出应透传给 UI"
    assert all(e.get("speaker") == "A" for e in events)
    thought = [e for e in events if e["type"] == "thought"][0]
    assert thought["content"] == "我先读文件"
    assert runner_sessions == ["c3"], "A 必须继承父会话的 Host 项目绑定"


def test_inner_loop_start_uses_bound_parent_session(monkeypatch):
    """回归：外层活动槽、registry 与 A 的授权作用域必须锚定同一父会话。"""
    from tlb_agent import server
    from tlb_agent.core.inner_agent import inner_loop_registry
    from tlb_agent.server import InnerLoopStartRequest
    from tlb_agent.tools import project_tools

    parent = "companion:test-inner-parent"
    captured: dict[str, ChatRequest] = {}

    class _Supervisor:
        async def start(self, req, **kwargs):
            captured["req"] = req
            return SimpleNamespace(
                kind="started",
                run=SimpleNamespace(run_id="ledger-run"),
            )

    monkeypatch.setattr(
        project_tools,
        "resolve_scope_for_session",
        lambda session_id: SimpleNamespace(
            binding=SimpleNamespace(project_id="project-1")
        ),
    )
    monkeypatch.setattr(server, "get_chat_supervisor", lambda: _Supervisor())
    inner_loop_registry.drop(parent)
    inner_loop_registry.drop(f"{parent}:b")
    try:
        result = asyncio.run(server.inner_loop_start(InnerLoopStartRequest(
            sessionId=parent,
            goal="继续优化",
            projectId="project-1",
        )))
        req = captured["req"]
        assert req.session_id == parent
        assert req.project_id == "project-1"
        assert inner_loop_registry.get(parent) is not None
        assert inner_loop_registry.get(f"{parent}:b") is None
        assert result["run_id"] == "ledger-run"
    finally:
        inner_loop_registry.drop(parent)
        inner_loop_registry.drop(f"{parent}:b")


def test_project_selection_required_gives_hint_not_generic_failure():
    """REQ-INNER-AB-MID：无项目时给出明确提示，而非泛化失败。"""
    events: list[dict] = []

    class _Result:
        def __init__(self, v):
            self.value = v

    async def fake_structured(llm, schema, messages):
        return _Result(SimpleNamespace(
            reflection="", desire_statement="D", success_signal="s",
            next_instruction="去读项目", terminate="", terminate_reason="",
        ))

    async def main():
        async def runner(req):
            yield {"type": "project_selection_required"}

        ctrl = InnerAgentController(
            runner=runner,
            emit=lambda rid, ev: events.append(ev) or len(events),
            structured=fake_structured,
            llm_factory=lambda: object(),
        )
        req = ChatRequest(messages=[ChatMessage(role="user", content="方向")],
                          session_id="c4")
        handle = InnerLoopHandle(conversation_id="c4", run_id="r4",
                                 b_session_id="c4:b", a_session_id="c4:a")
        await ctrl.run_loop(req, handle)

    asyncio.run(main())
    errs = [e for e in events if e["type"] == "inner_ab_loop_error"]
    assert errs, "应发出错误事件"
    assert errs[0]["reason"] == "project_selection_required"
    assert "项目" in errs[0].get("hint", ""), "应给出『请选择项目』的明确提示"


def test_auth_required_pauses_loop():
    """REQ-INNER-AB-MID：A 需要授权时循环暂停（而非失败）。"""
    events: list[dict] = []

    class _Result:
        def __init__(self, v):
            self.value = v

    async def fake_structured(llm, schema, messages):
        return _Result(SimpleNamespace(
            reflection="", desire_statement="D", success_signal="s",
            next_instruction="执行", terminate="", terminate_reason="",
        ))

    async def main():
        async def runner(req):
            yield {"type": "auth_required", "name": "shell_exec_global"}

        ctrl = InnerAgentController(
            runner=runner,
            emit=lambda rid, ev: events.append(ev) or len(events),
            structured=fake_structured,
            llm_factory=lambda: object(),
        )
        req = ChatRequest(messages=[ChatMessage(role="user", content="方向")],
                          session_id="c5")
        handle = InnerLoopHandle(conversation_id="c5", run_id="r5",
                                 b_session_id="c5:b", a_session_id="c5:a")
        await ctrl.run_loop(req, handle)

    asyncio.run(main())
    paused = [e for e in events if e["type"] == "inner_ab_loop_paused"]
    assert paused and paused[0]["reason"] == "auth_required"
