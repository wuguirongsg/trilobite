import asyncio
import json

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from tlb_agent.deep_analysis.executor import DeepAnalysisExecutor
from tlb_agent.deep_analysis.models import AnalysisPlan, SystemsThinkingStageOutput


def _plan(evidence: bool = False) -> AnalysisPlan:
    return AnalysisPlan.model_validate(
        {
            "primary_method": "systems_thinking",
            "supporting_method": None,
            "selection_reason": "多因素动态问题",
            "stages": [
                {
                    "id": "scope",
                    "title": "界定问题边界",
                    "objective": "明确系统范围和关键变量",
                    "method_phases": ["frame_system"],
                    "questions": ["系统边界是什么？"],
                    "strategy": "evidence_investigation" if evidence else "sequential_analysis",
                    "depends_on": [],
                    "expected_output": "边界和因素",
                    "exit_condition": "evidence_assessed" if evidence else "questions_answered",
                },
                {
                    "id": "dynamics",
                    "title": "分析动态关系",
                    "objective": "形成因果和反馈假设",
                    "method_phases": [
                        "model_dynamics",
                        "validate_model",
                        "design_interventions",
                    ],
                    "questions": ["因素如何相互影响？"],
                    "strategy": "sequential_analysis",
                    "depends_on": ["scope"],
                    "expected_output": "因果、反馈、假设与副作用",
                    "exit_condition": "objective_satisfied",
                },
            ],
            "expected_artifact": "系统思考结构化产物",
        }
    )


def _stage_args(stage_id: str) -> dict:
    return {
        "summary": f"{stage_id} 阶段结论",
        "facts": ["已知事实"],
        "assumptions": ["待验证假设"],
        "unknowns": [],
        "system_boundary": "目标用户和最近一个月",
        "key_factors": ["内容供给", "互动"],
        "causal_hypotheses": ["供给下降导致互动下降"],
        "feedback_or_linear_dynamics": ["互动降低进一步削弱供给激励"],
        "possible_side_effects": ["短期刺激可能降低长期质量"],
    }


def _submit_message(stage_id: str, **overrides) -> AIMessage:
    args = {**_stage_args(stage_id), **overrides}
    return AIMessage(
        content="",
        tool_calls=[{"name": SystemsThinkingStageOutput.__name__, "args": args, "id": f"submit-{stage_id}"}],
    )


def _evidence_call_message(tool_name: str, args: dict, call_id: str = "call-evidence") -> AIMessage:
    return AIMessage(content="", tool_calls=[{"name": tool_name, "args": args, "id": call_id}])


class _BoundTools:
    def __init__(self, response, calls: list[list]) -> None:
        self.response = response
        self.calls = calls

    async def ainvoke(self, messages):
        self.calls.append(list(messages))
        if isinstance(self.response, Exception):
            raise self.response
        return self.response


class _FakeLlm:
    def __init__(self, responses: list[AIMessage]) -> None:
        self.responses = responses
        self.calls: list[list] = []
        self.bound_tool_names: list[list[str]] = []

    def bind_tools(self, tools, **_kwargs):
        self.bound_tool_names.append(
            [getattr(item, "name", getattr(item, "__name__", "")) for item in tools]
        )
        return _BoundTools(self.responses.pop(0), self.calls)


class _ReadTool:
    name = "read_note"

    def __init__(self) -> None:
        self.calls = []

    async def ainvoke(self, arguments):
        self.calls.append(arguments)
        return "留存从 30% 降至 20%"


def test_executor_runs_dynamic_plan_and_validates_artifact() -> None:
    llm = _FakeLlm([_submit_message("scope"), _submit_message("dynamics")])
    executor = DeepAnalysisExecutor(
        llm=llm,
        synthesis_llm=_FakeSynthesisLlm(
            "这是通过 LLM 深度综合得出的跨阶段系统性结论，明确了核心原因与机制。"
        ),
    )

    result = asyncio.run(
        executor.run(problem="问题", objective="目标", plan=_plan(), run_id="da-fixed")
    )

    assert [item.stage_id for item in result.stages] == ["scope", "dynamics"]
    assert result.artifact.partial is False
    # planner(initial_model_calls=1) + 两个 stage 提交 + 一次 LLM synthesis 综合
    assert result.model_calls == 4
    assert llm.responses == []
    first_stage_payload = json.loads(llm.calls[0][-1].content)
    assert [item["id"] for item in first_stage_payload["method_phase_guidance"]] == [
        "frame_system"
    ]


def test_stage_start_is_emitted_once_even_when_the_stage_takes_multiple_turns() -> None:
    read_tool = _ReadTool()
    llm = _FakeLlm(
        [
            _evidence_call_message("read_note", {"path": "a.md"}),
            _submit_message("scope"),
            _submit_message("dynamics"),
        ]
    )
    events: list[tuple[str, dict]] = []
    executor = DeepAnalysisExecutor(llm=llm, evidence_tools={"read_note": read_tool})

    result = asyncio.run(
        executor.run(
            problem="问题",
            objective="目标",
            plan=_plan(evidence=True),
            run_id="da-start-once",
            event_sink=lambda event, fields: events.append((event, fields)),
        )
    )

    start_ids = [fields["stage_id"] for event, fields in events if event == "stage.start"]
    assert start_ids == ["scope", "dynamics"]
    assert [item.stage_id for item in result.stages] == ["scope", "dynamics"]
    model_summaries = [fields["summary"] for event, fields in events if event == "stage.model_done"]
    assert model_summaries == [
        "本轮计划调用工具：read_note。",
        "已提交本阶段结构化结果，正在校验。",
        "已提交本阶段结构化结果，正在校验。",
    ]


def test_last_allowed_stage_turn_is_reserved_for_structured_submission() -> None:
    read_tool = _ReadTool()
    llm = _FakeLlm(
        [
            *[
                _evidence_call_message(
                    "read_note",
                    {"path": f"evidence-{index}.md"},
                    call_id=f"evidence-{index}",
                )
                for index in range(2)
            ],
            _submit_message("scope"),
            _submit_message("dynamics"),
        ]
    )

    result = asyncio.run(
        DeepAnalysisExecutor(llm=llm, evidence_tools={"read_note": read_tool}).run(
            problem="问题", objective="目标", plan=_plan(evidence=True)
        )
    )

    assert result.artifact.partial is False
    assert result.tool_calls == 2
    assert llm.bound_tool_names[2] == [SystemsThinkingStageOutput.__name__]
    assert "最后一次模型回合" in llm.calls[2][-1].content


def test_evidence_tool_call_is_native() -> None:
    read_tool = _ReadTool()
    llm = _FakeLlm(
        [
            _evidence_call_message("read_note", {"path": "a.md"}),
            _submit_message("scope"),
            _submit_message("dynamics"),
        ]
    )
    events: list[tuple[str, dict]] = []
    executor = DeepAnalysisExecutor(llm=llm, evidence_tools={"read_note": read_tool})

    result = asyncio.run(
        executor.run(
            problem="问题",
            objective="目标",
            plan=_plan(evidence=True),
            run_id="da-evidence",
            event_sink=lambda event, fields: events.append((event, fields)),
        )
    )

    assert result.evidence_rounds == 1
    assert result.tool_calls == 1
    assert read_tool.calls == [{"path": "a.md"}]
    assert [item.stage_id for item in result.stages] == ["scope", "dynamics"]
    model_events = [(event, fields) for event, fields in events if event.startswith("stage.model_")]
    assert [event for event, _ in model_events] == [
        "stage.model_start",
        "stage.model_done",
        "stage.model_start",
        "stage.model_done",
        "stage.model_start",
        "stage.model_done",
    ]
    assert model_events[0][1]["interaction_id"] == "scope:model:1"
    evidence_events = [(event, fields) for event, fields in events if event.startswith("evidence.")]
    assert [event for event, _ in evidence_events] == ["evidence.start", "evidence.done"]
    assert evidence_events[0][1] == {
        "operation": "evidence",
        "stage_id": "scope",
        "interaction_id": "scope:tool:1:1",
        "turn": 1,
        "tool_name": "read_note",
        "input": {"path": "a.md"},
    }
    assert evidence_events[1][1]["output"] == "留存从 30% 降至 20%"


def test_tool_provider_refreshes_after_on_demand_pack_load() -> None:
    class _DynamicTool:
        def __init__(self, name: str, result: str) -> None:
            self.name = name
            self.result = result
            self.calls: list[dict] = []

        async def ainvoke(self, arguments):
            self.calls.append(arguments)
            return self.result

    loader = _DynamicTool("load_tool_pack", "logic 已加载")
    solver = _DynamicTool("solve_with_z3", "sat: x = 1")
    state = {"logic_loaded": False}

    def provider() -> dict[str, object]:
        tools: dict[str, object] = {"load_tool_pack": loader}
        if state["logic_loaded"]:
            tools["solve_with_z3"] = solver
        return tools

    async def invoke(tool, arguments):
        result = await tool.ainvoke(arguments)
        if tool.name == "load_tool_pack":
            state["logic_loaded"] = True
        return result

    llm = _FakeLlm(
        [
            _evidence_call_message("load_tool_pack", {"pack_id": "logic"}, "load-logic"),
            _evidence_call_message("solve_with_z3", {"code": "x = 1"}, "solve-logic"),
            _submit_message("scope"),
            _submit_message("dynamics"),
        ]
    )
    executor = DeepAnalysisExecutor(
        llm=llm,
        tool_provider=provider,
        tool_invoker=invoke,
        tool_guidance_provider=lambda: "logic — Z3 约束求解",
    )

    result = asyncio.run(
        executor.run(problem="约束是否一致？", objective="形式化验证", plan=_plan(evidence=True))
    )

    assert result.artifact.partial is False
    assert loader.calls == [{"pack_id": "logic"}]
    assert solver.calls == [{"code": "x = 1"}]
    assert "solve_with_z3" not in llm.bound_tool_names[0]
    assert "solve_with_z3" in llm.bound_tool_names[1]
    first_payload = json.loads(llm.calls[0][-1].content)
    assert first_payload["tool_guidance"] == "logic — Z3 约束求解"


def test_stage_without_recognized_tool_call_is_nudged_and_retried() -> None:
    # A model turn that neither submits SystemsThinkingStageOutput nor calls a bound
    # evidence tool must not be treated as "stage complete" -- the executor
    # nudges it and gives it another turn instead of fabricating a result.
    read_tool = _ReadTool()
    llm = _FakeLlm(
        [
            AIMessage(content="我先想一下，暂时不调用任何工具。", tool_calls=[]),
            _submit_message("scope"),
            _submit_message("dynamics"),
        ]
    )
    executor = DeepAnalysisExecutor(llm=llm, evidence_tools={"read_note": read_tool})

    result = asyncio.run(
        executor.run(problem="问题", objective="目标", plan=_plan(), run_id="da-nudge")
    )

    assert [item.stage_id for item in result.stages] == ["scope", "dynamics"]
    assert result.artifact.partial is False
    assert read_tool.calls == []


def test_unrecognized_tool_call_still_gets_a_tool_message_and_retries() -> None:
    # Regression test: a real DeepSeek run returned a tool_call for a tool name
    # that was not in the currently bound evidence tools. Silently dropping it
    # (instead of answering it with a ToolMessage) left the conversation history
    # with an assistant tool_calls message missing a reply, which DeepSeek then
    # rejected on the next turn with "insufficient tool messages following
    # tool_calls message" (HTTP 400).
    read_tool = _ReadTool()
    llm = _FakeLlm(
        [
            _evidence_call_message("product_analytics_db", {"metric": "retention"}),
            _submit_message("scope"),
            _submit_message("dynamics"),
        ]
    )
    executor = DeepAnalysisExecutor(llm=llm, evidence_tools={"read_note": read_tool})

    result = asyncio.run(
        executor.run(problem="问题", objective="目标", plan=_plan(), run_id="da-unknown-tool")
    )

    assert [item.stage_id for item in result.stages] == ["scope", "dynamics"]
    assert result.artifact.partial is False
    assert result.tool_calls == 0
    assert read_tool.calls == []


def test_invalid_tool_call_gets_matching_tool_message_before_retry() -> None:
    invalid = AIMessage(
        content="提交阶段结果",
        invalid_tool_calls=[
            {
                "name": SystemsThinkingStageOutput.__name__,
                "args": "{bad json",
                "id": "invalid-submit",
                "error": "JSON arguments are invalid",
            }
        ],
    )
    llm = _FakeLlm([invalid, _submit_message("scope"), _submit_message("dynamics")])

    result = asyncio.run(
        DeepAnalysisExecutor(llm=llm).run(
            problem="问题",
            objective="目标",
            plan=_plan(),
            run_id="da-invalid-call",
        )
    )

    assert result.artifact.partial is False
    retry_history = llm.calls[1]
    assert any(
        isinstance(message, ToolMessage) and message.tool_call_id == "invalid-submit"
        for message in retry_history
    )


def test_unparsed_raw_tool_call_gets_matching_tool_message_before_retry() -> None:
    raw_call = {
        "id": "raw-submit",
        "type": "function",
        "function": {"name": SystemsThinkingStageOutput.__name__, "arguments": "{bad json"},
    }
    raw_only = AIMessage(
        content="",
        additional_kwargs={"tool_calls": [raw_call]},
    ).model_copy(update={"invalid_tool_calls": []})
    llm = _FakeLlm([raw_only, _submit_message("scope"), _submit_message("dynamics")])

    result = asyncio.run(
        DeepAnalysisExecutor(llm=llm).run(
            problem="问题",
            objective="目标",
            plan=_plan(),
            run_id="da-raw-call",
        )
    )

    assert result.artifact.partial is False
    retry_history = llm.calls[1]
    assert any(
        isinstance(message, ToolMessage) and message.tool_call_id == "raw-submit"
        for message in retry_history
    )


def test_mixed_valid_and_invalid_tool_calls_are_all_answered() -> None:
    read_tool = _ReadTool()
    mixed = AIMessage(
        content="",
        tool_calls=[{"name": "read_note", "args": {"path": "a.md"}, "id": "valid-read"}],
        invalid_tool_calls=[
            {
                "name": SystemsThinkingStageOutput.__name__,
                "args": "{bad json",
                "id": "invalid-submit",
                "error": "JSON arguments are invalid",
            }
        ],
    )
    llm = _FakeLlm([mixed, _submit_message("scope"), _submit_message("dynamics")])

    result = asyncio.run(
        DeepAnalysisExecutor(llm=llm, evidence_tools={"read_note": read_tool}).run(
            problem="问题",
            objective="目标",
            plan=_plan(evidence=True),
            run_id="da-mixed-calls",
        )
    )

    assert result.artifact.partial is False
    retry_history = llm.calls[1]
    answered_ids = {
        message.tool_call_id for message in retry_history if isinstance(message, ToolMessage)
    }
    assert answered_ids == {"valid-read", "invalid-submit"}
    assert read_tool.calls == [{"path": "a.md"}]


def test_tool_call_without_id_is_removed_before_retry() -> None:
    missing_id = AIMessage(
        content="",
        additional_kwargs={
            "tool_calls": [
                {
                    "type": "function",
                    "function": {"name": SystemsThinkingStageOutput.__name__, "arguments": "{bad json"},
                }
            ]
        },
    )
    llm = _FakeLlm([missing_id, _submit_message("scope"), _submit_message("dynamics")])

    result = asyncio.run(
        DeepAnalysisExecutor(llm=llm).run(
            problem="问题",
            objective="目标",
            plan=_plan(),
            run_id="da-missing-id",
        )
    )

    assert result.artifact.partial is False
    retry_history = llm.calls[1]
    sanitized = next(message for message in retry_history if isinstance(message, AIMessage))
    assert sanitized.tool_calls == []
    assert sanitized.invalid_tool_calls == []
    assert "tool_calls" not in sanitized.additional_kwargs
    assert any(
        isinstance(message, HumanMessage) and "缺少 tool_call_id" in str(message.content)
        for message in retry_history
    )


def test_stage_rejects_nested_stage_output_and_self_corrects() -> None:
    # Strongly-typed stage output rejects a nested dict where a string or
    # string list is expected, and returns the submission to the model for
    # self-correction instead of silently coercing it into the artifact.
    nested = _submit_message(
        "scope",
        system_boundary={"name": "产品生态", "description": "用户、创作者与推荐系统"},
    )
    events: list[tuple[str, dict]] = []
    executor = DeepAnalysisExecutor(
        llm=_FakeLlm([nested, _submit_message("scope"), _submit_message("dynamics")])
    )

    result = asyncio.run(
        executor.run(
            problem="问题",
            objective="目标",
            plan=_plan(),
            run_id="da-normalize",
            event_sink=lambda event, fields: events.append((event, fields)),
        )
    )

    assert result.artifact.partial is False
    assert any(event == "stage.retry" for event, _ in events)
    assert result.artifact.method_output.system_boundary == "目标用户和最近一个月"


def test_stage_can_opt_into_more_turns_within_global_model_budget() -> None:
    read_tool = _ReadTool()
    llm = _FakeLlm(
        [
            *[
                _evidence_call_message(
                    "read_note",
                    {"path": f"note-{index}.md"},
                    call_id=f"evidence-{index}",
                )
                for index in range(7)
            ],
            _submit_message("scope"),
            _submit_message("dynamics"),
        ]
    )
    executor = DeepAnalysisExecutor(
        llm=llm,
        evidence_tools={"read_note": read_tool},
        max_stage_model_turns=8,
        max_model_calls=10,
    )

    result = asyncio.run(
        executor.run(problem="问题", objective="目标", plan=_plan(evidence=True))
    )

    assert result.artifact.partial is False
    assert result.evidence_rounds == 7
    assert result.tool_calls == 7
    assert len(read_tool.calls) == 7


def test_invalid_stage_submission_is_returned_to_agent_for_self_correction() -> None:
    invalid = AIMessage(
        content="",
        tool_calls=[
            {
                "name": SystemsThinkingStageOutput.__name__,
                "args": {"facts": ["缺少 summary"]},
                "id": "invalid-submit",
            }
        ],
    )
    llm = _FakeLlm(
        [invalid, _submit_message("scope"), _submit_message("dynamics")]
    )
    events: list[tuple[str, dict]] = []

    result = asyncio.run(
        DeepAnalysisExecutor(llm=llm).run(
            problem="问题",
            objective="目标",
            plan=_plan(),
            event_sink=lambda event, fields: events.append((event, fields)),
        )
    )

    assert result.artifact.partial is False
    assert [item.stage_id for item in result.stages] == ["scope", "dynamics"]
    assert any(event == "stage.retry" for event, _ in events)


def test_evidence_tool_failure_does_not_crash_analysis() -> None:
    class _FailingTool:
        name = "read_excel"

        async def ainvoke(self, _args):
            raise ValueError("boom")

    failing_tool = _FailingTool()
    llm = _FakeLlm(
        [
            _evidence_call_message("read_excel", {"file_path": "data.xlsx"}),
            _submit_message("scope"),
            _submit_message("dynamics"),
        ]
    )
    executor = DeepAnalysisExecutor(llm=llm, evidence_tools={"read_excel": failing_tool})

    result = asyncio.run(
        executor.run(problem="问题", objective="目标", plan=_plan(evidence=True), run_id="da-fail")
    )

    assert result.artifact.partial is False
    assert len(result.evidence) == 0
    assert result.tool_calls == 1
    assert [item.stage_id for item in result.stages] == ["scope", "dynamics"]


class _FakeSynthesisLlm:
    def __init__(self, output: str) -> None:
        self.output = output
        self.calls: list[Any] = []

    async def ainvoke(self, messages):
        self.calls.append(messages)
        return AIMessage(content=self.output)


def test_tool_concurrency_and_caching() -> None:
    invoked_args = []

    class _SlowTool:
        name = "fetch_data"

        async def ainvoke(self, args):
            invoked_args.append(args)
            await asyncio.sleep(0.01)
            return f"result for {args.get('key')}"

    tool = _SlowTool()
    call_1 = AIMessage(
        content="",
        tool_calls=[
            {"name": "fetch_data", "args": {"key": "A"}, "id": "c1"},
            {"name": "fetch_data", "args": {"key": "B"}, "id": "c2"},
        ],
    )
    call_2 = AIMessage(
        content="",
        tool_calls=[
            {"name": "fetch_data", "args": {"key": "A"}, "id": "c3"},
        ],
    )
    llm = _FakeLlm([call_1, call_2, _submit_message("scope"), _submit_message("dynamics")])
    events = []
    executor = DeepAnalysisExecutor(
        llm=llm,
        evidence_tools={"fetch_data": tool},
    )
    result = asyncio.run(
        executor.run(
            problem="问题",
            objective="目标",
            plan=_plan(evidence=True),
            event_sink=lambda ev, fields: events.append((ev, fields)),
        )
    )
    assert result.artifact.partial is False
    # key=A should only be invoked once by tool.ainvoke, second time was cache hit!
    assert invoked_args == [{"key": "A"}, {"key": "B"}]
    assert len(result.evidence) == 3
    # Check that the 3rd evidence call had duration 0 (cache hit)
    done_events = [f for ev, f in events if ev == "evidence.done" and f.get("tool_name") == "fetch_data"]
    assert len(done_events) == 3
    assert done_events[2]["duration_ms"] == 0.0


def test_llm_enhanced_synthesis() -> None:
    synthesis_llm = _FakeSynthesisLlm("这是通过 LLM 深度综合得出的跨阶段系统性结论，明确了核心原因与机制。")
    llm = _FakeLlm([_submit_message("scope"), _submit_message("dynamics")])
    events = []
    executor = DeepAnalysisExecutor(
        llm=llm,
        synthesis_llm=synthesis_llm,
    )
    result = asyncio.run(
        executor.run(
            problem="为什么指标下滑",
            objective="深入定位系统动态原因",
            plan=_plan(),
            event_sink=lambda ev, f: events.append((ev, f)),
        )
    )
    assert result.artifact.partial is False
    assert result.artifact.conclusion == "这是通过 LLM 深度综合得出的跨阶段系统性结论，明确了核心原因与机制。"
    assert len(synthesis_llm.calls) == 1
    synthesis_done = [f for ev, f in events if ev == "synthesis.done"]
    assert len(synthesis_done) == 1
    assert synthesis_done[0]["mode"] == "llm_enhanced"
    assert synthesis_done[0]["model_calls_used"] == 1
