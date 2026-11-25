"""语音侧日程工具（REQ-296）。

三条硬约束，缺一条这个接入就是假的：

- schema 与主 Agent 同源：语音侧继承 ``ManageScheduleArgs``，不另抄一份字段；
- 落库同一张表：语音创建的日程，主对话与设置页面板能看见、能改、能暂停；
- 授权口径不另开：``approval_rules`` 未覆盖该工具，语音侧也不额外弹窗，
  与主 Agent 完全一致（决策见开发日志，可随时收紧）。

不依赖真实数据根：每个用例用临时 db。
"""

from __future__ import annotations

import asyncio
import json

import pytest

from tlb_agent.core import approval_rules
from tlb_agent.core.agent_schedule.runtime import reset_schedule_runtime
from tlb_agent.core.agent_schedule.store import get_schedule_store, reset_schedule_store
from tlb_agent.core.settings import AgentSettings
from tlb_agent.tools.schedule import ManageScheduleArgs
from tlb_agent.voice import read_tools, react
from tlb_agent.voice.models import DialogueRequest
from tlb_agent.voice.service import VoiceService

#: 固定的未来时间点：用例不依赖“现在几点”，也不会因为运行日期变化而失效。
FUTURE = "2099-01-01T09:00:00+08:00"

CREATE = {
    "action": "create",
    "title": "喝水提醒",
    "intent_text": "明天九点提醒我喝水",
    "not_before": FUTURE,
    "tz": "Asia/Shanghai",
    "action_kind": "prompt",
    "instant": True,
    "announce_text": "该喝水了，起来走两步",
    "execution_reason": "到点只需说一句，不需要现场查信息",
}


def setup(tmp_path, monkeypatch):
    root = tmp_path.resolve()
    monkeypatch.setenv("TRILOBITE_DATA_DIR", str(root / "data"))
    reset_schedule_store()
    reset_schedule_runtime()
    service = VoiceService(AgentSettings(tlb_app_data_dir=str(root / "data")))
    service.tool_tasks.open("session", "companion-control")
    service.tool_tasks.begin_turn("session", "companion-control", "turn", 1)
    req = DialogueRequest(request_id="turn", window_id="companion-control", session_id="session",
                          turn_revision=1, messages=[{"role": "user", "content": "明天九点提醒我喝水"}])
    return root, service, read_tools.VoiceReadTools(req, service)


def teardown_module(module):
    reset_schedule_store()
    reset_schedule_runtime()


async def call(tools, args: dict, call_id: str) -> dict:
    """跑一次工具调用，等后台 job 收尾后返回解析过的 payload。"""
    result = await tools.invoke("manage_schedule", args, call_id)
    if result.get("status") in {"queued", "running"}:
        job = tools.manager._job(tools.current(), result["tool_task_id"])
        await asyncio.wait([job.worker])
        result = tools.manager.snapshot(tools.req.session_id, tools.req.window_id, job.task_id)
    assert result.get("status", "succeeded") == "succeeded", result
    return json.loads(result["result"])


def test_voice_schema_reuses_the_main_agent_definition():
    assert set(read_tools.ScheduleArgs.model_fields) == set(ManageScheduleArgs.model_fields)
    schema = {item["function"]["name"]: item for item in
              read_tools.tool_schemas(names=["manage_schedule"])}["manage_schedule"]["function"]
    actions = set(schema["parameters"]["properties"]["action"]["enum"])
    assert {"create", "preview", "list", "update", "pause", "resume", "delete", "run_now", "history"} <= actions
    assert "manage_schedule" in read_tools.VOICE_TOOL_PACKS["schedule"][1]
    # 包里只有一个工具：加载它不该顺手带进别的写能力。
    assert read_tools.VOICE_TOOL_PACKS["schedule"][1] == {"manage_schedule"}
    assert read_tools.LoadVoiceToolPack(pack="schedule").pack == "schedule"
    # 未知字段仍被拒，与语音侧其他工具口径一致。
    with pytest.raises(ValueError):
        read_tools.ScheduleArgs.model_validate({**CREATE, "unknown_field": 1})


@pytest.mark.parametrize("text", ["明天九点提醒我喝水", "每天早上八点帮我查天气",
                                  "把周三的日程改到下午", "remind me every day at nine"])
def test_schedule_pack_is_preloaded_from_clear_requests(text):
    assert react._PACK_HINTS["schedule"].search(text)


@pytest.mark.parametrize("text", ["帮我看看这个文件", "读一下这个网页", "帮我算一下 2+2"])
def test_schedule_pack_stays_out_of_unrelated_requests(text):
    assert react._PACK_HINTS["schedule"].search(text) is None


def test_schedule_tool_keeps_the_main_agent_approval_stance():
    # 主 Agent 侧同一张表也不拦日程；语音侧若另加弹窗，两条通道结论就不一致了。
    assert approval_rules.assess("manage_schedule", CREATE) == (None, "")
    assert approval_rules.assess("manage_schedule", {**CREATE, "action_kind": "script",
                                                     "script_body": "print(1)"}) == (None, "")
    assert "manage_schedule" not in react._VOICE_AUTH_REQUIRED


def test_voice_previews_then_creates_in_the_shared_store(tmp_path, monkeypatch):
    async def exercise():
        _, service, tools = setup(tmp_path, monkeypatch)
        store = get_schedule_store()

        preview = await call(tools, {**CREATE, "action": "preview"}, "preview")
        assert preview["ok"] is True and preview["preview"] is True
        assert preview["note"].startswith("未落库")
        # preview 只做解析：一条都不能落库。
        assert store.list(include_done=False, limit=20) == []

        created = await call(tools, CREATE, "create")
        assert created["ok"] is True
        schedule_id = created["schedule"]["id"]
        assert created["schedule"]["instant"] is True
        assert created["schedule"]["announce_text"] == "该喝水了，起来走两步"
        assert created["schedule"]["human_readable"]
        # 语音写进的就是主 Agent 读的那张表。
        assert [item["id"] for item in store.list(include_done=False, limit=20)] == [schedule_id]

        listed = await call(tools, {"action": "list"}, "list")
        assert listed["count"] == 1 and listed["schedules"][0]["id"] == schedule_id

        paused = await call(tools, {"action": "pause", "schedule_id": schedule_id}, "pause")
        assert paused["schedule"]["status"] == "paused"
        resumed = await call(tools, {"action": "resume", "schedule_id": schedule_id}, "resume")
        assert resumed["schedule"]["status"] == "active"

        deleted = await call(tools, {"action": "delete", "schedule_id": schedule_id}, "delete")
        assert deleted["ok"] is True
        assert store.list(include_done=False, limit=20) == []
        await service.shutdown()

    asyncio.run(exercise())


def test_voice_reports_validation_errors_instead_of_pretending_success(tmp_path, monkeypatch):
    async def exercise():
        _, service, tools = setup(tmp_path, monkeypatch)

        missing = await call(tools, {"action": "update", "title": "改名"}, "missing-id")
        assert missing["ok"] is False and "schedule_id_required" in missing["error"]

        unknown = await call(tools, {"action": "history", "schedule_id": "no-such-id"}, "unknown-id")
        assert unknown["ok"] is True and unknown["count"] == 0

        bad_time = await call(tools, {**CREATE, "not_before": "某个时候"}, "bad-time")
        assert bad_time["ok"] is False and bad_time["error"]
        assert get_schedule_store().list(include_done=False, limit=20) == []
        await service.shutdown()

    asyncio.run(exercise())
