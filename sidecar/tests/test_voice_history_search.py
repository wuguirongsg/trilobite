"""历史检索必须留在主进程（回归测试）。

语义索引是主进程里的单例，懒加载的 fastembed 模型也挂在实例上。语音侧原来把它
放进一次性 worker，等于每个 job 都重新加载一遍 ONNX 模型，25 秒超时必然失败——
线上表现就是"历史对话一条都搜不到"。这组测试钉住"不再走 worker"和"失败不冒充
空结果"两件事。
"""

import asyncio
import json

from tlb_agent.core.settings import AgentSettings
from tlb_agent.voice import context_queries, read_tools
from tlb_agent.voice.models import DialogueRequest
from tlb_agent.voice.read_tools import VoiceReadTools
from tlb_agent.voice.service import VoiceService


def _tools_and_service(tmp_path):
    service = VoiceService(AgentSettings(tlb_app_data_dir=str(tmp_path)))
    service.tool_tasks.open("session", "companion-control")
    service.tool_tasks.begin_turn("session", "companion-control", "turn", 1)
    req = DialogueRequest(
        request_id="turn",
        window_id="companion-control",
        session_id="session",
        turn_revision=1,
        messages=[{"role": "user", "content": "上次聊了什么"}],
    )
    return VoiceReadTools(req, service), service


def test_history_search_runs_in_main_process(tmp_path, monkeypatch):
    """不能再走 run_worker：那样每次都要重载嵌入模型。"""

    def fake_read_context(name, args, root, project_id, thread_id=None):
        assert name == "search_conversation_history"
        # 历史检索不依赖当前项目：root 与 project_id 都必须是 None。
        assert root is None and project_id is None
        return {
            "scope": "all_projects",
            "includes_unbound": True,
            "hits": [{"conversation_id": "c1", "text": "伙伴机器人工具清单"}],
        }

    monkeypatch.setattr(context_queries, "read_context", fake_read_context)

    async def boom(*args, **kwargs):
        raise AssertionError("历史检索不应再走一次性 worker")

    monkeypatch.setattr(read_tools, "run_worker", boom)

    async def exercise():
        tools, _ = _tools_and_service(tmp_path)
        return await tools.invoke(
            "search_conversation_history", {"query": "伙伴机器人", "k": 5}, "call-1"
        )

    snapshot = asyncio.run(exercise())
    assert snapshot["status"] == "succeeded"
    payload = json.loads(snapshot["result"])
    # 与 run_worker 同一层结构：{"ok": true, "data": ...}
    assert payload["ok"] is True
    assert payload["data"]["scope"] == "all_projects"
    assert payload["data"]["includes_unbound"] is True
    assert payload["data"]["hits"][0]["conversation_id"] == "c1"


def test_history_search_failure_is_reported_not_as_empty_hits(tmp_path, monkeypatch):
    """索引不可用要如实报失败，不能返回空 hits 冒充"没有相关对话"。"""

    def fake_read_context(name, args, root, project_id, thread_id=None):
        raise ValueError("index_unavailable")

    monkeypatch.setattr(context_queries, "read_context", fake_read_context)

    async def exercise():
        tools, _ = _tools_and_service(tmp_path)
        return await tools.invoke(
            "search_conversation_history", {"query": "x", "k": 5}, "call-2"
        )

    snapshot = asyncio.run(exercise())
    payload = json.loads(snapshot["result"])
    # 失败必须带得出原因，否则模型只会说"搜不到"。
    assert payload["ok"] is False
    assert payload["error"] == "index_unavailable"
