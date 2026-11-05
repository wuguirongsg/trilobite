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
    assert set(questions) == {"wake_name", "addressed", "third_party", "follows_up", "urgent"}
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
