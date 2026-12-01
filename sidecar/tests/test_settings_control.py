"""settings_control 的参数形态与语义边界。

三条边界要守住：
1. stage 缺 changes、commit 缺 draftId 在发出动作之前拦下，否则会落一条界面
   执行不了的记录；
2. 每个动作只带它需要的键，不多塞——Host 是严格键校验；
3. 激活类 action（activate 等）不由本工具放行，工具层不能假装支持。
"""

import json

from tlb_agent.tools import settings_control as module


def _capture(monkeypatch):
    calls = []

    def fake_submit(action, id_source):
        calls.append(action)
        return json.dumps({"ok": True, "status": "completed", "code": "ok", "summary": "ok"})

    monkeypatch.setattr(module, "submit_and_wait", fake_submit)
    return calls


def test_read_requires_section(monkeypatch):
    calls = _capture(monkeypatch)
    out = json.loads(module.settings_control.invoke({"action": "read", "section": ""}))
    assert out["code"] == "invalid_args"
    assert calls == []


def test_read_builds_settings_read(monkeypatch):
    calls = _capture(monkeypatch)
    module.settings_control.invoke({"action": "read", "section": "appearance"})
    assert calls[0]["actionType"] == "settings.read"
    assert calls[0]["args"] == {"section": "appearance"}


def test_stage_without_changes_is_rejected(monkeypatch):
    calls = _capture(monkeypatch)
    out = json.loads(module.settings_control.invoke({"action": "stage", "section": "appearance"}))
    assert out["code"] == "invalid_args"
    assert calls == []


def test_stage_carries_changes_and_optional_draft(monkeypatch):
    calls = _capture(monkeypatch)
    module.settings_control.invoke(
        {
            "action": "stage",
            "section": "appearance",
            "changes": {"theme": "dark"},
            "draft_id": "draft-1",
        }
    )
    assert calls[0]["actionType"] == "settings.stage"
    assert calls[0]["args"] == {
        "section": "appearance",
        "changes": {"theme": "dark"},
        "draftId": "draft-1",
    }


def test_commit_requires_draft_id(monkeypatch):
    calls = _capture(monkeypatch)
    out = json.loads(module.settings_control.invoke({"action": "commit", "section": "appearance"}))
    assert out["code"] == "invalid_args"
    assert "draftId" in out["summary"]
    assert calls == []


def test_commit_carries_draft_revision(monkeypatch):
    calls = _capture(monkeypatch)
    module.settings_control.invoke(
        {
            "action": "commit",
            "section": "llm_profile",
            "draft_id": "draft-2",
            "draft_revision": 3,
        }
    )
    assert calls[0]["args"] == {
        "section": "llm_profile",
        "draftId": "draft-2",
        "draftRevision": 3,
    }


def test_discard_without_draft_id_is_allowed(monkeypatch):
    calls = _capture(monkeypatch)
    module.settings_control.invoke({"action": "discard", "section": "appearance"})
    assert calls[0]["actionType"] == "settings.discard"
    assert calls[0]["args"] == {"section": "appearance"}


def test_activate_only_applies_to_llm_profile(monkeypatch):
    calls = _capture(monkeypatch)
    # 主题与语言本来就是即时生效，没有「激活」这一步。
    out = json.loads(
        module.settings_control.invoke({"action": "activate", "section": "appearance"})
    )
    assert out["code"] == "invalid_args"
    assert calls == []


def test_activate_builds_settings_activate(monkeypatch):
    calls = _capture(monkeypatch)
    module.settings_control.invoke({"action": "activate", "section": "llm_profile"})
    assert calls[0]["actionType"] == "settings.activate"
    assert calls[0]["args"] == {"section": "llm_profile"}
