import asyncio
import json

from langchain_core.tools import StructuredTool

from inknote_agent.agents import research_agent
from inknote_agent.deep_analysis import tool as deep_analysis_tool_module
from inknote_agent.deep_analysis.tool import (
    DEEP_ANALYSIS_EXCLUDED_TOOL_NAMES,
    DeepAnalysisRunGuard,
    _deep_analysis_active,
    build_deep_analysis_tool,
    select_deep_analysis_tools,
)
from inknote_agent.deep_analysis.method_registry import FIRST_PRINCIPLES_SPEC
from inknote_agent.deep_analysis.method_selector import MethodSelection
from inknote_agent.plans.executor import _build_executor_tools
from inknote_agent.memory.tool_execution import ToolExecutionLedger


def _dummy(name: str) -> StructuredTool:
    def invoke(**_kwargs):
        return name

    return StructuredTool.from_function(func=invoke, name=name, description=name)


def test_tool_selection_inherits_parent_surface_and_only_excludes_role_tools() -> None:
    tools = [
        _dummy("read_note"),
        _dummy("get_project_map"),
        _dummy("create_note"),
        _dummy("edit_note"),
        _dummy("shell_exec"),
        _dummy("python_repl"),
        _dummy("playwright_interact"),
        _dummy("load_tool_pack"),
        _dummy("create_handwriting_note"),
        _dummy("create_plan"),
        _dummy("run_deep_analysis"),
    ]
    selected = select_deep_analysis_tools(tools)

    assert set(selected) == {
        "read_note",
        "get_project_map",
        "create_note",
        "edit_note",
        "shell_exec",
        "python_repl",
        "playwright_interact",
        "load_tool_pack",
    }
    assert {"run_deep_analysis", "create_handwriting_note", "create_plan"} <= (
        DEEP_ANALYSIS_EXCLUDED_TOOL_NAMES
    )


def test_deep_analysis_is_full_chat_only() -> None:
    full_names = {tool.name for tool in research_agent._build_tools("deep-analysis-test")}
    light_names = {tool.name for tool in research_agent._build_light_tools()}
    tiny_names = {tool.name for tool in research_agent._build_tiny_tools()}
    plan_names = {tool.name for tool in _build_executor_tools()}

    assert "run_deep_analysis" in full_names
    assert "run_deep_analysis" not in light_names
    assert "run_deep_analysis" not in tiny_names
    assert "run_deep_analysis" not in plan_names


def test_parent_tool_surface_refreshes_from_request_local_pack_state() -> None:
    _, pack_state = research_agent._set_request_tool_state(
        vault_path="",
        tier="full",
    )
    before = {
        tool.name
        for tool in research_agent._build_full_parent_tools(
            "deep-analysis-pack-refresh", pack_state["loaded_ids"]
        )
    }

    output = research_agent.load_tool_pack.invoke({"pack_id": "logic"})
    after = {
        tool.name
        for tool in research_agent._build_full_parent_tools(
            "deep-analysis-pack-refresh", pack_state["loaded_ids"]
        )
    }

    assert "tool_pack_loaded: logic" in output
    assert "solve_with_z3" not in before
    assert "solve_with_z3" in after


def test_nested_tool_invoker_uses_parent_auth_policy(monkeypatch) -> None:
    events: list[tuple[str, dict]] = []

    async def approve(_request_id: str) -> bool:
        return True

    monkeypatch.setattr(research_agent, "request_auth", approve)
    result = asyncio.run(
        research_agent._invoke_tool_with_parent_policy(
            _dummy("playwright_interact"),
            {"url": "https://example.com", "actions": []},
            session_id="deep-analysis-auth",
            auth_event_sink=lambda event, fields: events.append((event, fields)),
        )
    )

    assert result == "playwright_interact"
    assert events[0][0] == "auth_required"
    assert events[0][1]["name"] == "playwright_interact"


def test_nested_tool_invoker_records_deep_execution(monkeypatch) -> None:
    captured: dict = {}

    def capture_builder(bound_tools, **kwargs):
        captured.update(kwargs)
        return _dummy("run_deep_analysis")

    monkeypatch.setattr(
        deep_analysis_tool_module,
        "build_deep_analysis_tool",
        capture_builder,
    )
    ledger = ToolExecutionLedger()
    research_agent._build_tools(
        "deep-analysis-ledger",
        tool_execution_ledger=ledger,
    )

    result = asyncio.run(captured["tool_invoker"](_dummy("search_arxiv"), {}))

    assert result == "search_arxiv"
    records = ledger.snapshot()
    assert len(records) == 1
    assert records[0].name == "search_arxiv"
    assert records[0].source == "deep_analysis"
    assert records[0].status == "success"


class _Planner:
    last_model_calls = 1

    async def build_plan(self, **_kwargs):
        return _Plan()


class _Plan:
    selection_reason = "测试计划"
    stages: list = []


class _Artifact:
    method = "systems_thinking"
    conclusion = "供给与互动存在可能的强化关系"
    unresolved_questions = ["时间顺序是否成立"]
    coverage = {}
    stop_reason = None

    def model_dump(self, **_kwargs):
        return {
            "method": self.method,
            "conclusion": self.conclusion,
            "unresolved_questions": self.unresolved_questions,
        }


class _Result:
    run_id = "da-tool"
    artifact = _Artifact()
    stages: list = []
    evidence: list = []
    model_calls = 4
    tool_calls = 1
    evidence_rounds = 0
    elapsed_seconds = 0.25


class _Executor:
    async def run(self, **_kwargs):
        return _Result()


class _FirstPrinciplesArtifact(_Artifact):
    method = "first_principles"


class _FirstPrinciplesExecutor(_Executor):
    async def run(self, **kwargs):
        result = _Result()
        result.run_id = kwargs["run_id"]
        result.artifact = _FirstPrinciplesArtifact()
        result.plan = kwargs["plan"]
        return result


class _FixedSelector:
    def __init__(self, selection: MethodSelection) -> None:
        self.selection = selection

    async def select(self, **_kwargs) -> MethodSelection:
        return self.selection

    def explicit(self, spec) -> MethodSelection:
        return MethodSelection(
            spec=spec,
            source="explicit",
            selection_reason="用户显式指定主方法",
            candidate_methods=(spec.id,),
            confidence=1.0,
        )


class _VisibleExecutor:
    async def run(self, **kwargs):
        event_sink = kwargs["event_sink"]
        event_sink(
            "stage.model_start",
            {
                "stage_id": "scope",
                "interaction_id": "scope:model:1",
                "turn": 1,
                "model_call_index": 2,
            },
        )
        event_sink(
            "stage.thought",
            {
                "stage_id": "scope",
                "interaction_id": "scope:model:1",
                "content": "A" * 600,
            },
        )
        event_sink(
            "stage.model_done",
            {
                "stage_id": "scope",
                "interaction_id": "scope:model:1",
                "turn": 1,
                "model_call_index": 2,
                "duration_ms": 12.5,
                "summary": "本轮计划调用工具：read_note。",
            },
        )
        event_sink(
            "evidence.start",
            {
                "stage_id": "scope",
                "interaction_id": "scope:tool:1:1",
                "turn": 1,
                "tool_name": "read_note",
                "input": {"path": "a.md", "authorization": "secret"},
            },
        )
        event_sink(
            "evidence.done",
            {
                "stage_id": "scope",
                "interaction_id": "scope:tool:1:1",
                "turn": 1,
                "tool_name": "read_note",
                "output": "笔记摘要",
                "duration_ms": 3.0,
            },
        )
        return _Result()


def test_tool_returns_compact_artifact_for_parent_react() -> None:
    tool = build_deep_analysis_tool([], planner=_Planner(), executor=_Executor())
    raw = asyncio.run(
        tool.ainvoke(
            {
                "problem": "为什么留存下降？",
                "objective": "找到系统性原因",
                "method": "auto",
            }
        )
    )
    payload = json.loads(raw)

    assert payload["ok"] is True
    assert payload["method"] == "systems_thinking"
    assert payload["artifact"]["conclusion"]
    assert payload["usage"] == {"model_calls": 4, "tool_calls": 1, "elapsed_seconds": 0.25}


def test_tool_with_supporting_lenses_emits_events_and_preserves_lens_outputs() -> None:
    from inknote_agent.deep_analysis.models import (
        AnalysisPlan,
        AnalysisStrategy,
        PlannedStage,
        StageExitCondition,
    )

    class _LensPlanner:
        last_model_calls = 1

        async def build_plan(self, **_kwargs):
            return AnalysisPlan(
                primary_method="systems_thinking",
                selection_reason="测试系统思考",
                stages=[
                    PlannedStage(
                        id="design",
                        title="干预设计",
                        objective="设计干预杠杆",
                        method_phases=["design_interventions"],
                        questions=["干预点？"],
                        strategy=AnalysisStrategy.SEQUENTIAL,
                        depends_on=[],
                        expected_output="干预产物",
                        exit_condition=StageExitCondition.OBJECTIVE_SATISFIED,
                    )
                ],
                expected_artifact="系统产物",
            )

    events = []
    tool = build_deep_analysis_tool(
        [],
        planner=_LensPlanner(),
        executor=_Executor(),
        stream_event_sink=lambda event, fields: events.append((event, fields)),
    )
    raw = asyncio.run(
        tool.ainvoke(
            {
                "problem": "论点审查",
                "objective": "系统性分析",
                "method": "systems_thinking",
                "supporting_lenses": ["premortem"],
            }
        )
    )
    payload = json.loads(raw)
    assert payload["ok"] is True
    event_types = [e[0] for e in events]
    assert "deep_analysis_start" in event_types
    assert "deep_analysis_plan" in event_types
    assert "deep_analysis_complete" in event_types

    start_event = next(e[1] for e in events if e[0] == "deep_analysis_start")
    assert start_event["supporting_lenses"] == ["premortem"]

    plan_event = next(e[1] for e in events if e[0] == "deep_analysis_plan")
    assert plan_event["supporting_lenses"] == ["premortem"]

    complete_event = next(e[1] for e in events if e[0] == "deep_analysis_complete")
    assert complete_event["supporting_lenses"] == ["premortem"]



def test_auto_method_selection_reaches_planner_executor_parent_result_and_trace(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("INKNOTE_APP_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("INKNOTE_PROJECT_ID", "t")
    captured: dict = {}

    class _CapturingPlanner(_Planner):
        async def build_plan(self, **kwargs):
            captured["planner_spec"] = kwargs["spec"]
            return _Plan()

    class _CapturingExecutor(_FirstPrinciplesExecutor):
        async def run(self, **kwargs):
            captured["executor_spec"] = kwargs["spec"]
            return await super().run(**kwargs)

    selection = MethodSelection(
        spec=FIRST_PRINCIPLES_SPEC,
        source="structured:function_calling",
        selection_reason="固定约束下需从基础事实重构",
        candidate_methods=("systems_thinking", "first_principles"),
        confidence=0.91,
    )
    events: list[tuple[str, dict]] = []
    tool = build_deep_analysis_tool(
        [],
        planner=_CapturingPlanner(),
        executor=_CapturingExecutor(),
        method_selector=_FixedSelector(selection),
        trace_vault_path=str(tmp_path),
        stream_event_sink=lambda event, fields: events.append((event, fields)),
    )

    payload = json.loads(
        asyncio.run(tool.ainvoke({"problem": "固定预算下重构方案", "objective": "分析", "method": "auto"}))
    )

    assert payload["ok"] is True
    assert payload["method"] == "first_principles"
    assert payload["method_selection"]["selected_method"] == "first_principles"
    assert captured["planner_spec"] is FIRST_PRINCIPLES_SPEC
    assert captured["executor_spec"] is FIRST_PRINCIPLES_SPEC
    assert events[0][0] == "deep_analysis_start"
    assert events[0][1]["selection_source"] == "structured:function_calling"
    trace_path = next((tmp_path / "projects" / "t" / "scratch" / "run-traces").glob("*.json"))
    trace_payload = json.loads(trace_path.read_text(encoding="utf-8"))
    assert trace_payload["events"][0]["selected_method"] == "first_principles"


def test_tool_rejects_unknown_method_from_registry() -> None:
    tool = build_deep_analysis_tool([], planner=_Planner(), executor=_Executor())

    payload = json.loads(
        asyncio.run(tool.ainvoke({"problem": "复杂问题", "objective": "分析", "method": "unknown"}))
    )

    assert payload["ok"] is False
    assert payload["available_methods"] == ["systems_thinking", "first_principles", "critical_thinking"]


def test_tool_emits_safe_visible_lifecycle_events() -> None:
    events = []
    tool = build_deep_analysis_tool(
        [],
        planner=_Planner(),
        executor=_Executor(),
        parent_run_id="parent-visible",
        stream_event_sink=lambda event, fields: events.append((event, fields)),
    )

    payload = json.loads(
        asyncio.run(tool.ainvoke({"problem": "复杂问题", "objective": "分析"}))
    )

    assert payload["ok"] is True
    assert [event for event, _ in events] == [
        "deep_analysis_start",
        "deep_analysis_plan",
        "deep_analysis_complete",
    ]
    assert events[0][1]["run_id"].startswith("da-")
    assert events[0][1]["parent_run_id"] == "parent-visible"
    assert events[1][1]["model_calls_used"] == 1
    assert events[-1][1]["status"] == "completed"


def test_tool_forwards_safe_model_and_evidence_interaction_events() -> None:
    events = []
    tool = build_deep_analysis_tool(
        [],
        planner=_Planner(),
        executor=_VisibleExecutor(),
        stream_event_sink=lambda event, fields: events.append((event, fields)),
    )

    payload = json.loads(
        asyncio.run(tool.ainvoke({"problem": "复杂问题", "objective": "分析"}))
    )

    assert payload["ok"] is True
    visible = {event: fields for event, fields in events}
    assert "deep_analysis_model_start" in visible
    assert "deep_analysis_model_complete" in visible
    assert "deep_analysis_evidence_needed" in visible
    assert "deep_analysis_evidence_complete" in visible
    assert visible["deep_analysis_evidence_needed"]["input"] == {
        "path": "a.md",
        "authorization": "[REDACTED]",
    }
    assert visible["deep_analysis_model_complete"]["summary"] == "本轮计划调用工具：read_note。"
    assert visible["deep_analysis_thought"]["interaction_id"] == "scope:model:1"
    assert visible["deep_analysis_thought"]["content"] == "A" * 600


def test_tool_emits_visible_error_terminal_event() -> None:
    events = []
    tool = build_deep_analysis_tool(
        [],
        planner=_FailingPlanner(),
        executor=_Executor(),
        stream_event_sink=lambda event, fields: events.append((event, fields)),
    )

    payload = json.loads(
        asyncio.run(tool.ainvoke({"problem": "复杂问题", "objective": "分析"}))
    )

    assert payload["ok"] is False
    assert events[-1][0] == "deep_analysis_error"
    assert events[-1][1]["status"] == "error"


class _FailingPlanner:
    async def build_plan(self, **_kwargs):
        raise ValueError("invalid plan")


def test_subrun_failure_is_returned_to_parent_instead_of_raised() -> None:
    tool = build_deep_analysis_tool([], planner=_FailingPlanner(), executor=_Executor())
    raw = asyncio.run(
        tool.ainvoke({"problem": "复杂问题", "objective": "分析原因"})
    )
    payload = json.loads(raw)

    assert payload["ok"] is False
    assert payload["run_id"].startswith("da-")
    assert payload["error"] == "invalid plan"
    assert payload["fallback"] == "continue_parent_react"


def test_same_parent_guard_allows_only_one_subrun() -> None:
    guard = DeepAnalysisRunGuard()
    tool = build_deep_analysis_tool(
        [], planner=_Planner(), executor=_Executor(), guard=guard
    )

    async def scenario():
        first = await tool.ainvoke({"problem": "复杂问题", "objective": "分析"})
        second = await tool.ainvoke({"problem": "新问题", "objective": "再次分析"})
        return json.loads(first), json.loads(second)

    first, second = asyncio.run(scenario())
    assert first["ok"] is True
    assert second == {"ok": False, "error": "deep_analysis_already_run_for_parent"}


class _FlakyPlanner:
    last_model_calls = 1

    def __init__(self) -> None:
        self.calls = 0

    async def build_plan(self, **_kwargs):
        self.calls += 1
        if self.calls == 1:
            raise ValueError("temporary provider format error")
        return "plan"


def test_failed_subrun_releases_guard_for_one_bounded_retry() -> None:
    planner = _FlakyPlanner()
    tool = build_deep_analysis_tool([], planner=planner, executor=_Executor())

    async def scenario():
        first = json.loads(
            await tool.ainvoke({"problem": "复杂问题", "objective": "分析"})
        )
        second = json.loads(
            await tool.ainvoke({"problem": "复杂问题", "objective": "重试"})
        )
        third = json.loads(
            await tool.ainvoke({"problem": "复杂问题", "objective": "再次重试"})
        )
        return first, second, third

    first, second, third = asyncio.run(scenario())
    assert first["ok"] is False
    assert second["ok"] is True
    assert third == {"ok": False, "error": "deep_analysis_already_run_for_parent"}


def test_recursive_subrun_is_denied() -> None:
    tool = build_deep_analysis_tool([], planner=_Planner(), executor=_Executor())

    async def scenario():
        token = _deep_analysis_active.set(True)
        try:
            return json.loads(
                await tool.ainvoke({"problem": "复杂问题", "objective": "分析"})
            )
        finally:
            _deep_analysis_active.reset(token)

    assert asyncio.run(scenario()) == {
        "ok": False,
        "error": "deep_analysis_recursion_denied",
    }


class _WaitingPlanner:
    last_model_calls = 0

    def __init__(self) -> None:
        self.started = asyncio.Event()
        self.cancelled = False

    async def build_plan(self, **_kwargs):
        self.started.set()
        try:
            await asyncio.Future()
        except asyncio.CancelledError:
            self.cancelled = True
            raise


def test_parent_cancellation_propagates_into_subrun_and_is_traced(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("INKNOTE_APP_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("INKNOTE_PROJECT_ID", "t")
    async def scenario():
        planner = _WaitingPlanner()
        tool = build_deep_analysis_tool(
            [],
            planner=planner,
            executor=_Executor(),
            trace_vault_path=str(tmp_path),
            parent_run_id="parent-cancel",
        )
        task = asyncio.create_task(
            tool.ainvoke({"problem": "复杂问题", "objective": "分析"})
        )
        await planner.started.wait()
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        return planner.cancelled

    assert asyncio.run(scenario()) is True
    traces = list(
        (tmp_path / "projects" / "t" / "scratch" / "run-traces").glob(
            "deep-analysis-*.json"
        )
    )
    assert len(traces) == 1
    payload = json.loads(traces[0].read_text(encoding="utf-8"))
    assert payload["status"] == "cancelled"
    assert payload["parent_run_id"] == "parent-cancel"


def test_deep_analysis_routing_lives_in_tool_description_not_base_prompt() -> None:
    tool = next(
        item
        for item in research_agent._build_tools("deep-analysis-description-test")
        if item.name == "run_deep_analysis"
    )

    assert "复杂、模糊、多因素因果" in tool.description
    assert "简单事实查询" in tool.description
    assert "run_deep_analysis" not in research_agent._SYSTEM_PROMPT
