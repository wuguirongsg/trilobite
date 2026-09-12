from __future__ import annotations

import asyncio

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from tlb_agent import server
from tlb_agent.autonomy.organism.adapters.lab import LabEnvironment, LabExecutor
from tlb_agent.autonomy.organism.models import ActionKind, Episode
from tlb_agent.autonomy.organism.service import OrganismService, ProbeOutcome


def _service(tmp_path, *, enabled: bool = False) -> OrganismService:
    return OrganismService(
        tmp_path,
        executor=LabExecutor(LabEnvironment(seed=1)),
        enabled=enabled,
        tick_interval=0.01,
        decision_interval=0.0,
    )


def _use(monkeypatch, service: OrganismService) -> None:
    monkeypatch.setattr(server, "get_organism_service", lambda: service)


def test_state_route_returns_snapshot_without_advancing(tmp_path, monkeypatch) -> None:
    service = _service(tmp_path)
    _use(monkeypatch, service)

    first = asyncio.run(server.organism_state())
    second = asyncio.run(server.organism_state())

    assert first["mode"] == "organism"
    assert first["available"] is False
    assert first["ticks"] == second["ticks"]


def test_config_route_enables_exploration(tmp_path, monkeypatch) -> None:
    service = _service(tmp_path)
    _use(monkeypatch, service)
    try:
        snapshot = asyncio.run(
            server.organism_config(
                server.OrganismConfigRequest(enabled=True, scope=["docs"])
            )
        )
        assert snapshot["available"] is True
        assert snapshot["scope"] == ["docs"]
        assert snapshot["budget_enforced"] is False
    finally:
        service.stop()


def test_config_rejects_arbitrary_weight_fields() -> None:
    with pytest.raises(ValidationError):
        server.OrganismConfigRequest(enabled=True, weights=[1.0, 2.0])


def test_lab_run_rejects_arbitrary_fields() -> None:
    with pytest.raises(ValidationError):
        server.OrganismLabRunRequest(seed=1, environment="real")


def test_episodes_route_paginates_without_gaps(tmp_path, monkeypatch) -> None:
    service = _service(tmp_path)
    _use(monkeypatch, service)
    for index in range(5):
        service._store.insert_episode(
            Episode(
                frontier_id=f"f{index}",
                action=ActionKind.SAMPLE,
                created_at=100.0 + index,
            )
        )

    page1 = asyncio.run(server.organism_episodes(limit=2))
    page2 = asyncio.run(server.organism_episodes(limit=2, cursor=page1["next_cursor"]))
    page3 = asyncio.run(server.organism_episodes(limit=2, cursor=page2["next_cursor"]))

    seen = [item["id"] for item in page1["items"] + page2["items"] + page3["items"]]
    assert len(seen) == len(set(seen)) == 5
    assert page3["next_cursor"] is None
    assert [item["frontier_id"] for item in page1["items"]] == ["f4", "f3"]


def test_episodes_route_rejects_invalid_cursor(tmp_path, monkeypatch) -> None:
    service = _service(tmp_path)
    _use(monkeypatch, service)

    with pytest.raises(HTTPException) as error:
        asyncio.run(server.organism_episodes(cursor="not-a-cursor!!"))

    assert error.value.status_code == 400


def test_episode_detail_route(tmp_path, monkeypatch) -> None:
    service = _service(tmp_path, enabled=True)
    _use(monkeypatch, service)
    impulse = service.next_decision()
    assert impulse is not None
    service.complete_probe(
        ProbeOutcome(
            episode_id=impulse["episode_id"], observation_after="read README"
        )
    )

    detail = asyncio.run(server.organism_episode(impulse["episode_id"]))

    assert detail["episode"]["action"] == "sample"
    assert detail["decision"]["seq"] == 0
    assert detail["probes"][0]["observation_after"] == "read README"
    assert "eligibility" not in detail["decision"]


def test_episode_detail_route_404(tmp_path, monkeypatch) -> None:
    service = _service(tmp_path)
    _use(monkeypatch, service)

    with pytest.raises(HTTPException) as error:
        asyncio.run(server.organism_episode("missing"))

    assert error.value.status_code == 404


def test_lab_run_is_workspace_free_and_reproducible(tmp_path, monkeypatch) -> None:
    service = _service(tmp_path)
    _use(monkeypatch, service)
    frontiers_before = len(service.snapshot()["frontiers"])

    run = asyncio.run(
        server.organism_lab_run(
            server.OrganismLabRunRequest(seed=5, scenario="smoke", steps=6)
        )
    )
    fetched = asyncio.run(server.organism_lab_run_detail(run["id"]))

    assert run["seed"] == 5
    assert len(run["probes"]) == 6
    assert "kind" not in run["probes"][0]
    assert (service.data_dir / "lab-runs" / f"{run['id']}.json").is_file()
    assert fetched["id"] == run["id"]
    assert len(service.snapshot()["frontiers"]) == frontiers_before


def test_lab_run_detail_rejects_path_traversal(tmp_path, monkeypatch) -> None:
    service = _service(tmp_path)
    _use(monkeypatch, service)

    with pytest.raises(HTTPException) as error:
        asyncio.run(server.organism_lab_run_detail("../secret"))

    assert error.value.status_code == 404
