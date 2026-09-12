"""Deterministic, workspace-free lab runs.

A lab run probes the anonymous :class:`LabEnvironment` objects and persists the
raw observations under ``<organism_dir>/lab-runs/<run_id>.json``. It never
touches the real workspace and never exposes hidden labels.
"""

from __future__ import annotations

import json
import re
import time
import uuid
from pathlib import Path
from typing import Any

from .adapters.lab import LabEnvironment, LabExecutor

LAB_RUN_DIR_NAME = "lab-runs"
_SAFE_RUN_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def _run_dir(base_dir: Path) -> Path:
    target = Path(base_dir) / LAB_RUN_DIR_NAME
    target.mkdir(parents=True, exist_ok=True)
    return target


def create_lab_run(
    base_dir: Path,
    *,
    seed: int,
    scenario: str = "default",
    steps: int = 20,
) -> dict[str, Any]:
    bounded_steps = max(1, min(2000, int(steps)))
    environment = LabEnvironment(seed=int(seed))
    executor = LabExecutor(environment)
    objects = environment.objects()

    probes: list[dict[str, Any]] = []
    for step in range(bounded_steps):
        descriptor = objects[step % len(objects)]
        value = executor.INPUT_CYCLE[step % len(executor.INPUT_CYCLE)]
        probes.append(environment.probe(descriptor["id"], value).as_dict())

    run = {
        "id": str(uuid.uuid4()),
        "seed": int(seed),
        "scenario": str(scenario)[:120],
        "steps": bounded_steps,
        "object_count": len(objects),
        "created_at": time.time(),
        "probes": probes,
    }
    (_run_dir(base_dir) / f"{run['id']}.json").write_text(
        json.dumps(run, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
    return run


def get_lab_run(base_dir: Path, run_id: str) -> dict[str, Any] | None:
    if not _SAFE_RUN_ID.match(str(run_id)):
        return None
    path = Path(base_dir) / LAB_RUN_DIR_NAME / f"{run_id}.json"
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


__all__ = ["LAB_RUN_DIR_NAME", "create_lab_run", "get_lab_run"]
