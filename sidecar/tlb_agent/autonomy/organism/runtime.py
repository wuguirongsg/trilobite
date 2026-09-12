"""Process-wide OrganismService singleton and lab run helpers."""

from __future__ import annotations

import threading
from pathlib import Path

from tlb_agent.core.settings import AgentSettings

from .adapters.lab import LabEnvironment, LabExecutor
from .policy import dependencies_available
from .service import OrganismService
from .snn_policy import SnnDecisionPolicy

_service: OrganismService | None = None
_service_lock = threading.Lock()


def _organism_root() -> Path:
    settings = AgentSettings()
    if not settings.tlb_app_data_dir:
        raise RuntimeError("organism persistence requires TLB_APP_DATA_DIR")
    return Path(settings.tlb_app_data_dir) / "trilobite-autonomy" / "organism"


def default_organism_dir() -> Path:
    return _organism_root() / "default"


def build_lab_service(data_dir: Path, *, seed: int = 0) -> OrganismService:
    executor = LabExecutor(LabEnvironment(seed=seed))
    if not dependencies_available():
        # Missing SNN dependencies means unavailable, never a rule-based fake.
        return OrganismService(data_dir, executor=None, enabled=False)
    return OrganismService(
        data_dir,
        executor=executor,
        policy=SnnDecisionPolicy(seed=seed),
        enabled=False,
    )


def build_workspace_service(
    data_dir: Path,
    workspace_root: Path,
    *,
    seed: int = 0,
    planner=None,
    scope: tuple[str, ...] = (),
    event_source=None,
) -> OrganismService:
    from .adapters.workspace import WorkspaceExecutor
    from .explorer import LlmInvestigationPlanner

    if not dependencies_available():
        return OrganismService(data_dir, executor=None, enabled=False)
    executor = WorkspaceExecutor(
        Path(workspace_root),
        planner=planner or LlmInvestigationPlanner(),
        scope=scope,
        event_source=event_source,
    )
    return OrganismService(
        data_dir,
        executor=executor,
        policy=SnnDecisionPolicy(seed=seed),
        enabled=False,
    )


def _world_event_source():
    """Expose recent world observations as explorable frontiers."""

    def load() -> list[dict]:
        from tlb_agent.autonomy.runtime import get_autonomy_runtime

        items = get_autonomy_runtime().event_store.recent(limit=100)
        return [
            item
            for item in items
            if not str(item.get("dedupe_key") or "").startswith("test-run:")
            and (
                str(item.get("source") or "") == "web"
                or str(item.get("payload_ref") or "").startswith("http")
            )
        ]

    return load


def _workspace_root() -> Path | None:
    configured = AgentSettings().tlb_vault_path
    if not configured:
        return None
    root = Path(configured)
    return root if root.is_dir() else None


def get_organism_service() -> OrganismService:
    global _service
    if _service is not None:
        return _service
    with _service_lock:
        if _service is None:
            workspace_root = _workspace_root()
            if workspace_root is not None:
                _service = build_workspace_service(
                    _organism_root() / "workspace",
                    workspace_root,
                    event_source=_world_event_source(),
                )
            else:
                _service = build_lab_service(default_organism_dir())
    return _service


def reset_organism_service() -> None:
    """Testing hook: drop the cached singleton."""
    global _service
    with _service_lock:
        if _service is not None:
            _service.close()
        _service = None


__all__ = [
    "build_lab_service",
    "default_organism_dir",
    "get_organism_service",
    "reset_organism_service",
]
