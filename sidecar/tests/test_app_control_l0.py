import json

from tlb_agent.core import host_client
from tlb_agent.tools import app_control as tools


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



def test_action_identity_is_stable_within_one_tool_call():
    from tlb_agent.core import app_action_origin as origin

    token = origin.bind("run-1", "call-1")
    try:
        first = origin.action_identity("navigation.open_view", {"view": "agent"})
        second = origin.action_identity("navigation.open_view", {"view": "agent"})
    finally:
        origin.reset(token)
    assert first == second
    assert first[2] == "run"


def test_action_identity_differs_across_tool_calls():
    from tlb_agent.core import app_action_origin as origin

    token = origin.bind("run-1", "call-1")
    try:
        first = origin.action_identity("navigation.open_view", {"view": "agent"})
    finally:
        origin.reset(token)
    token = origin.bind("run-1", "call-2")
    try:
        second = origin.action_identity("navigation.open_view", {"view": "agent"})
    finally:
        origin.reset(token)
    assert first[0] != second[0]


def test_action_identity_without_context_is_random_and_labeled():
    from tlb_agent.core import app_action_origin as origin

    first = origin.action_identity("navigation.open_view", {"view": "agent"})
    second = origin.action_identity("navigation.open_view", {"view": "agent"})
    assert first[0] != second[0]
    assert first[2] == "random"


def test_envelope_reports_unknown_execution_on_transport_error(monkeypatch):
    def boom(action):
        raise RuntimeError("connection reset")

    monkeypatch.setattr(host_client, "submit_app_action", boom)
    action, source = tools._build_action(
        "navigation.open_view", {"view": "agent"}, "user asked"
    )
    out = json.loads(tools.submit_and_wait(action, source))
    assert out["actionId"] == action["id"]
    assert out["executionKnown"] is False
    assert "不要直接重发" in out["note"]



def test_record_intent_persists_one_line_per_action(tmp_path, monkeypatch):
    from tlb_agent.core import app_action_origin as origin
    from tlb_agent.core import paths

    monkeypatch.setattr(paths, "scratch_dir", lambda: tmp_path)
    token = origin.bind("run-9", "call-9")
    try:
        status = origin.record_intent(
            {"id": "a-1", "actionType": "navigation.open_view", "args": {"view": "agent"}}
        )
    finally:
        origin.reset(token)

    assert status == "recorded"
    written = list((tmp_path / "app-action-intents").glob("*.jsonl"))
    assert len(written) == 1
    assert '"actionId": "a-1"' in written[0].read_text(encoding="utf-8")


def test_submit_is_abandoned_when_intent_cannot_be_persisted(monkeypatch):
    from tlb_agent.core import app_action_origin as origin

    def boom(state, record):
        raise OSError("disk full")

    submitted: list[dict] = []
    token = origin.bind("run-9", "call-9")
    try:
        monkeypatch.setattr(origin, "_persist_intent", boom)
        monkeypatch.setattr(
            host_client,
            "submit_app_action",
            lambda action: submitted.append(action) or {"status": "completed"},
        )
        action, source = tools._build_action(
            "navigation.open_view", {"view": "agent"}, "user asked"
        )
        out = json.loads(tools.submit_and_wait(action, source))
    finally:
        origin.reset(token)

    assert out["intentLedger"] == "failed"
    assert out["status"] == "rejected"
    assert out["executionKnown"] is True
    assert submitted == [], "意图没落盘时不得提交动作"


def test_record_intent_without_run_identity_is_reported_as_unavailable():
    from tlb_agent.core import app_action_origin as origin

    assert origin.record_intent({"id": "a-2", "actionType": "navigation.open_view"}) == "unavailable"
