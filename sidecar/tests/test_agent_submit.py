"""agent_submit 的参数校验与提交形态。

两条边界要守住：
1. 空文本、超长文本在发出动作之前拦下，否则会落一条界面执行不了的记录；
2. 提交成功只代表「已受理」——回执里没有回复内容，也不存在任何等待终态的路径。
"""

import json

from tlb_agent.tools import agent_submit as module


def _capture(monkeypatch):
    calls = []

    def fake_submit(action, id_source):
        calls.append(action)
        return json.dumps({"ok": True, "status": "completed", "code": "ok", "summary": "已提交"})

    monkeypatch.setattr(module, "submit_and_wait", fake_submit)
    return calls


def test_blank_text_is_rejected_before_submitting(monkeypatch):
    calls = _capture(monkeypatch)

    out = json.loads(module.agent_submit.invoke({"text": "   "}))
    assert out["status"] == "rejected"
    assert out["code"] == "invalid_args"
    assert calls == []


def test_too_long_text_is_rejected(monkeypatch):
    calls = _capture(monkeypatch)

    out = json.loads(module.agent_submit.invoke({"text": "x" * (module.MAX_SUBMIT_CHARS + 1)}))
    assert out["code"] == "invalid_args"
    assert "32000" in out["summary"]
    assert calls == []


def test_submit_builds_agent_submit_action(monkeypatch):
    calls = _capture(monkeypatch)

    json.loads(module.agent_submit.invoke({"text": "  你好  "}))
    assert calls[0]["actionType"] == "agent.submit"
    assert calls[0]["args"] == {"text": "你好"}


def test_conversation_id_is_forwarded_only_when_given(monkeypatch):
    calls = _capture(monkeypatch)

    json.loads(module.agent_submit.invoke({"text": "hi"}))
    assert "conversation_id" not in calls[0]["args"]

    json.loads(module.agent_submit.invoke({"text": "hi", "conversation_id": " conv-1 "}))
    assert calls[1]["args"]["conversation_id"] == "conv-1"


def test_receipt_carries_no_reply_body(monkeypatch):
    _capture(monkeypatch)

    payload = json.loads(module.agent_submit.invoke({"text": "hi"}))
    # 只有受理状态：出现 content / reply 就等于把「已提交」说成「已答复」。
    assert "content" not in payload
    assert "reply" not in payload
