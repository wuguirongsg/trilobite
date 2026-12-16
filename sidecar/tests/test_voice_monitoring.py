from types import SimpleNamespace
from unittest.mock import Mock
import time

from tlb_agent.voice.monitoring import Monitoring, WatchTask, StartObservation
from tlb_agent.voice.read_tools import ARGUMENTS, VOICE_CORE_TOOLS


def supervisor(status="running", run_id="r"):
    run = SimpleNamespace(run_id=run_id, conversation_id="c", status=status)
    return SimpleNamespace(get_run=Mock(return_value=run), active_runs=lambda: [run]), run


def test_bound_run_restart_dedup_and_ack(tmp_path):
    store = Monitoring(tmp_path)
    sup, run = supervisor()
    first = store.watch(WatchTask(run_id="r").model_dump(), sup)
    assert first["monitor_id"] == store.watch(WatchTask(run_id="r").model_dump(), sup)["monitor_id"]
    assert not store.notices(sup)
    # Focus/new conversation runs must never replace the watched run.
    sup.active_runs = lambda: []
    run.status = "completed"
    restored = Monitoring(tmp_path)
    notices = restored.notices(sup)
    assert len(notices) == 1
    assert notices[0]["run_id"] == "r"
    assert notices[0]["state"] == "completed"
    sup.get_run.assert_called_with("r")
    assert restored.notices(sup) == notices
    restored.ack(notices[0]["notification_id"])
    assert not restored.notices(sup)


def test_failure_cancel_expiry_are_never_completion(tmp_path):
    for status in ["failed", "cancelled", "running"]:
        store = Monitoring(tmp_path / status)
        sup, run = supervisor()
        identity = store.watch(WatchTask(run_id="r", minutes=1).model_dump(), sup)["monitor_id"]
        run.status = status
        if status == "running":
            with store.db() as db:
                db.execute("UPDATE watches SET expires=0")
        notice = store.notices(sup)[0]
        assert notice["state"] != "completed"
        store.stop(identity)
        assert not store.notices(sup)


def test_finished_missing_and_candidates(tmp_path):
    store = Monitoring(tmp_path)
    sup, run = supervisor("completed")
    assert store.watch(WatchTask(run_id="r").model_dump(), sup)["error"] == "run_already_ended"
    sup.get_run.return_value = None
    assert store.watch(WatchTask(run_id="bad").model_dump(), sup)["error"] == "run_not_found"
    assert store.watch(WatchTask().model_dump(), sup)["state"] == "select_run"


def test_visual_mailbox_is_bounded_and_reports_actual_status(tmp_path):
    store = Monitoring(tmp_path)
    args = StartObservation(condition="build failed").model_dump()
    first = store.enqueue("start", args)
    assert first["state"] == "needs_user"
    assert store.list()["visual"]["state"] == "unavailable"
    assert not store.enqueue("start", args)["ok"]
    store.visual = {"state": "observing", "observed_at": time.time()}
    assert store.list()["visual"]["state"] == "observing"
    store.visual["observed_at"] -= 11
    assert store.list()["visual"]["state"] == "unavailable"


def test_monitor_tools_reachable_from_initial_voice_schema():
    for name in ["watch_task", "start_observation", "query_observation", "list_observations", "stop_observation"]:
        assert name in ARGUMENTS
        assert name in VOICE_CORE_TOOLS


def test_vision_match_is_idempotent_and_ackable(tmp_path):
    store = Monitoring(tmp_path)
    sup, _ = supervisor()
    first = store.match("vision:s:1", "你拿起了茶杯")
    assert first["ok"] and not first["duplicate"]
    assert first["notification_id"].startswith("vision-")
    # 同一帧重复上报：幂等，不再产生第二条通知
    again = store.match("vision:s:1", "你拿起了茶杯")
    assert again["duplicate"] and "notification_id" not in again
    notices = store.notices(sup)
    assert [n["notification_id"] for n in notices] == [first["notification_id"]]
    assert notices[0]["text"] == "你拿起了茶杯"
    store.ack(first["notification_id"])
    assert not store.notices(sup)


def test_vision_match_queues_ahead_of_task_notices(tmp_path):
    store = Monitoring(tmp_path)
    sup, run = supervisor()
    store.watch(WatchTask(run_id="r").model_dump(), sup)
    run.status = "completed"
    store.match("vision:s:2", "画面里出现茶杯")
    notices = store.notices(sup)
    assert notices[0]["notification_id"].startswith("vision-")
    assert notices[1]["run_id"] == "r"
