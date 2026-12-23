import json

from tlb_agent.core import host_client
from tlb_agent.tools.terminal import terminal_observe, terminal_send, terminal_sessions


def test_terminal_tools_keep_explicit_target_and_epoch(monkeypatch):
    requests = []
    monkeypatch.setattr(host_client, "terminal_state", lambda: {"sessions": [{"session_id": "one"}]})
    monkeypatch.setattr(host_client, "terminal_op", lambda op: requests.append(op) or {"status": "input_written", "command_completed": False})
    assert json.loads(terminal_sessions.invoke({}))["sessions"][0]["session_id"] == "one"
    terminal_observe.invoke({"session_id": "one"})
    result = json.loads(terminal_send.invoke({"session_id": "one", "epoch": 7, "action_id": "stable", "data": "pwd\r"}))
    assert requests == [
        {"action": "observe", "session_id": "one"},
        {"action": "send", "session_id": "one", "epoch": 7, "action_id": "stable", "data": "pwd\r"},
    ]
    assert result["command_completed"] is False


def test_unknown_result_is_not_retried(monkeypatch):
    requests = []
    def failed(op):
        requests.append(op)
        raise TimeoutError("receipt lost")
    monkeypatch.setattr(host_client, "terminal_op", failed)
    result = json.loads(terminal_send.invoke({"session_id": "one", "epoch": 7, "action_id": "stable", "data": "pwd\r"}))
    assert len(requests) == 1
    assert result["status"] == "unknown"
    assert result["action_id"] == "stable"


def test_invalid_payload_does_not_reach_host(monkeypatch):
    def unexpected(_):
        raise AssertionError("must not send")
    monkeypatch.setattr(host_client, "terminal_op", unexpected)
    result = json.loads(terminal_send.invoke({"session_id": "one", "epoch": 7, "action_id": "stable", "data": "中" * 6000}))
    assert result["status"] == "not_sent"
