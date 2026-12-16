import base64
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from tlb_agent.core.settings import AgentSettings
from tlb_agent.voice import observation, routes


def jpeg(n):
    return "data:image/jpeg;base64," + base64.b64encode(b"\xff\xd8\xff" + bytes([n]) + b"\xff\xd9").decode()


@pytest.fixture
def client(monkeypatch):
    settings = AgentSettings(tlb_voice_session_token="test-secret", tlb_voice_allowed=True,
                             tlb_vision_enabled=True, tlb_vision_provider="test", tlb_vision_model="eyes",
                             tlb_vision_base_url="https://example.invalid/private")
    service = SimpleNamespace(settings=settings)
    monkeypatch.setattr(routes, "get_voice_service", lambda: service)
    model = SimpleNamespace(ainvoke=AsyncMock())
    monkeypatch.setattr(observation, "get_vision_llm", lambda _settings: model)
    app = FastAPI()
    app.include_router(routes.router)
    with TestClient(app, headers={"Authorization": "Bearer test-secret"}) as http:
        result = http.get("/voice/observation/model")
        assert result.status_code == 200
        assert result.json()["name"] == "test/eyes" and "private" not in result.text
        payload = dict(target=result.json()["id"], before=jpeg(1), after=jpeg(2), condition="构建失败")
        yield http, payload, settings, model


URL = "/voice/observation/compare"


def test_auth_and_model_pin(client):
    http, pair, settings, model = client
    assert http.post(URL, json=pair, headers={"Authorization": "wrong"}).status_code == 401
    settings.tlb_vision_base_url = "changed"
    assert http.post(URL, json=pair).status_code == 409
    settings.tlb_voice_allowed = False
    assert http.post(URL, json=pair).status_code == 403
    model.ainvoke.assert_not_called()


@pytest.mark.parametrize("bad", [{"before": "https://example.invalid"}, {"after": "data:image/jpeg;base64,AA"},
                                {"condition": " "}, {"tools": []}])
def test_rejects_invalid_images_or_extra_fields(client, bad):
    http, pair, _, model = client
    response = http.post(URL, json={**pair, **bad})
    assert response.status_code == 422
    assert "base64" not in response.text
    model.ainvoke.assert_not_called()


def test_ordered_evidence_no_audio_or_tools(client):
    http, pair, _, model = client
    model.ainvoke.return_value = SimpleNamespace(content=[dict(
        type="text", text='```json\n{"state":"match","summary":"出现失败"}\n```')])
    assert http.post(URL, json=pair).json() == {"state": "match", "summary": "出现失败"}
    system, user = model.ainvoke.await_args.args[0]
    assert "unknown" in system.content
    assert user.content[0]["text"].endswith(pair["condition"])
    assert [part["image_url"]["url"] for part in user.content[1:]] == [jpeg(1), jpeg(2)]


def test_no_guessing_or_provider_errors_in_output(client):
    http, pair, _, model = client
    model.ainvoke.side_effect = [SimpleNamespace(content='{"state":"match"}'),
                                RuntimeError("very private"), TimeoutError()]
    for status in [502, 502, 504]:
        response = http.post(URL, json=pair)
        assert response.status_code == status
        assert "private" not in response.text


def test_main_model_fallback_uses_background_purpose(client, monkeypatch):
    http, pair, settings, model = client
    settings.tlb_vision_enabled = False
    pair["target"] = http.get("/voice/observation/model").json()["id"]
    def get_llm(_settings, *, purpose):
        assert purpose == "background"
        return model
    monkeypatch.setattr(observation, "get_llm", get_llm)
    model.ainvoke.return_value = SimpleNamespace(content='{"state":"unknown","summary":"遮挡"}')
    assert http.post(URL, json=pair).json()["state"] == "unknown"



def test_alert_route_queues_once_and_requires_voice(client, tmp_path):
    from tlb_agent.voice.monitoring import Monitoring
    http, pair, settings, model = client
    routes.get_voice_service().monitoring = Monitoring(tmp_path)
    first = http.post("/voice/observation/alert", json={"token": "vision:s:9", "text": "你拿起了茶杯"})
    assert first.status_code == 200 and first.json()["notification_id"].startswith("vision-")
    again = http.post("/voice/observation/alert", json={"token": "vision:s:9", "text": "你拿起了茶杯"})
    assert again.json()["duplicate"] is True
    settings.tlb_voice_allowed = False
    assert http.post("/voice/observation/alert", json={"token": "vision:s:10", "text": "x"}).status_code == 403
