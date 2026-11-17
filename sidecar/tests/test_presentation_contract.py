import pytest

from tlb_agent.presentations.schema import Draft, Manifest, check_schema, relative_path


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
        assert not VoiceReadTools(req, service).presentation_loaded
        invalid = await tools.invoke("presentation", {"action": "draft", "args": {
            "title": "demo", "draft_id": "placeholder", "manifest": {}, "files": {"index.html": "private source must not echo"}}}, "bad")
        assert invalid["error"] == "invalid_presentation_arguments"
        assert invalid["issues"][0]["field"] == "draft_id"
        assert "private source" not in __import__("json").dumps(invalid)
    asyncio.run(exercise())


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
