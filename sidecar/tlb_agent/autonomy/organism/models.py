"""Versioned data models for the OrganismCore exploration loop.

All types here are shared between the control thread, the persistence store,
the API layer and the UI. Values that describe the *schema* are versioned so a
checkpoint written by an older build can be recognised instead of silently
misread.
"""

from __future__ import annotations

import base64
import time
import uuid
from dataclasses import asdict, dataclass, field
from enum import StrEnum
from typing import Any

ORGANISM_SCHEMA_VERSION = 3
ENCODER_VERSION = 1
REWARD_VERSION = 1
POLICY_VERSION = "v1"


class OrganismLifecycle(StrEnum):
    DISABLED = "disabled"
    STARTING = "starting"
    OBSERVING = "observing"
    DECIDING = "deciding"
    PROBING = "probing"
    EVALUATING = "evaluating"
    LEARNING = "learning"
    PAUSED = "paused"
    BUDGET_WAIT = "budget_wait"
    UNAVAILABLE = "unavailable"
    FAULTED = "faulted"


class ActionKind(StrEnum):
    SAMPLE = "sample"
    COMPARE = "compare"
    INVESTIGATE = "investigate"
    REVISIT = "revisit"
    WAIT = "wait"


class FrontierStatus(StrEnum):
    ACTIVE = "active"
    DORMANT = "dormant"
    RETIRED = "retired"


class EpisodeStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    TIMEOUT = "timeout"
    CANCELLED = "cancelled"
    FAILED = "failed"
    INTERRUPTED = "interrupted"


class TriggerOrigin(StrEnum):
    SNN = "snn"
    USER = "user"
    RULE = "rule"


class DiscoveryStatus(StrEnum):
    PENDING = "pending"
    VERIFIED = "verified"
    REFUTED = "refuted"


class MeasurementAvailability(StrEnum):
    OK = "ok"
    INSUFFICIENT_DATA = "insufficient_data"
    UNAVAILABLE = "unavailable"


@dataclass(frozen=True)
class BudgetPolicy:
    """Budget interface reserved for later iterations.

    MVP runs with ``enforced=False``: no reservation, no gating, no
    ``budget_ledger`` writes and reward cost ``C = 0``. The fields exist so a
    later iteration can switch enforcement on without a schema change.
    """

    enforced: bool = False
    max_wall_seconds: int | None = None
    max_tool_calls: int | None = None
    max_llm_calls: int | None = None
    max_tokens: int | None = None
    min_episode_interval_seconds: float | None = None
    hourly_max_episodes: int | None = None
    hourly_max_tokens: int | None = None
    daily_max_episodes: int | None = None
    daily_max_tokens: int | None = None

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def _to_jsonable(value: Any) -> Any:
    if isinstance(value, StrEnum):
        return value.value
    if isinstance(value, bytes):
        return base64.b64encode(value).decode("ascii")
    if isinstance(value, dict):
        return {str(key): _to_jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_to_jsonable(item) for item in value]
    return value


class _Serializable:
    def as_dict(self) -> dict[str, Any]:
        return {
            key: _to_jsonable(value)
            for key, value in asdict(self).items()  # type: ignore[call-overload]
        }


@dataclass(frozen=True)
class Frontier(_Serializable):
    source_ref: str = ""
    content_version: str = ""
    slot_epoch: int = 0
    status: FrontierStatus = FrontierStatus.ACTIVE
    stats: dict[str, Any] = field(default_factory=dict)
    prediction_task: dict[str, Any] = field(default_factory=dict)
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    id: str = field(default_factory=lambda: str(uuid.uuid4()))


@dataclass(frozen=True)
class Episode(_Serializable):
    frontier_id: str
    action: ActionKind
    trigger_origin: TriggerOrigin = TriggerOrigin.SNN
    decision_seq: int = 0
    policy_version: str = POLICY_VERSION
    status: EpisodeStatus = EpisodeStatus.PENDING
    budget_reserved: dict[str, Any] = field(default_factory=dict)
    started_at: float | None = None
    finished_at: float | None = None
    created_at: float = field(default_factory=time.time)
    id: str = field(default_factory=lambda: str(uuid.uuid4()))


@dataclass(frozen=True)
class Decision(_Serializable):
    seq: int
    input_snapshot: bytes = b""
    neural_state_ref: str = ""
    readout_r: bytes = b""
    slot_mapping: dict[str, Any] = field(default_factory=dict)
    mask: tuple[bool, ...] = ()
    probabilities: tuple[float, ...] = ()
    sampled_action: int = -1
    rng_state: str = ""
    eligibility: bytes = b""
    baseline: float = 0.0
    policy_version: str = POLICY_VERSION
    created_at: float = field(default_factory=time.time)
    id: str = field(default_factory=lambda: str(uuid.uuid4()))


@dataclass(frozen=True)
class Probe(_Serializable):
    episode_id: str
    step: int
    prediction_before: str = ""
    observation_after: str = ""
    evidence_hash: str = ""
    tool_receipt: dict[str, Any] = field(default_factory=dict)
    created_at: float = field(default_factory=time.time)
    id: str = field(default_factory=lambda: str(uuid.uuid4()))


@dataclass(frozen=True)
class Measurement(_Serializable):
    episode_id: str
    schema_version: int = REWARD_VERSION
    lp: float = 0.0
    v: float = 0.0
    n: float = 0.0
    c: float = 0.0
    d: float = 0.0
    validation_set_id: str = ""
    reward: float = 0.0
    prediction_loss: float = 0.0
    availability: MeasurementAvailability = MeasurementAvailability.INSUFFICIENT_DATA
    confidence: float = 0.0
    created_at: float = field(default_factory=time.time)
    id: str = field(default_factory=lambda: str(uuid.uuid4()))


@dataclass(frozen=True)
class ReadoutUpdate(_Serializable):
    episode_id: str
    before_version: str = ""
    after_version: str = ""
    delta_norm: float = 0.0
    counterfactual_probs: tuple[float, ...] = ()
    checkpoint_ref: str = ""
    created_at: float = field(default_factory=time.time)
    id: str = field(default_factory=lambda: str(uuid.uuid4()))


@dataclass(frozen=True)
class Discovery(_Serializable):
    question: str
    status: DiscoveryStatus = DiscoveryStatus.PENDING
    evidence_refs: tuple[str, ...] = ()
    counterevidence_refs: tuple[str, ...] = ()
    theme: str = ""
    supersedes: str | None = None
    created_at: float = field(default_factory=time.time)
    id: str = field(default_factory=lambda: str(uuid.uuid4()))


@dataclass(frozen=True)
class ExplorationImpulse(_Serializable):
    episode_id: str
    frontier_id: str
    slot_epoch: int
    action_kind: ActionKind
    trigger_origin: TriggerOrigin = TriggerOrigin.SNN
    policy_version: str = POLICY_VERSION
    decision_seq: int = 0
    evidence_refs: tuple[str, ...] = ()
    budget: BudgetPolicy = field(default_factory=BudgetPolicy)
    created_at: float = field(default_factory=time.time)
    id: str = field(default_factory=lambda: str(uuid.uuid4()))


__all__ = [
    "ORGANISM_SCHEMA_VERSION",
    "ENCODER_VERSION",
    "REWARD_VERSION",
    "POLICY_VERSION",
    "ActionKind",
    "BudgetPolicy",
    "Decision",
    "Discovery",
    "DiscoveryStatus",
    "Episode",
    "EpisodeStatus",
    "ExplorationImpulse",
    "Frontier",
    "FrontierStatus",
    "Measurement",
    "MeasurementAvailability",
    "OrganismLifecycle",
    "Probe",
    "ReadoutUpdate",
    "TriggerOrigin",
]
