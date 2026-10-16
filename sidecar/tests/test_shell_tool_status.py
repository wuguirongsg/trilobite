"""Chat SSE must report the shell result's status, including authorized calls."""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import pytest
from langchain_core.messages import AIMessageChunk
from langchain_core.tools import tool

from tlb_agent.agents import research_agent as agent
from tlb_agent.core.models import ChatMessage, ChatRequest


@pytest.mark.parametrize("tool_name", ["shell_exec", "shell_exec_global"])
@pytest.mark.parametrize("output, ok", [
    ("执行错误: shell=cmd.exe timed_out=true\n命令执行超时（1s）", False),
    ("执行错误: shell=cmd.exe exit_code=7\ncheck failed", False),
    ("执行错误: policy=process_termination blocked=true\n命令被安全策略拦截", False),
    ("shell=cmd.exe exit_code=0\ncheck passed", True),
    ("shell=cmd.exe exit_code=0\n操作已取消（测试样例日志）", True),
])
def test_chat_tool_end_matches_explicit_shell_status(tmp_path, monkeypatch, tool_name, output, ok):
    monkeypatch.setenv("TLB_VAULT_PATH", str(tmp_path))
    monkeypatch.setenv("TLB_SOURCE_ROOT", "")
    monkeypatch.setattr(agent, "_get_model_tier", lambda: "tiny")
    monkeypatch.setattr("tlb_agent.core.llm.resolve_conversation_llm", lambda req: None)
    from tlb_agent.tools import project_tools
    monkeypatch.setattr(project_tools, "resolve_scope_for_session", lambda _: SimpleNamespace(binding=None))

    @tool(tool_name)
    async def fake_shell(command: str) -> str:
        """Return a simulated shell result, without executing a command."""
        return output

    monkeypatch.setattr(agent, "_build_tiny_tools", lambda _: [fake_shell])

    async def approve(_request):
        return True

    monkeypatch.setattr(agent, "request_auth", approve)

    class Llm:
        calls = 0

        def bind_tools(self, tools, **kwargs):
            return self

        async def astream(self, messages):
            self.calls += 1
            if self.calls == 1:
                yield AIMessageChunk(content="", tool_call_chunks=[{
                    "name": tool_name, "args": '{"command":"simulated"}', "id": "call-1", "index": 0,
                }])
            else:
                yield AIMessageChunk(content="检查结果已返回。")

    llm = Llm()
    monkeypatch.setattr(agent, "get_llm", lambda *args, **kwargs: llm)

    async def collect():
        req = ChatRequest(session_id="shell-status-test", messages=[ChatMessage(role="user", content="hi")])
        return [json.loads(chunk.removeprefix("data: ").strip()) async for chunk in agent._run_chat_stream(req)]

    events = asyncio.run(collect())
    ends = [event for event in events if event["type"] == "tool_end"]
    assert len(ends) == 1
    assert ends[0]["name"] == tool_name
    assert ends[0]["ok"] is ok
    assert ends[0]["output"] == output
    assert any(event["type"] == "auth_required" for event in events) is (tool_name == "shell_exec_global")
