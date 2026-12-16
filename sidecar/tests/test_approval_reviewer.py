"""「帮我批准」档审查器：后果导向、三态解析、同签名缓存与失败回落。

这些断言就是「会不会反复拦」和「拦在哪」的契约：默认放行可回退操作，
只有不可逆或系统级的才转人工 / 拒绝。
"""

from __future__ import annotations

import asyncio

from tlb_agent.core import approval, approval_reviewer, approval_rules


class _FakeResponse:
    def __init__(self, content: str):
        self.content = content


class _FakeLLM:
    def __init__(self, content: str = "", exc: Exception | None = None):
        self.calls: list = []
        self._content = content
        self._exc = exc

    async def ainvoke(self, messages):
        self.calls.append(messages)
        if self._exc is not None:
            raise self._exc
        return _FakeResponse(self._content)


def _install_llm(monkeypatch, llm) -> None:
    from tlb_agent.core import llm as llm_module

    monkeypatch.setattr(llm_module, "get_llm", lambda *a, **k: llm)


def _run(coro):
    return asyncio.run(coro)


def test_allow_is_parsed_and_cached_per_session(monkeypatch) -> None:
    approval_reviewer.clear_allow_cache()
    fake = _FakeLLM('{"decision":"allow","reason":"项目内安装依赖，可回退"}')
    _install_llm(monkeypatch, fake)

    first = _run(
        approval_reviewer.review_request(
            "shell_exec", {"command": "npm i"}, session_id="s1"
        )
    )
    assert first.kind == "allow"
    assert first.source == "reviewer"

    second = _run(
        approval_reviewer.review_request(
            "shell_exec", {"command": "npm i"}, session_id="s1"
        )
    )
    assert second.kind == "allow"
    assert second.source == "reviewer_cached"
    assert len(fake.calls) == 1

    # 另一个会话不共享放行缓存
    third = _run(
        approval_reviewer.review_request(
            "shell_exec", {"command": "npm i"}, session_id="s2"
        )
    )
    assert third.source == "reviewer"
    assert len(fake.calls) == 2


def test_ask_user_never_surfaces_as_popup(monkeypatch) -> None:
    """帮我批准档只给放行或拒绝：模型说「问用户」时按本地高危表就地收敛。"""
    approval_reviewer.clear_allow_cache()
    _install_llm(
        monkeypatch,
        _FakeLLM('{"decision":"ask_user","reason":"消耗付费配额"}'),
    )
    high = _run(
        approval_reviewer.review_request(
            "shell_exec", {"command": "brew install ffmpeg"}, session_id="s3"
        )
    )
    assert high.kind == "deny"
    assert high.source == "reviewer_no_user"

    low = _run(
        approval_reviewer.review_request(
            "shell_exec", {"command": "npm i"}, session_id="s3"
        )
    )
    assert low.kind == "allow"
    assert low.source == "reviewer_no_user"

    _install_llm(
        monkeypatch,
        _FakeLLM('{"decision":"deny","reason":"外传凭据"}'),
    )
    denied = _run(
        approval_reviewer.review_request(
            "shell_exec", {"command": "cat ~/.aws/credentials"}, session_id="s4"
        )
    )
    assert denied.kind == "deny"


def test_auto_review_decide_never_returns_ask_user(monkeypatch) -> None:
    """兜底闸：decide 在帮我批准档把任何 ask_user 收敛成 allow / deny。"""
    from tlb_agent.core import approval_reviewer as reviewer_module

    async def fake_review(tool_name, args, *, session_id="", user_intent=""):
        return approval.ApprovalDecision("ask_user", "想问你", "reviewer")

    monkeypatch.setattr(reviewer_module, "review_request", fake_review)
    token = approval.bind_mode(approval.MODE_AUTO_REVIEW)
    try:
        low = _run(approval.decide("shell_exec", {"command": "npm i"}, session_id="s8"))
        high = _run(
            approval.decide("shell_exec", {"command": "sudo rm -rf /opt"}, session_id="s8")
        )
    finally:
        approval.reset_mode(token)
    assert low.kind == "allow"
    assert high.kind == "deny"


def test_unparseable_output_falls_back_to_local_rule(monkeypatch) -> None:
    approval_reviewer.clear_allow_cache()
    _install_llm(monkeypatch, _FakeLLM("我觉得可以吧"))  # 没有 JSON

    # 非高危：默认放行
    low = _run(
        approval_reviewer.review_request(
            "shell_exec", {"command": "npm i -g hyperframes"}, session_id="s5"
        )
    )
    assert low.kind == "allow"
    assert low.source == "reviewer_fallback"

    # 高危：不弹窗，直接拒绝
    high = _run(
        approval_reviewer.review_request(
            "shell_exec", {"command": "sudo rm -rf /opt"}, session_id="s5"
        )
    )
    assert high.kind == "deny"
    assert high.source == "reviewer_fallback"


def test_model_error_falls_back_to_local_rule(monkeypatch) -> None:
    approval_reviewer.clear_allow_cache()
    _install_llm(monkeypatch, _FakeLLM(exc=RuntimeError("model down")))

    low = _run(
        approval_reviewer.review_request(
            "shell_exec", {"command": "npx hyperframes init"}, session_id="s6"
        )
    )
    assert low.kind == "allow"

    high = _run(
        approval_reviewer.review_request(
            "shell_exec", {"command": "brew install ffmpeg"}, session_id="s6"
        )
    )
    assert high.kind == "deny"


def test_severe_action_table() -> None:
    severe = lambda tool, **kw: approval_rules.severe_action(tool, kw)[0]  # noqa: E731
    assert severe("shell_exec", command="npm i -g hyperframes") is False
    assert severe("shell_exec", command="npm install") is False
    assert severe("shell_exec", command="npx hyperframes init") is False
    assert severe("shell_exec", command="git commit -m 'x'") is False
    assert severe("shell_exec", command="git push origin main") is True
    assert severe("shell_exec", command="sudo rm -rf /opt") is True
    assert severe("shell_exec", command="brew install ffmpeg") is True
    assert severe("shell_exec", command="cp a.txt ~/Documents/") is True
    assert severe("curl_fetch") is True
    assert severe("wget_download") is False


def test_recent_user_messages_become_reviewer_intent(monkeypatch) -> None:
    approval_reviewer.clear_allow_cache()
    fake = _FakeLLM('{"decision":"allow","reason":"实现手段"}')
    _install_llm(monkeypatch, fake)

    messages = [
        {"role": "user", "content": "做一个 hyperframes 科普动画"},
        {"role": "assistant", "content": "好的，我先看看环境"},
        {"role": "user", "content": "继续"},
    ]
    intent = approval.build_intent_text(messages)
    assert "做一个 hyperframes 科普动画" in intent
    assert "好的，我先看看环境" not in intent
    assert intent.splitlines()[-1] == "继续"

    mode_token = approval.bind_mode(approval.MODE_AUTO_REVIEW)
    intent_token = approval.bind_intent(intent)
    try:
        decision = _run(
            approval.decide(
                "shell_exec",
                {"command": "npx hyperframes init"},
                session_id="s7",
            )
        )
    finally:
        approval.reset_intent(intent_token)
        approval.reset_mode(mode_token)

    assert decision.kind == "allow"
    payload = fake.calls[0][1].content
    assert "做一个 hyperframes 科普动画" in payload
    assert "继续" in payload
