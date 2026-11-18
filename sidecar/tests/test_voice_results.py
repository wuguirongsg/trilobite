import asyncio
import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage, AIMessageChunk, HumanMessage, SystemMessage, ToolMessage
from pydantic import ValidationError

from tlb_agent.core.settings import AgentSettings
from tlb_agent.memory.event_capture import record_voice_turn
from tlb_agent.voice import routes, service as service_module
from tlb_agent.voice.models import DialogueRequest, VoiceError
from tlb_agent.voice.react import react_text
from tlb_agent.voice.results import PresentMarkdown, ResultDisplayAck, ResultReference, ResultStore
from tlb_agent.voice.service import VoiceService
from tlb_agent.voice.threads import VoiceThreadStore


def present(store, text="# 完整报告\n\n这是文档正文。", **kwargs):
    return store.present(PresentMarkdown(title="方案比较", markdown=text, **kwargs),
                         thread_id="thread", turn_id="turn:assistant", operation=f"op-{text}")


def test_fixed_revisions_survive_restart_and_cwd_change(tmp_path, monkeypatch):
    store = ResultStore(tmp_path)
    first = present(store)
    second = present(store, "# 修订报告", result_id=first["result_id"], expected_revision=1)
    monkeypatch.chdir(tmp_path.parent)
    reopened = ResultStore(tmp_path)
    assert reopened.read(first["result_id"], 1)["markdown"].startswith("# 完整报告")
    assert reopened.read(first["result_id"], 2)["markdown"] == "# 修订报告"
    assert second["revision"] == 2
    assert reopened.list(thread_id="thread")[0]["revision"] == 2
    assert "markdown" not in reopened.list()[0]


def test_retry_is_idempotent_and_changed_arguments_or_stale_revision_do_not_write(tmp_path):
    store = ResultStore(tmp_path)
    args = PresentMarkdown(title="报告", markdown="原文")
    first = store.present(args, thread_id="t", turn_id="r:assistant", operation="same")
    assert store.present(args, thread_id="t", turn_id="r:assistant", operation="same") == first
    with pytest.raises(VoiceError, match="同一展示请求"):
        store.present(PresentMarkdown(title="报告", markdown="不同内容"), thread_id="t", turn_id="r:assistant", operation="same")
    with pytest.raises(VoiceError, match="已有新版本"):
        present(store, "拒绝旧版本写入", result_id=first["result_id"], expected_revision=9)
    assert len(store.list()) == 1
    assert store.read(first["result_id"], 1)["markdown"] == "原文"


def test_delete_purges_all_bodies_but_preserves_history_tombstones(tmp_path):
    store = ResultStore(tmp_path)
    first = present(store)
    present(store, "第二版私有正文", result_id=first["result_id"], expected_revision=1)
    with pytest.raises(VoiceError):
        store.delete(first["result_id"], 1)
    store.delete(first["result_id"], 2)
    for version in (1, 2):
        result = store.read(first["result_id"], version)
        assert result["status"] == "deleted" and result["markdown"] == "" and result["summary"] == ""
    assert store.list() == []
    assert store.list(thread_id="thread")[0]["status"] == "deleted"
    with pytest.raises(ValidationError):
        ResultReference(result_id="../other", revision=1)


def test_interrupted_result_without_assistant_text_is_still_in_original_thread(tmp_path):
    threads = VoiceThreadStore(tmp_path)
    thread = threads.resolve()
    record_voice_turn(tmp_path, turn_id="turn:user", role="user", text="写个完整报告", thread_id=thread.thread_id)
    threads.record(thread.thread_id, "user", "写个完整报告")
    store = ResultStore(tmp_path)
    result = store.present(PresentMarkdown(title="报告", markdown="完整结果"), thread_id=thread.thread_id,
                           turn_id="turn:assistant", operation="call")
    turns = VoiceThreadStore(tmp_path).turns(thread.thread_id)
    assert len(turns) == 2 and turns[-1].turn_id == "turn:assistant"
    assert turns[-1].results[0] == result
    assert "未完整结束" in turns[-1].content
    record_voice_turn(tmp_path, turn_id="turn:assistant", role="assistant", text="报告已放旁边。", thread_id=thread.thread_id)
    turns = VoiceThreadStore(tmp_path).turns(thread.thread_id)
    assert len(turns) == 2 and turns[-1].content == "报告已放旁边。"
    assert turns[-1].results[0]["revision"] == 1


def make_service(tmp_path, monkeypatch):
    monkeypatch.setenv("TRILOBITE_DATA_DIR", str(tmp_path))
    instance = VoiceService(AgentSettings(tlb_app_data_dir=str(tmp_path), tlb_voice_session_token="token"))
    monkeypatch.setattr(service_module, "_service", instance)
    instance.tool_tasks.open("session", "companion-control")
    instance.tool_tasks.begin_turn("session", "companion-control", "turn", 1)
    req = DialogueRequest(request_id="turn", session_id="session", turn_revision=1, window_id="companion-control",
                          thread_id="thread", messages=[{"role": "user", "content": "生成完整比较文档"}])
    return instance, req


def test_real_tool_loop_saves_long_document_waits_for_receipt_and_only_speaks_summary(tmp_path, monkeypatch):
    async def exercise():
        service, req = make_service(tmp_path, monkeypatch)
        body = "# 完整比较\n\n" + "长内容不应朗读。" * 2500
        class Model:
            def bind_tools(self, *_args, **_kwargs):
                return self
            async def astream(self, messages):
                indexed = [json.loads(line) for m in messages if isinstance(m, AIMessage)
                           and isinstance(m.content, str) and m.content.startswith("本轮工具回执索引")
                           for line in m.content.splitlines()[1:]]
                if not indexed:
                    yield AIMessageChunk(content="", tool_calls=[{"name": "present_markdown", "args": {"title": "比较", "markdown": body}, "id": "doc", "type": "tool_call"}])
                else:
                    value = next(entry for entry in indexed if entry["tool"] == "present_markdown")
                    assert value["saved"] is True and value["shown"] is True
                    assert value["result_ref"]["revision"] == 1
                    assert all(body not in str(message) for message in messages)
                    yield AIMessageChunk(content="我推荐第二种，完整比较放在旁边了。")
        async def emit(event):
            if event["type"] == "tool_progress":
                return
            assert event["type"] == "result"
            result = event["result"]
            assert ResultStore(tmp_path).read(result["result_id"], 1)["markdown"] == body
            await routes.acknowledge_result_display(ResultDisplayAck(
                **req.model_dump(exclude={"messages", "thread_id", "notification_id"}),
                result_id=result["result_id"], revision=1, display_id=event["display_id"], shown=True))
        spoken = "".join([f.text async for f in react_text(req, service, Model(),
                          [SystemMessage(content=""), HumanMessage(content="生成完整比较文档")], emit_event=emit)])
        assert spoken == "我推荐第二种，完整比较放在旁边了。"
        assert service.result_displays == {}
        await service.shutdown()
    asyncio.run(exercise())


def test_cancel_during_display_wait_retains_result_and_rejects_late_receipt(tmp_path, monkeypatch):
    async def exercise():
        service, req = make_service(tmp_path, monkeypatch)
        emitted, event_ready = {}, asyncio.Event()
        class Model:
            def bind_tools(self, *_args, **_kwargs):
                return self
            async def astream(self, _messages):
                yield AIMessageChunk(content="", tool_calls=[{"name": "present_markdown", "args": {"title": "报告", "markdown": "已保存正文"}, "id": "doc", "type": "tool_call"}])
        async def emit(event):
            emitted.update(event); event_ready.set()
        async def consume():
            return [f async for f in react_text(req, service, Model(), [SystemMessage(content=""), HumanMessage(content="报告")], emit_event=emit)]
        worker = asyncio.create_task(consume())
        await asyncio.wait_for(event_ready.wait(), 2)
        worker.cancel()
        with pytest.raises(asyncio.CancelledError):
            await worker
        assert service.result_displays == {}
        assert ResultStore(tmp_path).read(emitted["result"]["result_id"], 1)["markdown"] == "已保存正文"
        service.tool_tasks.begin_turn("session", "companion-control", "new-turn", 2)
        from fastapi import HTTPException
        with pytest.raises(HTTPException) as error:
            await routes.acknowledge_result_display(ResultDisplayAck(
                **req.model_dump(exclude={"messages", "thread_id", "notification_id"}),
                result_id=emitted["result"]["result_id"], revision=1, display_id=emitted["display_id"], shown=True))
        assert error.value.status_code == 409
        await service.shutdown()
    asyncio.run(exercise())


def test_history_endpoints_require_token_and_never_execute_tools(tmp_path, monkeypatch):
    make_service(tmp_path, monkeypatch)
    result = present(ResultStore(tmp_path))
    app = FastAPI(); app.include_router(routes.router)
    with TestClient(app) as client:
        reference = {"result_id": result["result_id"], "revision": 1}
        assert client.post("/voice/results/read", json=reference).status_code == 401
        headers = {"Authorization": "Bearer token"}
        assert client.post("/voice/results/read", json=reference, headers=headers).json()["markdown"].startswith("# 完整报告")
        assert client.post("/voice/results/read", json={**reference, "revision": -1}, headers=headers).status_code == 422
        assert client.post("/voice/results/delete", json=reference, headers=headers).json() == {"deleted": True}
        assert client.post("/voice/results/read", json=reference, headers=headers).json()["status"] == "deleted"


def test_save_failure_is_not_success_and_repeated_model_calls_do_not_duplicate(tmp_path, monkeypatch):
    async def exercise():
        service, req = make_service(tmp_path, monkeypatch)
        from tlb_agent.voice.read_tools import VoiceReadTools
        tools = VoiceReadTools(req, service)
        arguments = {"title": "报告", "markdown": "完整正文"}
        first = await tools.invoke("present_markdown", arguments, "first-call-id")
        again = await tools.invoke("present_markdown", arguments, "retry-with-new-id")
        assert first["result"] == again["result"]
        assert len(ResultStore(tmp_path).list()) == 1
        def fail(*_args, **_kwargs):
            raise OSError("disk unavailable")
        monkeypatch.setattr(ResultStore, "present", fail)
        result = await tools.invoke("present_markdown", {"title": "另一份报告", "markdown": "正文"}, "new")
        assert result["ok"] is False and result["saved"] is False
        assert result["error"] == "result_save_failed"
        await service.shutdown()
    asyncio.run(exercise())


def test_damaged_result_index_does_not_hide_spoken_history(tmp_path):
    threads = VoiceThreadStore(tmp_path)
    thread = threads.resolve()
    record_voice_turn(tmp_path, turn_id="r:user", role="user", text="仍然能读取的原话", thread_id=thread.thread_id)
    threads.record(thread.thread_id, "user", "仍然能读取的原话")
    ResultStore(tmp_path).path.write_bytes(b"damaged database")
    assert threads.turns(thread.thread_id)[0].content == "仍然能读取的原话"
