"""Deterministic exploration lab adapter.

Four anonymous objects with hidden relations: an easy stable one, a relation
that needs short-term context, a pure-noise object and one that drifts midway.
Object ids, hidden parameters and the drift point are randomised from a seed.

Design constraints (section 10):
- Exogenous randomness is derived from ``(object_id, probe_index)`` so a
  different action sequence never perturbs the global random stream.
- Labels and true functions never appear in the observation schema; only the
  evaluation harness may read :meth:`LabEnvironment.ground_truth`.
- Drift changes the hidden relation only and surfaces as an ordinary
  prediction error, never as a "this object changed" event.
"""

from __future__ import annotations

import hashlib
import json
import random
import uuid
from dataclasses import dataclass, field
from typing import Any

from ..models import Decision, ExplorationImpulse, Frontier
from ..service import ProbeOutcome

OBJECT_KINDS = ("stable", "multi_step", "noise", "drift")


@dataclass(frozen=True)
class LabObservation:
    object_id: str
    probe_index: int
    value: float
    availability: str = "ok"

    def as_dict(self) -> dict[str, Any]:
        return {
            "object_id": self.object_id,
            "probe_index": self.probe_index,
            "value": self.value,
            "availability": self.availability,
        }


@dataclass
class _HiddenObject:
    object_id: str
    kind: str
    params: dict[str, float] = field(default_factory=dict)
    drift_index: int = 0
    probe_count: int = 0
    last_value: float = 0.0


def _clamp(value: float) -> float:
    return max(0.0, min(1.0, float(value)))


class LabEnvironment:
    """A small, reproducible world of anonymous probeable objects."""

    def __init__(
        self,
        *,
        seed: int,
        object_count: int = 4,
        drift_after: int = 12,
    ) -> None:
        self.seed = int(seed)
        self.object_count = max(1, int(object_count))
        self.drift_after = max(1, int(drift_after))
        self._rng = random.Random(self.seed)
        self._objects: dict[str, _HiddenObject] = {}
        self._build(self._rng)

    def _build(self, rng: random.Random) -> None:
        kinds = list(OBJECT_KINDS)
        while len(kinds) < self.object_count:
            kinds.append(OBJECT_KINDS[len(kinds) % len(OBJECT_KINDS)])
        rng.shuffle(kinds)
        for kind in kinds[: self.object_count]:
            object_id = f"obj-{uuid.UUID(int=rng.getrandbits(128)).hex[:10]}"
            params = {
                "slope": round(rng.uniform(0.4, 0.9), 4),
                "offset": round(rng.uniform(0.05, 0.2), 4),
                "slope_b": round(rng.uniform(0.4, 0.9), 4),
                "offset_b": round(rng.uniform(0.05, 0.2), 4),
                "gain": round(rng.uniform(0.2, 0.6), 4),
            }
            drift_index = self.drift_after + rng.randint(0, 5)
            self._objects[object_id] = _HiddenObject(
                object_id=object_id,
                kind=kind,
                params=params,
                drift_index=drift_index,
            )

    # --- public surface --------------------------------------------------

    def objects(self) -> list[dict[str, Any]]:
        """Public object descriptors; contains no labels or hidden params."""
        return [
            {"id": hidden.object_id, "availability": "ok"}
            for hidden in self._objects.values()
        ]

    def schema(self) -> dict[str, Any]:
        """Fixed, versioned observation schema for the encoder adapter."""
        return {
            "adapter": "organism-lab",
            "version": 1,
            "observation": ["object_id", "probe_index", "value", "availability"],
            "value_range": [0.0, 1.0],
            "episode_cost": 0.0,
            "network": False,
        }

    def probe(self, object_id: str, value: float) -> LabObservation:
        hidden = self._require(object_id)
        input_value = _clamp(value)
        probe_index = hidden.probe_count
        hidden.probe_count += 1
        observed = self._compute(hidden, input_value, probe_index)
        hidden.last_value = observed
        return LabObservation(
            object_id=hidden.object_id,
            probe_index=probe_index,
            value=round(observed, 6),
        )

    def sample(self, object_id: str) -> LabObservation:
        """A passive low-frequency observation that still advances the clock."""
        hidden = self._require(object_id)
        return self.probe(object_id, hidden.last_value)

    def ground_truth(self) -> dict[str, Any]:
        """Evaluation-only labels; never exposed to the encoder or planner."""
        return {
            hidden.object_id: {
                "kind": hidden.kind,
                "drift_index": hidden.drift_index,
            }
            for hidden in self._objects.values()
        }

    # --- internals -------------------------------------------------------

    def _require(self, object_id: str) -> _HiddenObject:
        hidden = self._objects.get(str(object_id))
        if hidden is None:
            raise KeyError(f"unknown lab object: {object_id}")
        return hidden

    def _exogenous(self, object_id: str, probe_index: int) -> random.Random:
        return random.Random(f"{self.seed}:{object_id}:{probe_index}")

    def _compute(self, hidden: _HiddenObject, value: float, probe_index: int) -> float:
        params = hidden.params
        if hidden.kind == "stable":
            return _clamp(params["slope"] * value + params["offset"])
        if hidden.kind == "multi_step":
            return _clamp(
                params["slope"] * value + params["gain"] * hidden.last_value
            )
        if hidden.kind == "noise":
            return round(self._exogenous(hidden.object_id, probe_index).random(), 6)
        if hidden.kind == "drift":
            if probe_index < hidden.drift_index:
                return _clamp(params["slope"] * value + params["offset"])
            return _clamp(params["slope_b"] * value + params["offset_b"])
        return _clamp(value)


class LabExecutor:
    """ProbeExecutor backed by a :class:`LabEnvironment`."""

    INPUT_CYCLE = (0.0, 0.25, 0.5, 0.75, 1.0)

    def __init__(self, environment: LabEnvironment) -> None:
        self.environment = environment

    def initial_frontiers(self) -> list[Frontier]:
        frontiers = []
        for index, descriptor in enumerate(self.environment.objects()):
            frontiers.append(
                Frontier(
                    id=descriptor["id"],
                    source_ref=f"lab:{descriptor['id']}",
                    content_version="v1",
                    slot_epoch=index,
                )
            )
        return frontiers

    def schema(self) -> dict[str, Any]:
        return self.environment.schema()

    def execute(
        self, impulse: ExplorationImpulse, decision: Decision
    ) -> ProbeOutcome:
        del decision  # lab value selection is deterministic per decision_seq
        value = self.INPUT_CYCLE[impulse.decision_seq % len(self.INPUT_CYCLE)]
        observation = self.environment.probe(impulse.frontier_id, value)
        payload = json.dumps(observation.as_dict(), sort_keys=True)
        return ProbeOutcome(
            episode_id=impulse.episode_id,
            step=0,
            observation_after=payload,
            evidence_hash=hashlib.sha256(payload.encode("utf-8")).hexdigest(),
            tool_receipt={
                "adapter": "organism-lab",
                "object_id": observation.object_id,
                "probe_index": observation.probe_index,
                "input": value,
                "value": observation.value,
            },
        )


__all__ = ["LabEnvironment", "LabExecutor", "LabObservation", "OBJECT_KINDS"]
