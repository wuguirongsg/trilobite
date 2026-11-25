"""agent_control 的参数校验。

与 document_control 同一原则：不合法输入必须在**发出动作之前**被拦下，
否则会留下一个 actionId 已落盘、界面却执行不了的记录，恢复循环里还会再撞一次。
"""

import json

from tlb_agent.tools import agent_control as module


def test_unknown_action_is_rejected_before_submitting(monkeypatch):
    submitted = []
    monkeypatch.setattr(module, "submit_and_wait", lambda *a: submitted.append(a) or "{}")

    out = json.loads(module.agent_control.invoke({"action": "send"}))
    assert out["status"] == "rejected"
    assert out["code"] == "invalid_args"
    assert "select_conversation" in out["summary"]
    assert submitted == []


def test_select_conversation_requires_conversation_id(monkeypatch):
    submitted = []
    monkeypatch.setattr(module, "submit_and_wait", lambda *a: submitted.append(a) or "{}")

    out = json.loads(module.agent_control.invoke({"action": "select_conversation"}))
    assert out["code"] == "invalid_args"
    assert submitted == []


def test_blank_argument_is_not_treated_as_provided(monkeypatch):
    submitted = []
    monkeypatch.setattr(module, "submit_and_wait", lambda *a: submitted.append(a) or "{}")

    out = json.loads(
        module.agent_control.invoke({"action": "set_effort", "effort": "   "})
    )
    assert out["code"] == "invalid_args"
    assert submitted == []


def test_set_model_requires_provider_and_model(monkeypatch):
    submitted = []
    monkeypatch.setattr(module, "submit_and_wait", lambda *a: submitted.append(a) or "{}")

    out = json.loads(module.agent_control.invoke({"action": "set_model", "provider": "openai"}))
    assert out["code"] == "invalid_args"
    assert "model" in out["summary"]
    assert submitted == []


def test_set_effort_submits_agent_control_action(monkeypatch):
    captured = {}

    def fake_submit(action, id_source):
        captured["action"] = action
        return json.dumps({"status": "completed", "code": "ok"})

    monkeypatch.setattr(module, "submit_and_wait", fake_submit)
    out = json.loads(
        module.agent_control.invoke(
            {"action": "set_effort", "conversation_id": "conv-1", "effort": "high"}
        )
    )

    assert out["status"] == "completed"
    assert captured["action"]["actionType"] == "agent.control"
    assert captured["action"]["args"] == {
        "action": "set_effort",
        "conversation_id": "conv-1",
        "effort": "high",
    }
    assert captured["action"]["origin"] == "user_delegated"


def test_inherit_global_needs_no_extra_fields(monkeypatch):
    captured = {}

    def fake_submit(action, id_source):
        captured["action"] = action
        return json.dumps({"status": "completed", "code": "ok"})

    monkeypatch.setattr(module, "submit_and_wait", fake_submit)
    json.loads(module.agent_control.invoke({"action": "inherit_global"}))

    assert captured["action"]["args"] == {"action": "inherit_global"}



def test_add_attachment_requires_path(monkeypatch):
    submitted = []
    monkeypatch.setattr(module, "submit_and_wait", lambda *a: submitted.append(a) or "{}")

    out = json.loads(module.agent_control.invoke({"action": "add_attachment"}))
    assert out["code"] == "invalid_args"
    assert "path" in out["summary"]
    assert submitted == []


def test_add_attachment_submits_relative_path(monkeypatch):
    captured = {}

    def fake_submit(action, id_source):
        captured["action"] = action
        return json.dumps({"status": "completed", "code": "ok"})

    monkeypatch.setattr(module, "submit_and_wait", fake_submit)
    json.loads(module.agent_control.invoke({"action": "add_attachment", "path": " docs/a.pdf "}))

    # 首尾空白要收敛：带空格的路径会被 Host 判成不存在，报错信息就指不到真问题。
    assert captured["action"]["args"] == {"action": "add_attachment", "path": "docs/a.pdf"}


def test_remove_attachment_submits_path(monkeypatch):
    captured = {}

    def fake_submit(action, id_source):
        captured["action"] = action
        return json.dumps({"status": "completed", "code": "ok"})

    monkeypatch.setattr(module, "submit_and_wait", fake_submit)
    json.loads(module.agent_control.invoke({"action": "remove_attachment", "path": "docs/a.pdf"}))

    assert captured["action"]["actionType"] == "agent.control"
    assert captured["action"]["args"]["path"] == "docs/a.pdf"



def test_append_text_rejects_blank(monkeypatch):
    submitted = []
    monkeypatch.setattr(module, "submit_and_wait", lambda *a: submitted.append(a) or "{}")

    out = json.loads(module.agent_control.invoke({"action": "append_text", "text": "   "}))
    assert out["code"] == "invalid_args"
    assert submitted == []


def test_replace_text_requires_expected_revision(monkeypatch):
    submitted = []
    monkeypatch.setattr(module, "submit_and_wait", lambda *a: submitted.append(a) or "{}")

    out = json.loads(module.agent_control.invoke({"action": "replace_text", "text": "x"}))
    assert out["code"] == "invalid_args"
    assert "expected_revision" in out["summary"]
    assert submitted == []


def test_replace_text_can_clear_the_draft(monkeypatch):
    captured = {}

    def fake_submit(action, id_source):
        captured["action"] = action
        return json.dumps({"status": "completed", "code": "ok"})

    monkeypatch.setattr(module, "submit_and_wait", fake_submit)
    # 空串是"清空草稿"的合法表达，不能在这一层被当成"没给 text"。
    json.loads(
        module.agent_control.invoke(
            {"action": "replace_text", "text": "", "expected_revision": "0:0"}
        )
    )
    assert captured["action"]["args"]["text"] == ""
