from __future__ import annotations

import threading
import time

from tlb_agent.autonomy.organism.adapters.lab import LabEnvironment, LabExecutor
from tlb_agent.autonomy.organism.models import ActionKind, EpisodeStatus, Frontier
from tlb_agent.autonomy.organism.service import (
    OrganismService,
    ProbeOutcome,
    RoundRobinPolicy,
    _summarize_observation,
)


def _wait_until(predicate, timeout: float = 3.0, interval: float = 0.005) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return False


class FakeExecutor:
    def __init__(
        self,
        *,
        delay: float = 0.0,
        block: threading.Event | None = None,
        fail: bool = False,
    ) -> None:
        self.delay = delay
        self.block = block
        self.fail = fail
        self.calls = 0

    def initial_frontiers(self) -> list[Frontier]:
        return [
            Frontier(id="f1", source_ref="fake:f1", slot_epoch=0),
            Frontier(id="f2", source_ref="fake:f2", slot_epoch=1),
        ]

    def schema(self) -> dict:
        return {"adapter": "fake"}

    def execute(self, impulse, decision) -> ProbeOutcome:
        self.calls += 1
        if self.block is not None:
            self.block.wait(2.0)
        if self.delay:
            time.sleep(self.delay)
        if self.fail:
            raise RuntimeError("boom")
        return ProbeOutcome(
            episode_id=impulse.episode_id,
            step=0,
            observation_after=f"obs-{self.calls}",
            evidence_hash=f"hash-{self.calls}",
        )


def _service(tmp_path, executor, **overrides) -> OrganismService:
    params = {
        "tick_interval": 0.01,
        "decision_interval": 0.0,
        "operation_timeout": 5.0,
    }
    params.update(overrides)
    return OrganismService(tmp_path, executor=executor, **params)


def test_runs_decisions_without_chat(tmp_path) -> None:
    service = _service(tmp_path, FakeExecutor())
    service.start()
    try:
        assert _wait_until(lambda: service.snapshot()["episodes"]["completed"] >= 1)
        snapshot = service.snapshot()
        assert snapshot["decisions"] >= 1
        assert snapshot["last_impulse"] is not None
        assert snapshot["last_outcome"] is not None
        assert snapshot["timeline"]
    finally:
        service.stop()


def test_only_one_episode_in_flight(tmp_path) -> None:
    block = threading.Event()
    executor = FakeExecutor(block=block)
    service = _service(tmp_path, executor)
    service.start()
    try:
        assert _wait_until(lambda: service.snapshot()["episodes"]["in_flight"] is not None)
        assert service.next_decision() is None
        running = service._store.list_episodes(status=EpisodeStatus.RUNNING)
        assert len(running) == 1
    finally:
        block.set()
        service.stop()


def test_pause_blocks_then_resume_continues(tmp_path) -> None:
    service = _service(tmp_path, FakeExecutor())
    service.start()
    try:
        assert _wait_until(lambda: service.snapshot()["episodes"]["completed"] >= 1)
        paused = service.pause()
        assert paused["paused"] is True
        assert paused["lifecycle"] == "paused"
        decisions = paused["decisions"]
        time.sleep(0.08)
        assert service.snapshot()["decisions"] == decisions

        resumed = service.resume()
        assert resumed["paused"] is False
        assert _wait_until(
            lambda: service.snapshot()["decisions"] > decisions
        )
    finally:
        service.stop()


def test_pause_flag_survives_restart(tmp_path) -> None:
    service = _service(tmp_path, FakeExecutor())
    service.pause()

    restarted = _service(tmp_path, FakeExecutor())

    assert restarted.snapshot()["paused"] is True
    assert restarted.snapshot()["lifecycle"] == "paused"


def test_snapshot_is_a_cached_copy(tmp_path) -> None:
    service = _service(tmp_path, FakeExecutor())
    snapshot = service.snapshot()
    snapshot["decisions"] = 999

    assert service.snapshot()["decisions"] != 999


def test_slow_probe_does_not_block_ticks(tmp_path) -> None:
    executor = FakeExecutor(delay=0.3)
    service = _service(tmp_path, executor, tick_interval=0.005)
    service.start()
    try:
        assert _wait_until(lambda: service.snapshot()["episodes"]["in_flight"] is not None)
        ticks_at_probe = service.snapshot()["ticks"]
        time.sleep(0.15)
        later = service.snapshot()
        assert later["ticks"] > ticks_at_probe + 5
        assert later["episodes"]["in_flight"] is not None
    finally:
        service.stop()


def test_budget_disabled_never_waits(tmp_path) -> None:
    service = _service(tmp_path, FakeExecutor())
    service.start()
    try:
        assert _wait_until(lambda: service.snapshot()["episodes"]["completed"] >= 1)
        snapshot = service.snapshot()
        assert snapshot["budget_enforced"] is False
        assert snapshot["lifecycle"] != "budget_wait"
        assert service._store.budget_ledger_count() == 0
    finally:
        service.stop()


def test_operation_timeout_marks_episode_timeout(tmp_path) -> None:
    service = _service(
        tmp_path, FakeExecutor(delay=0.5), operation_timeout=0.05
    )
    service.start()
    try:
        assert _wait_until(lambda: service.snapshot()["episodes"]["completed"] >= 1)
        episode_id = service.snapshot()["last_outcome"]["episode_id"]
        assert service._store.get_episode(episode_id).status is EpisodeStatus.TIMEOUT
    finally:
        service.stop()


def test_failed_probe_is_recorded_as_failure(tmp_path) -> None:
    service = _service(tmp_path, FakeExecutor(fail=True))
    service.start()
    try:
        assert _wait_until(lambda: service.snapshot()["episodes"]["completed"] >= 1)
        episode_id = service.snapshot()["last_outcome"]["episode_id"]
        assert service._store.get_episode(episode_id).status is EpisodeStatus.FAILED
        assert service.snapshot()["last_outcome"]["error"]
    finally:
        service.stop()


def test_complete_probe_is_single_settlement(tmp_path) -> None:
    executor = FakeExecutor()
    service = _service(tmp_path, executor)
    impulse = service.next_decision()
    assert impulse is not None
    episode_id = impulse["episode_id"]
    outcome = ProbeOutcome(
        episode_id=episode_id, observation_after="once", evidence_hash="h"
    )

    service.complete_probe(outcome)
    service.complete_probe(outcome)

    assert len(service._store.list_probes(episode_id)) == 1
    assert service._store.get_episode(episode_id).status is EpisodeStatus.COMPLETED


def test_round_robin_policy_uses_rule_origin(tmp_path) -> None:
    service = _service(tmp_path, FakeExecutor(), policy=RoundRobinPolicy(ActionKind.SAMPLE))
    impulse = service.next_decision()

    assert impulse is not None
    assert impulse["trigger_origin"] == "rule"
    assert impulse["action_kind"] == "sample"


def test_unavailable_without_executor(tmp_path) -> None:
    service = OrganismService(tmp_path, executor=None)
    snapshot = service.tick(now=1.0)

    assert snapshot["available"] is False
    # Without the organism dependency group / executor the loop must read as
    # unavailable, not as a working-but-idle loop.
    assert snapshot["lifecycle"] == "unavailable"
    assert snapshot["reason"]
    service.start()
    time.sleep(0.02)
    assert service.snapshot()["decisions"] == 0
    service.stop()


def test_lab_executor_wires_frontiers_and_probes(tmp_path) -> None:
    env = LabEnvironment(seed=21)
    service = _service(tmp_path, LabExecutor(env))
    impulse = service.next_decision()
    assert impulse is not None
    outcome = ProbeOutcome(episode_id=impulse["episode_id"], observation_after="ok")

    assert len(service.snapshot()["frontiers"]) == 4
    service.complete_probe(outcome)
    assert service._store.get_episode(impulse["episode_id"]) is not None


def test_next_decision_at_is_wall_clock(tmp_path) -> None:
    service = _service(tmp_path, FakeExecutor())
    service._next_decision_at = 105.0

    snapshot = service.tick(now=100.0)

    assert abs(snapshot["next_decision_at"] - (time.time() + 5.0)) < 1.0


def test_summarize_observation_is_readable() -> None:
    summary = _summarize_observation(
        '{"object_id":"obj-1","probe_index":2,"value":0.5,"availability":"ok"}'
    )

    assert "object_id=obj-1" in summary
    assert "value=0.5" in summary
    assert _summarize_observation("") == "probe returned no content"
    assert _summarize_observation("not json") == "not json"


def test_investigate_outcome_records_discovery(tmp_path) -> None:
    service = _service(tmp_path, FakeExecutor())
    impulse = service.next_decision()
    assert impulse is not None

    service.complete_probe(
        ProbeOutcome(
            episode_id=impulse["episode_id"],
            observation_after='{"question":"Do the two paths differ?","source_ref":"README.md"}',
            tool_receipt={
                "question": "Do the two paths differ?",
                "evidence_refs": ["docs/a.md", "docs/b.md"],
                "status": "pending",
                "verification": "unverified",
            },
        )
    )

    discoveries = service._store.list_discoveries()
    assert discoveries[0].question == "Do the two paths differ?"
    assert discoveries[0].evidence_refs == ("docs/a.md", "docs/b.md")
    assert discoveries[0].status.value == "pending"
    assert service.snapshot()["discoveries"]


def test_refuted_discovery_keeps_counterevidence(tmp_path) -> None:
    service = _service(tmp_path, FakeExecutor())
    impulse = service.next_decision()
    assert impulse is not None

    service.complete_probe(
        ProbeOutcome(
            episode_id=impulse["episode_id"],
            observation_after="{}",
            tool_receipt={
                "question": "Is the doc out of date?",
                "evidence_refs": ["docs/a.md"],
                "counterevidence_refs": ["docs/b.md"],
                "status": "refuted",
            },
        )
    )

    discovery = service._store.list_discoveries()[0]
    assert discovery.status.value == "refuted"
    assert discovery.counterevidence_refs == ("docs/b.md",)


def test_theme_persists_and_supersedes_previous(tmp_path) -> None:
    service = _service(tmp_path, FakeExecutor())
    first = service.next_decision()
    assert first is not None
    service.complete_probe(
        ProbeOutcome(
            episode_id=first["episode_id"],
            observation_after="{}",
            tool_receipt={
                "question": "q1",
                "theme": "run modes",
                "evidence_refs": ["docs/a.md"],
                "status": "pending",
                "follow_up_questions": ["which mode is current?"],
            },
        )
    )

    frontier = service._store.get_frontier(first["frontier_id"])
    assert frontier is not None
    assert frontier.prediction_task.get("theme") == "run modes"
    assert frontier.prediction_task.get("open_questions") == [
        "which mode is current?"
    ]

    second = service.next_decision()
    assert second is not None
    service.complete_probe(
        ProbeOutcome(
            episode_id=second["episode_id"],
            observation_after="{}",
            tool_receipt={
                "question": "q2",
                "theme": "run modes",
                "evidence_refs": ["docs/b.md"],
                "status": "pending",
            },
        )
    )

    discoveries = service._store.list_discoveries()
    latest = next(item for item in discoveries if item.question == "q2")
    assert latest.theme == "run modes"
    assert latest.supersedes is not None
