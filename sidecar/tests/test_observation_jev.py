import base64
import asyncio
import io
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from PIL import Image
from tlb_agent.core.settings import AgentSettings
from tlb_agent.voice import observation as obs


def test_single_current_image_hits_without_a_vision_call(monkeypatch):
    asyncio.run(single_current_image(monkeypatch))


async def single_current_image(monkeypatch):
    buffer = io.BytesIO()
    Image.new("RGB", (640, 480), "white").save(buffer, "JPEG")
    after = "data:image/jpeg;base64," + base64.b64encode(buffer.getvalue()).decode()
    client = SimpleNamespace(judge=AsyncMock(return_value={"match": {"type": "noul", "noul": .96}}))
    monkeypatch.setattr(obs, "_judgment_config", lambda: {"enabled": True, "model": "jev-1.13"})
    monkeypatch.setattr(obs, "get_jev_client", lambda **_: client)
    vision = AsyncMock()
    monkeypatch.setattr(obs, "get_vision_llm", vision)
    settings = AgentSettings(tlb_voice_allowed=True)
    target = obs.target(settings)
    assert target["engine"] == "jev"
    pair = obs.Comparison(target=target["id"], condition="用户拿起手机时提醒他", after=after)
    result = await obs.compare(settings, pair)
    assert result.state == "match"
    args = client.judge.await_args.kwargs
    assert len(args["assets"]) == 1
    assert args["state"] == {"image": "current"}
    assert "手机" in args["questions"]["match"].instructions
    vision.assert_not_called()
    for probability, expected in [(.1, "clear"), (.5, "unknown")]:
        client.judge.return_value = {"match": {"noul": probability}}
        assert (await obs.compare(settings, pair)).state == expected
    client.judge.return_value = {"match": {"noul": float("nan")}}
    with pytest.raises(obs.HTTPException) as invalid:
        await obs.compare(settings, pair)
    assert invalid.value.status_code == 502
    client.judge.side_effect = TimeoutError()
    with pytest.raises(obs.HTTPException) as timeout:
        await obs.compare(settings, pair)
    assert timeout.value.status_code == 504
    vision.assert_not_called()


def test_engine_change_invalidates_previous_consent(monkeypatch):
    monkeypatch.setattr(obs, "_judgment_config", lambda: {"enabled": False})
    settings = AgentSettings(tlb_voice_allowed=True)
    previous = obs.target(settings)
    monkeypatch.setattr(obs, "_judgment_config", lambda: {"enabled": True, "model": "jev-1.13"})
    monkeypatch.setattr(obs, "get_jev_client", lambda **_: object())
    assert obs.target(settings)["id"] != previous["id"]
