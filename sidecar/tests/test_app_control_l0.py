from inknote_agent.core import host_client
from inknote_agent.tools import app_control as tools


def test_get_app_state_tool_reads_host_snapshot(monkeypatch):
    monkeypatch.setattr(
        host_client,
        "get_app_state",
        lambda: {
            "schemaVersion": 1,
            "activeProject": {"id": "p1", "title": "Demo"},
            "ui": {"view": "workspace", "currentFile": "README.md"},
            "supportedActions": ["workspace.open_file"],
        },
    )
    out = tools.get_app_state.invoke({})
    assert "Demo" in out
    assert "README.md" in out


def test_open_workspace_file_submits_l0_action_and_waits_for_receipt(monkeypatch):
    seen = {}

    def fake_submit(action):
        seen["action"] = action
        return {
            "actionId": action["id"],
            "status": "accepted",
            "code": "ok",
            "summary": "queued",
            "auditEventId": "a1",
        }

    def fake_get(action_id):
        return {
            "actionId": action_id,
            "status": "completed",
            "code": "ok",
            "summary": "opened README.md",
            "result": {"path": "README.md"},
            "auditEventId": "a1",
        }

    monkeypatch.setattr(host_client, "submit_app_action", fake_submit)
    monkeypatch.setattr(host_client, "get_app_action", fake_get)
    monkeypatch.setattr(tools, "_sleep", lambda _seconds: None)
    out = tools.open_workspace_file.invoke({"path": "README.md", "reason": "user asked"})
    assert seen["action"]["actionType"] == "workspace.open_file"
    assert seen["action"]["origin"] == "user_delegated"
    assert seen["action"]["visibility"] == "foreground"
    assert seen["action"]["args"]["path"] == "README.md"
    assert "completed" in out
    assert "README.md" in out


def test_open_settings_tab_submits_registered_tab(monkeypatch):
    seen = {}
    monkeypatch.setattr(
        host_client,
        "submit_app_action",
        lambda action: seen.update(action) or {
            "actionId": action["id"],
            "status": "completed",
            "code": "ok",
            "summary": "settings tab opened",
            "auditEventId": "a1",
        },
    )
    out = tools.open_settings_tab.invoke({"tab": "tools", "reason": "user asked"})
    assert seen["actionType"] == "settings.open_tab"
    assert seen["args"]["tab"] == "tools"
    assert "completed" in out


def test_background_visibility_is_never_used_by_l0_tools(monkeypatch):
    seen = {}
    monkeypatch.setattr(
        host_client,
        "submit_app_action",
        lambda action: seen.update(action) or {
            "actionId": action["id"],
            "status": "completed",
            "code": "ok",
            "summary": "ok",
            "auditEventId": "a1",
        },
    )
    tools.open_view.invoke({"view": "agent", "reason": "user asked"})
    assert seen["origin"] == "user_delegated"
    assert seen["visibility"] == "foreground"
