from types import SimpleNamespace
from fastapi import FastAPI
from fastapi.testclient import TestClient
from tlb_agent.voice import routes
from tlb_agent.voice.monitoring import Monitoring


def test_control_requires_token_and_acks_commands_with_verified_state(tmp_path, monkeypatch):
    monitor = Monitoring(tmp_path)
    service = SimpleNamespace(monitoring=monitor,
                              settings=SimpleNamespace(tlb_voice_session_token="token", tlb_voice_allowed=True))
    monkeypatch.setattr(routes, "get_voice_service", lambda: service)
    monkeypatch.setattr(routes, "service_supervisor", lambda: SimpleNamespace(get_run=lambda _: None))
    app = FastAPI()
    app.include_router(routes.router)
    client = TestClient(app)
    path = "/voice/observation/control"
    assert client.get(path).status_code == 401
    headers = {"Authorization": "Bearer token"}
    request = monitor.enqueue("start", {"source": "window", "minutes": 5, "condition": "失败"})
    assert client.get(path, headers=headers).json()["command"]["id"] == request["request_id"]
    assert monitor.list()["visual"]["state"] == "unavailable"
    response = client.post(path, headers=headers, json={
        "command_id": request["request_id"], "state": "stopped", "source": None, "changes": [],
    })
    assert response.status_code == 200
    assert monitor.command is None
    assert monitor.list()["visual"]["state"] == "stopped"
    client.post(path, headers=headers, json={"state": "observing", "source": "camera", "surface": "preview"})
    client.post(path, headers=headers, json={"surface": "companion"})
    assert monitor.list()["visual"]["state"] == "observing"
    monitor.match("frame:1", "test")
    assert monitor.alerts
    client.post(path, headers=headers, json={"state": "stopped", "surface": "preview"})
    assert not monitor.alerts
    assert client.post(path, headers=headers, json={"state": "observing", "image": "data:..."}).status_code == 422
    service.settings.tlb_voice_allowed = False
    assert client.get(path, headers=headers).status_code == 403
