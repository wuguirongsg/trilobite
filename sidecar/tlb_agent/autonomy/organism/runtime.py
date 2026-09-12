"""Process-wide OrganismService singleton and lab run helpers."""

from __future__ import annotations

import threading
from pathlib import Path

from tlb_agent.core.settings import AgentSettings

from .adapters.lab import LabEnvironment, LabExecutor
from .service import OrganismService

_service: OrganismService | None = None
_service_lock = threading.Lock()


def default_organism_dir() -> Path:
    settings = AgentSettings()
    if not settings.tlb_app_data_dir:
        raise RuntimeError("organism persistence requires TLB_APP_DATA_DIR")
    return Path(settings.tlb_app_data_dir) / "trilobite-autonomy" / "organism" / "default"


def build_lab_service(data_dir: Path, *, seed: int = 0) -> OrganismService:
    return OrganismService(
        data_dir,
        executor=LabExecutor(LabEnvironment(seed=seed)),
        enabled=False,
    )


def get_organism_service() -> OrganismService:
    global _service
    if _service is not None:
        return _service
    with _service_lock:
        if _service is None:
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
