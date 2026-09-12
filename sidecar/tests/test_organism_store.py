from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from tlb_agent.autonomy.organism.models import (
    ORGANISM_SCHEMA_VERSION,
    ActionKind,
    Decision,
    Discovery,
    DiscoveryStatus,
    Episode,
    EpisodeStatus,
    Frontier,
    FrontierStatus,
    Measurement,
    MeasurementAvailability,
    Probe,
    ReadoutUpdate,
)
from tlb_agent.autonomy.organism.store import OrganismStore, SchemaVersionMismatch


def _store(tmp_path) -> OrganismStore:
    return OrganismStore(tmp_path / "organism.db")


def test_creates_schema_at_current_version(tmp_path) -> None:
    store = _store(tmp_path)

    assert store.schema_version == ORGANISM_SCHEMA_VERSION
    assert (tmp_path / "organism.db").is_file()
    assert store.budget_ledger_count() == 0


def test_rejects_newer_schema(tmp_path) -> None:
    path = tmp_path / "organism.db"
    store = _store(tmp_path)
    with store._connect() as conn:
        conn.execute("UPDATE meta SET value=? WHERE key='schema_version'", (str(999),))

    with pytest.raises(SchemaVersionMismatch):
        OrganismStore(path)


def test_frontier_upsert_and_fetch(tmp_path) -> None:
    store = _store(tmp_path)
    frontier = Frontier(
        source_ref="README.md",
        content_version="sha256:abc",
        stats={"samples": 2},
        status=FrontierStatus.ACTIVE,
    )
    store.upsert_frontier(frontier)

    loaded = store.get_frontier(frontier.id)
    assert loaded is not None
    assert loaded.source_ref == "README.md"
    assert loaded.stats["samples"] == 2

    store.upsert_frontier(Frontier(
        id=frontier.id,
        source_ref=frontier.source_ref,
        content_version="sha256:def",
        stats={"samples": 3},
    ))
    reloaded = store.get_frontier(frontier.id)
    assert reloaded is not None
    assert reloaded.content_version == "sha256:def"
    assert reloaded.stats["samples"] == 3
    assert len(store.list_frontiers()) == 1


def test_episode_insert_and_status_transition(tmp_path) -> None:
    store = _store(tmp_path)
    episode = Episode(frontier_id="f1", action=ActionKind.SAMPLE)
    store.insert_episode(episode)

    loaded = store.get_episode(episode.id)
    assert loaded is not None
    assert loaded.status is EpisodeStatus.PENDING

    store.update_episode_status(
        episode.id, EpisodeStatus.RUNNING, started_at=10.0
    )
    store.update_episode_status(
        episode.id, EpisodeStatus.COMPLETED, finished_at=12.0
    )

    done = store.get_episode(episode.id)
    assert done is not None
    assert done.status is EpisodeStatus.COMPLETED
    assert done.started_at == 10.0
    assert done.finished_at == 12.0
    assert [item.id for item in store.list_episodes(status=EpisodeStatus.COMPLETED)] == [
        episode.id
    ]


def test_decision_roundtrip_preserves_tensors(tmp_path) -> None:
    store = _store(tmp_path)
    decision = Decision(
        seq=7,
        input_snapshot=b"\x00\x01",
        neural_state_ref="ckpt:1",
        readout_r=b"\x02\x03",
        slot_mapping={"s0": "f1"},
        mask=(True, False, True),
        probabilities=(0.5, 0.0, 0.5),
        sampled_action=2,
        rng_state="seed",
        eligibility=b"\x04\x05",
        baseline=0.25,
    )
    store.insert_decision(decision)

    loaded = store.get_decision(decision.id)
    assert loaded is not None
    assert loaded.input_snapshot == b"\x00\x01"
    assert loaded.eligibility == b"\x04\x05"
    assert loaded.mask == (True, False, True)
    assert loaded.probabilities == (0.5, 0.0, 0.5)
    assert loaded.sampled_action == 2
    assert store.get_decision_by_seq(7) is not None


def test_probes_are_listed_by_step(tmp_path) -> None:
    store = _store(tmp_path)
    for step in (2, 0, 1):
        store.insert_probe(
            Probe(episode_id="e1", step=step, observation_after=f"obs{step}")
        )

    probes = store.list_probes("e1")

    assert [probe.step for probe in probes] == [0, 1, 2]
    assert [probe.observation_after for probe in probes] == ["obs0", "obs1", "obs2"]


def test_measurement_is_idempotent_per_episode_and_version(tmp_path) -> None:
    store = _store(tmp_path)
    first = Measurement(
        episode_id="e1",
        lp=0.4,
        v=0.2,
        reward=0.3,
        availability=MeasurementAvailability.OK,
    )
    second = Measurement(
        episode_id="e1",
        lp=-0.9,
        reward=-0.9,
        availability=MeasurementAvailability.OK,
    )

    assert store.insert_measurement(first) is True
    assert store.insert_measurement(second) is False

    loaded = store.get_measurement("e1")
    assert loaded is not None
    assert loaded.lp == 0.4
    assert loaded.reward == 0.3


def test_readout_update_is_idempotent_per_episode(tmp_path) -> None:
    store = _store(tmp_path)
    first = ReadoutUpdate(
        episode_id="e1",
        before_version="v0",
        after_version="v1",
        delta_norm=1.5,
        counterfactual_probs=(0.1, 0.9),
    )
    second = ReadoutUpdate(
        episode_id="e1",
        before_version="v1",
        after_version="v2",
        delta_norm=9.9,
    )

    assert store.insert_update(first) is True
    assert store.insert_update(second) is False

    loaded = store.get_update("e1")
    assert loaded is not None
    assert loaded.after_version == "v1"
    assert loaded.counterfactual_probs == (0.1, 0.9)


def test_discovery_roundtrip(tmp_path) -> None:
    store = _store(tmp_path)
    discovery = Discovery(
        question="Are these two paths describing different modes?",
        status=DiscoveryStatus.PENDING,
        evidence_refs=("workspace:README.md",),
        counterevidence_refs=(),
    )
    store.insert_discovery(discovery)

    loaded = store.list_discoveries()[0]
    assert loaded.question == discovery.question
    assert loaded.evidence_refs == ("workspace:README.md",)
    assert loaded.status is DiscoveryStatus.PENDING


def test_checkpoint_save_and_load_roundtrip(tmp_path) -> None:
    store = _store(tmp_path)
    first = store.save_checkpoint(b"weights-v1", created_at=1.0)
    second = store.save_checkpoint(b"weights-v2", created_at=2.0)

    loaded = store.load_active_checkpoint()

    assert loaded is not None
    assert loaded["version"] == second["version"]
    assert loaded["payload"] == b"weights-v2"
    assert second["version"] > first["version"]
    assert store.get_active_checkpoint_meta()["version"] == second["version"]


def test_checkpoint_falls_back_on_corrupt_file(tmp_path) -> None:
    store = _store(tmp_path)
    good = store.save_checkpoint(b"good", created_at=1.0)
    bad = store.save_checkpoint(b"bad", created_at=2.0)
    (Path(bad["file_path"])).write_bytes(b"tampered")

    loaded = store.load_active_checkpoint()

    assert loaded is not None
    assert loaded["version"] == good["version"]
    assert loaded["payload"] == b"good"
    assert store.get_active_checkpoint_meta()["version"] == good["version"]


def test_checkpoint_missing_file_falls_back(tmp_path) -> None:
    store = _store(tmp_path)
    good = store.save_checkpoint(b"good", created_at=1.0)
    bad = store.save_checkpoint(b"bad", created_at=2.0)
    Path(bad["file_path"]).unlink()

    loaded = store.load_active_checkpoint()

    assert loaded is not None
    assert loaded["version"] == good["version"]
    assert store.get_active_checkpoint_meta()["version"] == good["version"]


def test_checkpoint_returns_none_when_none_healthy(tmp_path) -> None:
    store = _store(tmp_path)

    assert store.load_active_checkpoint() is None
    assert store.get_active_checkpoint_meta() is None


def test_budget_ledger_stays_empty(tmp_path) -> None:
    store = _store(tmp_path)
    store.insert_episode(Episode(frontier_id="f1", action=ActionKind.SAMPLE))

    with store._connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM budget_ledger").fetchone()[0] == 0


def test_sqlite_wal_mode(tmp_path) -> None:
    store = _store(tmp_path)
    with store._connect() as conn:
        mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
    assert str(mode).lower() == "wal"
    assert isinstance(store, OrganismStore)
    _ = sqlite3.sqlite_version
