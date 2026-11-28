import pytest

from tlb_agent.presentations.schema import Draft, Manifest, check_schema, relative_path


def test_main_and_voice_export_object_args_without_langchain_reserved_alias():
    from langchain_core.utils.function_calling import convert_to_openai_tool
    from tlb_agent.tools.presentation import presentation
    from tlb_agent.voice.read_tools import tool_schemas

    main = convert_to_openai_tool(presentation)["function"]["parameters"]
    voice = next(tool["function"]["parameters"] for tool in tool_schemas(include_presentation=True)
                 if tool["function"]["name"] == "presentation")
    for schema in (main, voice):
        assert set(schema["properties"]) == {"action", "args"}
        assert schema["properties"]["args"]["type"] == "object"
        assert "act" in schema["properties"]["action"]["enum"]
        assert "expected_state_seq" in schema["properties"]["args"]["description"]
        assert "for_action" in schema["properties"]["args"]["description"]


@pytest.mark.parametrize("field,value", [("expected_state_seq", False), ("expected_state_seq", "0"),
                                         ("revision", True), ("revision", 1.5)])
def test_act_contract_preserves_integer_state_and_revision_checks(field, value):
    from tlb_agent.presentations.tools import ActArguments

    arguments = {"result_id": "a" * 32, "revision": 1, "operation": "set_value", "args": {"value": 2},
                 "expected_state_seq": 0, "request_id": "set-1"}
    assert ActArguments.model_validate(arguments).expected_state_seq == 0
    arguments[field] = value
    with pytest.raises(ValueError):
        ActArguments.model_validate(arguments)


def test_main_tool_normal_entry_point_loads_shared_skill_and_checks_act(tmp_path, monkeypatch):
    import asyncio
    import json
    from tlb_agent.tools.presentation import presentation
    from tlb_agent.skills_loader import load_builtin_skill_prompt

    monkeypatch.setenv("TRILOBITE_DATA_DIR", str(tmp_path))
    config = {"configurable": {"session_id": "contract-probe"}}

    async def exercise():
        # Exercise LangChain parsing and function invocation, including omitted defaults.
        for arguments in ({"action": "describe", "args": {}}, {"action": "describe"}):
            loaded = json.loads(await presentation.ainvoke(arguments, config=config))
            assert loaded["ok"] and loaded["skill"]["id"] == "presentation-authoring"
            assert loaded["guidance"] == load_builtin_skill_prompt("presentation-authoring")
        failed = json.loads(await presentation.ainvoke({"action": "act", "args": {
            "action": "focus_elements", "ids": ["f1", "f2"]}}, config=config))
        assert not failed["ok"]
        assert failed["error"] == "invalid_presentation_arguments"
        assert {"result_id", "revision", "operation", "expected_state_seq", "request_id"} <= set(failed["required_fields"])
        schema = json.loads(await presentation.ainvoke(failed["schema_query"], config=config))
        assert schema["action"] == "act"
        assert set(schema["argument_schema"]["required"]) == set(failed["required_fields"])
        assert "guidance" not in schema
        assert schema["argument_schema"]["properties"]["args"]["type"] == "object"

    asyncio.run(exercise())


def test_main_tool_runs_page_lifecycle_and_link_through_langchain(tmp_path, monkeypatch):
    import asyncio
    import json
    from tlb_agent.core import host_client
    from tlb_agent.presentations import service as service_module
    from tlb_agent.presentations.tools import EXAMPLE
    from tlb_agent.presentations.service import PresentationService
    from tlb_agent.tools.presentation import presentation
    from tlb_agent.voice.results import ResultStore

    monkeypatch.setenv("TRILOBITE_DATA_DIR", str(tmp_path))
    service = PresentationService(tmp_path)
    monkeypatch.setitem(service_module._SERVICES, str(tmp_path), service)
    opened = []

    def show(path, data):
        opened.append((path, data))
        return {"opened": False}

    monkeypatch.setattr(host_client, "_post", show)

    async def validate(package_id, checks):
        return {"package_id": package_id, "checks": len(checks)}

    monkeypatch.setattr(service, "validate", validate)

    async def call(action, args):
        value = json.loads(await presentation.ainvoke({"action": action, "args": args},
            config={"configurable": {"session_id": "contract-page"}}))
        assert value["ok"], value
        return value

    async def exercise():
        draft = await call("draft", EXAMPLE)
        job = {"draft_id": draft["draft_id"]}
        assert (await call("prepare", job))["status"] == "prepared"
        assert (await call("validate", job))["status"] == "validated"
        saved = await call("commit", job)
        reference = {key: saved["result"][key] for key in ("result_id", "revision")}
        result = await call("show", reference)
        assert not result["shown"] and not result["display_requested"]
        link = await call("link", {"title": "来源", "url": "https://example.com/article"})
        assert link["saved"] and not link["shown"]
        assert len(opened) == 2 and all(path == "/presentations/show" for path, _ in opened)
        history = ResultStore(tmp_path).list(thread_id="main:contract-page")
        assert len(history) == 2

    asyncio.run(exercise())


def test_package_contract_is_library_independent_and_rejects_paths():
    source = Draft(title="experiment", manifest=Manifest(), files={"index.html": "<h1>test</h1>"})
    assert source.manifest.dependencies == []
    for path in ("../secret", "/secret", "x/../y", "C:/data", "a\\b", "__presentation/runtime.js"):
        with pytest.raises(ValueError):
            relative_path(path)
    with pytest.raises(ValueError):
        Draft(title="test", manifest=Manifest(), files={"index.html": "x", "deps/library.js": "x"})


def test_bounded_state_and_actions_reject_refs_and_invalid_values():
    schema = {"type": "object", "properties": {"a": {"type": "number", "minimum": -3, "maximum": 3}}, "required": ["a"]}
    check_schema(schema, {"a": 2})
    for value in ({"a": float("nan")}, {"a": 4}, {"a": "2"}, {"a": True}, {"a": 1, "extra": 3}):
        with pytest.raises(ValueError):
            check_schema(schema, value)
    with pytest.raises(ValueError):
        check_schema({"type": "object", "$ref": "https://other.test"}, {})


def test_state_schema_accepts_union_types_and_open_shapes():
    # 联合类型：任一匹配即通过，都不匹配仍按 ValueError 拒绝（不能漏成 TypeError）。
    union = {"type": ["string", "null"]}
    check_schema(union, "x")
    check_schema(union, None)
    with pytest.raises(ValueError):
        check_schema(union, 3)
    with pytest.raises(ValueError):
        check_schema({"type": ["integer", "null"]}, "x")
    # 空 schema（{}）与只有 description 的 schema 表示任意值。
    for loose in ({}, {"description": "any"}):
        check_schema(loose, 5)
        check_schema(loose, [1, {"a": 2}])
        check_schema(loose, None)
    # 只写 properties 不写 type 时对对象按对象语义校验；非对象值不适用（JSON Schema 语义）。
    object_only = {"properties": {"a": {"type": "number"}}, "required": ["a"]}
    check_schema(object_only, {"a": 1})
    check_schema(object_only, [1])
    with pytest.raises(ValueError):
        check_schema(object_only, {"a": "x"})
    with pytest.raises(ValueError):
        check_schema(object_only, {})
    with pytest.raises(ValueError):
        check_schema(dict(object_only, type="object"), [1])


def test_state_schema_array_without_items_accepts_any_elements():
    # 五子棋形态：二维数组 + 可空的 winner。
    schema = {"type": "object",
              "properties": {"board": {"type": "array"}, "winner": {"type": ["string", "null"]}},
              "required": ["board", "winner"]}
    check_schema(schema, {"board": [[0, 1], [2, None]], "winner": None})
    check_schema(schema, {"board": [], "winner": "black"})
    # 声明了 items 时仍需逐元素校验。
    typed = {"type": "array", "items": {"type": "integer"}}
    check_schema(typed, [1, 2])
    with pytest.raises(ValueError):
        check_schema(typed, [1, "2"])
    # 未知 type 与 $ref 仍拒绝，不能靠空 schema 绕过。
    with pytest.raises(ValueError):
        check_schema({"type": "bogus"}, 1)
    with pytest.raises(ValueError):
        check_schema({"type": "object", "$ref": "https://other.test"}, {})


def test_voice_presentation_domain_is_loaded_only_for_the_current_request(tmp_path, monkeypatch):
    import asyncio
    from types import SimpleNamespace
    from tlb_agent.voice.read_tools import VoiceReadTools, tool_schemas
    monkeypatch.setattr("tlb_agent.core.paths.data_root", lambda: tmp_path)
    req = SimpleNamespace(thread_id="thread", session_id="session", window_id="companion-control", request_id="request", turn_revision=1)
    service = SimpleNamespace(tool_tasks=SimpleNamespace(current=lambda *args: None))
    assert "presentation" not in {x["function"]["name"] for x in tool_schemas()}
    assert "presentation" in {x["function"]["name"] for x in tool_schemas(include_presentation=True)}
    async def exercise():
        tools = VoiceReadTools(req, service)
        blocked = await tools.invoke("presentation", {"action": "describe", "args": {}}, "before")
        assert blocked["error"] == "load_presentation_first"
        loaded = await tools.invoke("load_presentation", {}, "load")
        assert loaded["ok"] and "templates" in loaded and tools.presentation_loaded
        from tlb_agent.skills_loader import load_builtin_skill_prompt
        assert loaded["skill"] == {"id": "presentation-authoring", "source": "builtin"}
        assert loaded["guidance"] == load_builtin_skill_prompt("presentation-authoring")
        assert not VoiceReadTools(req, service).presentation_loaded
        invalid = await tools.invoke("presentation", {"action": "draft", "args": {
            "title": "demo", "draft_id": "placeholder", "manifest": {}, "files": {"index.html": "private source must not echo"}}}, "bad")
        assert invalid["error"] == "invalid_presentation_arguments"
        assert invalid["issues"][0]["field"] == "draft_id"
        assert "private source" not in __import__("json").dumps(invalid)
        repaired = await tools.invoke("presentation", invalid["schema_query"], "schema")
        assert repaired["ok"] and repaired["action"] == "draft"
        assert "files" in repaired["argument_schema"]["required"]
    asyncio.run(exercise())


def test_unknown_presentation_errors_become_diagnostics_instead_of_query_failed(tmp_path, monkeypatch):
    import asyncio
    from types import SimpleNamespace
    from tlb_agent.presentations import tools as presentation_tools
    from tlb_agent.voice.models import VoiceError
    from tlb_agent.voice.read_tools import VoiceReadTools

    monkeypatch.setattr("tlb_agent.core.paths.data_root", lambda: tmp_path)
    req = SimpleNamespace(thread_id="thread", session_id="session", window_id="companion-control",
                          request_id="request", turn_revision=1)
    service = SimpleNamespace(tool_tasks=SimpleNamespace(current=lambda *args: None))
    tools = VoiceReadTools(req, service)
    tools.presentation_loaded = True
    arguments = {"action": "describe", "args": {}}

    # 任意未分类异常（此前的 TypeError 会一路漏到 react 被压成无信息的 query_failed）
    # 必须转成可读诊断，且带上异常类型而不是页面源码。
    async def boom(*args, **kwargs):
        raise TypeError("'list' object is not callable")
    monkeypatch.setattr(presentation_tools, "operate", boom)
    crashed = asyncio.run(tools.invoke("presentation", arguments, "crash"))
    assert crashed["ok"] is False and crashed["error"] == "presentation_unavailable"
    assert "TypeError" in crashed["message"]
    assert "list" in crashed["message"] and "<html" not in crashed["message"]

    # VoiceError 是控制流（换轮/项目变化），必须原样上抛给 react 统一处理。
    async def stale(*args, **kwargs):
        raise VoiceError("stale_turn", "这一轮已被打断")
    monkeypatch.setattr(presentation_tools, "operate", stale)
    with pytest.raises(VoiceError):
        asyncio.run(tools.invoke("presentation", arguments, "stale"))


def test_presentation_failure_keeps_contract_errors_and_redacts_unknown_ones():
    from tlb_agent.presentations.tools import presentation_failure

    conflict = presentation_failure(ValueError("state changed"))
    assert conflict["error"] == "state_changed" and conflict["recovery"]
    missing = presentation_failure(KeyError("result_id"))
    assert missing["error"] == "missing_presentation_argument" and missing["field"] == "result_id"
    unknown = presentation_failure(RuntimeError("boom" * 200))
    assert unknown["error"] == "presentation_unavailable"
    assert "RuntimeError" in unknown["message"] and len(unknown["message"]) < 400


def test_voice_does_not_bind_presentation_when_bundled_skill_is_missing(tmp_path, monkeypatch):
    import asyncio
    from types import SimpleNamespace
    from tlb_agent.voice.read_tools import VoiceReadTools

    monkeypatch.setenv("TRILOBITE_DATA_DIR", str(tmp_path))
    monkeypatch.setattr("tlb_agent.skills_loader.load_builtin_skill_prompt", lambda _: None)
    req = SimpleNamespace(thread_id="thread", session_id="session", window_id="companion-control",
                          request_id="request", turn_revision=1)
    service = SimpleNamespace(tool_tasks=SimpleNamespace(current=lambda *args: None))
    tools = VoiceReadTools(req, service)
    failed = asyncio.run(tools.invoke("load_presentation", {}, "load"))
    assert not failed["ok"] and not tools.presentation_loaded


def test_prepare_and_validate_return_finished_receipts_without_model_polling(tmp_path, monkeypatch):
    import asyncio
    from tlb_agent.presentations import tools
    from tlb_agent.presentations.service import PresentationService
    service = PresentationService(tmp_path)
    monkeypatch.setattr(tools, "get_presentations", lambda: service)
    async def exercise():
        kwargs = {"owner": "owner", "thread_id": "thread", "turn_id": "turn"}
        described = await tools.operate("describe", {}, **kwargs)
        draft = await tools.operate("draft", described["example_draft"], **kwargs)
        prepared = await tools.operate("prepare", {"draft_id": draft["draft_id"]}, **kwargs)
        assert prepared["status"] == "prepared"
        async def validated(identifier, checks): return {"package_id": identifier, "checks": len(checks)}
        monkeypatch.setattr(service, "validate", validated)
        result = await tools.operate("validate", {"draft_id": draft["draft_id"]}, **kwargs)
        assert result["status"] == "validated"
        with pytest.raises(ValueError, match="belong to draft"):
            await tools.operate("validate", {"draft_id": draft["draft_id"], "checks": []}, **kwargs)
    asyncio.run(exercise())
