import pytest
from pydantic import ValidationError

from tlb_agent.core import app_control as contract
from tlb_agent.core import host_client


def _action(**overrides):
    payload = {
        "schemaVersion": 1,
        "id": "11111111-1111-1111-1111-111111111111",
        "actionType": "settings.open_tab",
        "args": {},
        "origin": "user_delegated",
        "reason": "user asked to open settings",
        "idempotencyKey": "idem-1",
        "visibility": "foreground",
        "createdAt": "2026-09-07T06:00:00.000Z",
        "expiresAt": "2026-09-07T06:02:00.000Z",
    }
    payload.update(overrides)
    return payload


def test_action_schema_rejects_forged_risk_level():
    with pytest.raises(ValidationError):
        contract.AppAction.model_validate({**_action(), "riskLevel": "L0"})


def test_action_schema_rejects_unknown_fields():
    with pytest.raises(ValidationError):
        contract.AppAction.model_validate({**_action(), "tauriCommand": "export_credentials"})


def test_snapshot_schema_rejects_secrets_and_absolute_paths():
    with pytest.raises(ValidationError):
        contract.AppStateSnapshot.model_validate(
            {
                "schemaVersion": 1,
                "capturedAt": "2026-09-07T06:00:00.000Z",
                "activeProject": {"id": "p1", "title": "Trilobite"},
                "runtime": {"hostOnline": True, "sidecarOnline": True},
                "ui": {
                    "bridgeConnected": False,
                    "view": None,
                    "currentFile": None,
                    "pendingUnsavedDecision": None,
                    "settingsTab": None,
                },
                "supportedActions": ["settings.open_tab"],
                "apiKey": "sk-secret",
            }
        )


def test_snapshot_accepts_host_navigation_fields():
    """Host 快照新增的界面定位字段必须能解析。

    模型是 extra="forbid"：Host 加字段而这里没跟上时，整份快照校验失败，
    get_app_state 连带语音/机器人的 open_workspace_file（要读 workspaceProjectId）
    一起报错，表现成"文件打不开"。
    """
    snapshot = contract.AppStateSnapshot.model_validate(
        {
            "schemaVersion": 1,
            "capturedAt": "2026-09-07T06:00:00.000Z",
            "activeProject": {"id": "p1", "title": "Trilobite"},
            "runtime": {"hostOnline": True, "sidecarOnline": True},
            "ui": {
                "bridgeConnected": True,
                "view": "workspace",
                "currentFile": "output/deck.pptx",
                "workspaceProjectId": "p1",
                "pendingUnsavedDecision": False,
                "settingsTab": "llm",
                "activeProjectId": "p1",
                "activeProjectTab": "requirements",
                "gallerySection": "knowledge",
            },
            "supportedActions": ["workspace.open_file"],
        }
    )
    assert snapshot.ui.workspace_project_id == "p1"
    assert snapshot.ui.active_project_id == "p1"
    assert snapshot.ui.active_project_tab == "requirements"
    assert snapshot.ui.gallery_section == "knowledge"


def test_accepted_receipt_is_not_terminal():
    receipt = contract.AppActionReceipt.model_validate(
        {
            "actionId": "11111111-1111-1111-1111-111111111111",
            "status": "accepted",
            "code": "ok",
            "summary": "queued",
            "auditEventId": "22222222-2222-2222-2222-222222222222",
        }
    )
    assert contract.is_terminal_receipt(receipt) is False


@pytest.mark.parametrize("code", ["unsupported", "not_ready", "revision_conflict",
                                   "busy", "user_interrupted", "partial_failure"])
def test_receipt_accepts_ui_v2_codes(code):
    """UI 的 v2 动作会产出这些回执码；少登记一个，语音侧就只能报 unknown。"""
    receipt = contract.AppActionReceipt.model_validate(
        {
            "actionId": "11111111-1111-1111-1111-111111111111",
            "status": "rejected",
            "code": code,
            "summary": "document is not ready",
            "auditEventId": "22222222-2222-2222-2222-222222222222",
        }
    )
    assert receipt.code == code


def test_get_app_state_uses_host_state_route(monkeypatch):
    seen = {}

    def fake_send(method, path, payload=None, *, timeout=30):
        seen["method"] = method
        seen["path"] = path
        return 200, {
            "schemaVersion": 1,
            "capturedAt": "2026-09-07T06:00:00.000Z",
            "activeProject": {"id": "p1", "title": "Demo"},
            "runtime": {"hostOnline": True, "sidecarOnline": True},
            "ui": {
                "bridgeConnected": False,
                "view": None,
                "currentFile": None,
                "pendingUnsavedDecision": None,
                "settingsTab": None,
            },
            "supportedActions": ["navigation.open_view"],
        }

    monkeypatch.setattr(host_client, "_send", fake_send)
    snapshot = host_client.get_app_state()
    assert seen == {"method": "GET", "path": "/app/state"}
    assert snapshot["activeProject"]["title"] == "Demo"
    raw = str(snapshot).lower()
    assert "token" not in raw
    assert "api_key" not in raw
    assert "apikey" not in raw


def test_submit_app_action_returns_receipt_on_http_400(monkeypatch):
    seen = {}

    def fake_send(method, path, payload=None, *, timeout=30):
        seen["method"] = method
        seen["path"] = path
        seen["payload"] = payload
        return 400, {
            "actionId": payload["id"],
            "status": "rejected",
            "code": "policy_denied",
            "summary": "action type is not registered",
            "auditEventId": "33333333-3333-3333-3333-333333333333",
        }

    monkeypatch.setattr(host_client, "_send", fake_send)
    receipt = host_client.submit_app_action(
        _action(actionType="credentials.export")
    )
    assert seen["method"] == "POST"
    assert seen["path"] == "/app/actions"
    assert receipt["status"] == "rejected"
    assert contract.is_terminal_receipt(
        contract.AppActionReceipt.model_validate(receipt)
    )


def test_get_app_action_queries_receipt(monkeypatch):
    def fake_send(method, path, payload=None, *, timeout=30):
        assert method == "GET"
        assert path == "/app/actions/11111111-1111-1111-1111-111111111111"
        return 200, {
            "actionId": "11111111-1111-1111-1111-111111111111",
            "status": "accepted",
            "code": "ok",
            "summary": "awaiting UI acknowledgement",
            "auditEventId": "44444444-4444-4444-4444-444444444444",
        }

    monkeypatch.setattr(host_client, "_send", fake_send)
    receipt = host_client.get_app_action("11111111-1111-1111-1111-111111111111")
    assert receipt["status"] == "accepted"
    assert contract.is_terminal_receipt(
        contract.AppActionReceipt.model_validate(receipt)
    ) is False
