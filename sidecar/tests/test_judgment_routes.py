"""判断模型（Jev）路由与预设问题集的单元测试。

不访问真实网络：探针/试跑用替身覆盖，验证请求构造、三档阈值与错误分流。
"""

from fastapi import FastAPI
from fastapi.testclient import TestClient

from tlb_agent import judgment_routes


def _app() -> FastAPI:
    app = FastAPI()
    app.include_router(judgment_routes.router)
    return app


def test_verdict_uses_official_band():
    """0.7 判是、0.3 判否，中间必须保留 uncertain，不强行归边。"""
    assert judgment_routes.verdict(0.95) == "yes"
    assert judgment_routes.verdict(0.7) == "yes"
    assert judgment_routes.verdict(0.69) == "uncertain"
    assert judgment_routes.verdict(0.5) == "uncertain"
    assert judgment_routes.verdict(0.31) == "uncertain"
    assert judgment_routes.verdict(0.3) == "no"
    assert judgment_routes.verdict(0.0) == "no"


def test_preset_builds_atomic_nouls():
    req = judgment_routes.EvaluateRequest(state="随便一句话", preset="voice_addressee")
    questions = judgment_routes._build_questions(req)
    assert set(questions) == {
        "wake_name",
        "addressed",
        "third_party",
        "follows_up",
        "urgent",
        "sentence_complete",
    }
    payload = questions["addressed"].to_payload()
    assert payload["type"] == "noul"
    # 每个问题都要有明确的是/否边界，避免模型自行解释
    assert payload["criteria"]["yes"] and payload["criteria"]["no"]


def test_choice_requires_criteria():
    req = judgment_routes.EvaluateRequest(
        state="x",
        questions=[judgment_routes.QuestionSpec(id="q", type="choice", instructions="选一个")],
    )
    try:
        judgment_routes._build_questions(req)
    except Exception as exc:  # HTTPException
        assert getattr(exc, "status_code", None) == 400
    else:  # pragma: no cover
        raise AssertionError("choice 缺少 criteria 时应拒绝构造")


def test_probe_without_key_reports_actionable_error(monkeypatch):
    monkeypatch.delenv("TLB_TYPESAFE_API_KEY", raising=False)
    monkeypatch.delenv("TYPESAFE_API_KEY", raising=False)
    resp = TestClient(_app()).post("/judgment/probe", json={})
    assert resp.status_code == 400
    detail = resp.json()["detail"]
    assert "API Key" in detail


def test_evaluate_without_key_reports_actionable_error(monkeypatch):
    monkeypatch.delenv("TLB_TYPESAFE_API_KEY", raising=False)
    monkeypatch.delenv("TYPESAFE_API_KEY", raising=False)
    resp = TestClient(_app()).post(
        "/judgment/evaluate", json={"state": "小T，几点了", "preset": "voice_addressee"}
    )
    assert resp.status_code == 400


def test_evaluate_parses_noul_probabilities(monkeypatch):
    class StubClient:
        last_elapsed_ms = 12.5

        async def judge(self, state, questions):
            out = {qid: {"type": "noul", "noul": 0.92 if qid == "wake_name" else 0.18} for qid in questions}
            out["model"] = "jev-1.14.0"
            return out

    monkeypatch.setattr(
        judgment_routes, "get_jev_client", lambda model=None, base_url=None: StubClient()
    )
    resp = TestClient(_app()).post(
        "/judgment/evaluate", json={"state": "小T，几点了", "preset": "voice_addressee"}
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["model"] == "jev-1.14.0"
    assert body["results"]["wake_name"]["verdict"] == "yes"
    assert body["results"]["addressed"]["verdict"] == "no"
    assert body["thresholds"] == {"no": 0.3, "yes": 0.7}


def test_evaluate_unknown_preset_rejected(monkeypatch):
    monkeypatch.setenv("TLB_TYPESAFE_API_KEY", "dummy")
    resp = TestClient(_app()).post(
        "/judgment/evaluate", json={"state": "x", "preset": "not_a_preset"}
    )
    assert resp.status_code == 400



def test_parse_models_accepts_official_models_key():
    from tlb_agent.integrations.typesafe import _parse_models

    data = {"models": [{"name": "jev-latest", "description": "x"}]}
    assert _parse_models(data)[0]["name"] == "jev-latest"
    assert _parse_models({"data": [{"id": "a"}]})[0]["id"] == "a"
    assert _parse_models([{"id": "b"}])[0]["id"] == "b"


def test_parse_models_rejects_unknown_shape():
    import pytest as _pytest

    from tlb_agent.integrations.typesafe import JevError, _parse_models

    with _pytest.raises(JevError):
        _parse_models({"unexpected": 1})


def test_preset_state_keeps_scene_and_transcript_apart():
    state = judgment_routes._preset_state("小T，帮我看下现在几点了")
    assert state["这句话"] == "小T，帮我看下现在几点了"
    assert "小T" in state["场景"]


def test_evaluate_preset_sends_structured_state(monkeypatch):
    captured: dict[str, object] = {}

    class Stub:
        last_elapsed_ms = 10.0

        async def judge(self, state, questions):
            captured["state"] = state
            return {q: {"type": "noul", "noul": 0.9} for q in questions} | {"model": "jev-1.14.0"}

    monkeypatch.setattr(judgment_routes, "get_jev_client", lambda model=None, base_url=None: Stub())
    client = TestClient(_app())
    resp = client.post("/judgment/evaluate", json={"state": "小T，几点了", "preset": "voice_addressee"})
    assert resp.status_code == 200
    assert isinstance(captured["state"], dict)
    assert captured["state"]["这句话"] == "小T，几点了"
    assert resp.json()["state_sent"]["这句话"] == "小T，几点了"



def test_probe_falls_back_when_gateway_has_no_models_route(monkeypatch):
    """聚合网关（OpenCode 的 systemone 子网关）只暴露 POST /systemone，/models 回 404。

    404 说明的是"这个网关不列模型"，不是 Key/端点错了；此时应降级成一次最小判定，
    验证通过并带回 note，而不是把 404 直接抛给用户。
    """
    from tlb_agent.integrations.typesafe import JevError

    judged: list[object] = []

    class GatewayClient:
        last_elapsed_ms = 33.0
        _base_url = "https://opencode.ai/inference/systemone/v1"

        async def list_models(self):
            raise JevError("API 错误 404: Not Found")

        async def judge(self, state, questions):
            judged.append(state)
            return {q: {"type": "noul", "noul": 0.99} for q in questions} | {"model": "jev-1.13.0"}

    monkeypatch.setattr(judgment_routes, "get_jev_client", lambda model=None, base_url=None: GatewayClient())
    resp = TestClient(_app()).post("/judgment/probe", json={"model": "jev-1.13"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["models"] == []
    assert "404" in body["note"]
    assert judged, "404 后必须真的发一次最小判定，否则降级是假的"


def test_probe_still_fails_on_auth_error(monkeypatch):
    """401 是真实的凭据问题，不能被 404 的降级路径吞掉。"""
    from tlb_agent.integrations.typesafe import JevError

    class BadKeyClient:
        last_elapsed_ms = 5.0

        async def list_models(self):
            raise JevError("鉴权失败（401）：检查 TypeSafe API Key")

        async def judge(self, state, questions):  # pragma: no cover - 不应被调用
            raise AssertionError("401 时不应走最小判定降级")

    monkeypatch.setattr(judgment_routes, "get_jev_client", lambda model=None, base_url=None: BadKeyClient())
    resp = TestClient(_app()).post("/judgment/probe", json={})
    assert resp.status_code == 502
    assert "401" in resp.json()["detail"]
