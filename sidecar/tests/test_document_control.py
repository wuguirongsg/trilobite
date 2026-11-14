"""document_control 的参数校验。

关键点：不合法输入必须在**发出动作之前**被拦下。否则会留下一个
actionId 已经落盘、界面收到却执行不了的记录，恢复循环里还会再撞一次。
"""

import json

from tlb_agent.tools import document_control as module


def test_unknown_action_is_rejected_before_submitting(monkeypatch):
    submitted = []
    monkeypatch.setattr(module, "submit_and_wait", lambda *a: submitted.append(a) or "{}")
    out = json.loads(module.document_control.invoke({"action": "slideshow"}))
    assert out["status"] == "rejected"
    assert out["code"] == "invalid_args"
    assert "show_page" in out["summary"]
    assert submitted == []


def test_show_page_without_page_is_rejected(monkeypatch):
    submitted = []
    monkeypatch.setattr(module, "submit_and_wait", lambda *a: submitted.append(a) or "{}")
    out = json.loads(module.document_control.invoke({"action": "show_page"}))
    assert out["code"] == "invalid_args"
    assert submitted == []


def test_non_positive_page_is_rejected(monkeypatch):
    submitted = []
    monkeypatch.setattr(module, "submit_and_wait", lambda *a: submitted.append(a) or "{}")
    for page in (0, -3):
        out = json.loads(module.document_control.invoke({"action": "show_page", "page": page}))
        assert out["code"] == "invalid_args"
    assert submitted == []


def test_present_without_page_submits_document_control(monkeypatch):
    captured = {}

    def fake_submit(action, id_source):
        captured["action"] = action
        captured["id_source"] = id_source
        return json.dumps({"status": "completed", "code": "ok"})

    monkeypatch.setattr(module, "submit_and_wait", fake_submit)
    out = json.loads(module.document_control.invoke({"action": "present"}))
    assert out["status"] == "completed"
    assert captured["action"]["actionType"] == "document.control"
    assert captured["action"]["args"] == {"action": "present"}
    assert captured["action"]["origin"] == "user_delegated"


def test_show_page_carries_the_page_number(monkeypatch):
    captured = {}

    def fake_submit(action, id_source):
        captured["action"] = action
        return json.dumps({"status": "completed", "code": "ok"})

    monkeypatch.setattr(module, "submit_and_wait", fake_submit)
    json.loads(module.document_control.invoke({"action": "show_page", "page": 7}))
    assert captured["action"]["args"] == {
        "action": "show_page",
        "page": 7,
        "include_text": True,
    }



def test_include_text_defaults_to_true_and_can_be_disabled(monkeypatch):
    captured = {}

    def fake_submit(action, id_source):
        captured["action"] = action
        return json.dumps({"status": "completed", "code": "ok"})

    monkeypatch.setattr(module, "submit_and_wait", fake_submit)

    json.loads(module.document_control.invoke({"action": "show_page", "page": 2}))
    assert captured["action"]["args"]["include_text"] is True

    json.loads(
        module.document_control.invoke(
            {"action": "show_page", "page": 2, "include_text": False}
        )
    )
    assert captured["action"]["args"]["include_text"] is False


def test_present_does_not_send_include_text(monkeypatch):
    captured = {}

    def fake_submit(action, id_source):
        captured["action"] = action
        return json.dumps({"status": "completed", "code": "ok"})

    monkeypatch.setattr(module, "submit_and_wait", fake_submit)
    json.loads(module.document_control.invoke({"action": "present"}))
    assert "include_text" not in captured["action"]["args"]
