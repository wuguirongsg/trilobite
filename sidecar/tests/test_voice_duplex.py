"""全双工语音：采音与合成必须能同时进行，但同类任务仍互斥。

半双工时这两件事在服务端是双向排斥的——run_job 挡采音中的合成，/asr 又挡有
合成任务时的采音。全双工要求把它们拆开，同时保留「一个合成 + 一路识别」的上限。
"""
import asyncio
import json

import pytest

from tlb_agent.core.settings import AgentSettings
from tlb_agent.voice.models import VoiceError
from tlb_agent.voice.service import VoiceService


def service() -> VoiceService:
    settings = AgentSettings(
        tlb_voice_config=json.dumps({"enabled": True, "narration_enabled": True}),
        tlb_voice_allowed=True,
        tlb_voice_doubao_api_key="test-key",
    )
    return VoiceService(settings)


def test_status_separates_capture_from_synthesis():
    svc = service()

    svc.jobs["job"] = object()
    assert svc.status()["busy"] is True
    assert svc.status()["capturing"] is False

    svc.jobs.clear()
    svc.captures.add(object())
    # 采音中不算 busy：否则播报侧会把自己挡住。
    assert svc.status()["busy"] is False
    assert svc.status()["capturing"] is True


def test_synthesis_is_allowed_while_capturing():
    svc = service()
    svc.captures.add(object())

    svc.assert_can_synthesize()


def test_only_one_synthesis_at_a_time():
    svc = service()
    svc.jobs["job"] = object()

    with pytest.raises(VoiceError) as error:
        svc.assert_can_synthesize()
    assert error.value.code == "busy"


def test_capture_is_allowed_while_synthesizing():
    svc = service()
    svc.jobs["job"] = object()

    svc.assert_can_capture()


def test_only_one_capture_at_a_time():
    svc = service()

    async def scenario():
        await svc.asr_lock.acquire()
        try:
            with pytest.raises(VoiceError) as error:
                svc.assert_can_capture()
            assert error.value.code == "busy"
        finally:
            svc.asr_lock.release()

        # 释放后重新可用，避免一次失败把整条通路锁死。
        svc.assert_can_capture()

    asyncio.run(scenario())
