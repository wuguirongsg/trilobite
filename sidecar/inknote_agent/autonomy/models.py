from __future__ import annotations

import time
import uuid
from dataclasses import asdict, dataclass, field
from enum import StrEnum
from typing import Any


class Drive(StrEnum):
    UNCERTAINTY = "uncertainty"
    CONTRADICTION = "contradiction"
    STALENESS = "staleness"
    UNFINISHED = "unfinished"
    FAILURE = "failure"
    OPPORTUNITY = "opportunity"


class GoalStatus(StrEnum):
    PROPOSED = "proposed"
    QUEUED = "queued"
    ACTIVE = "active"
    WAITING = "waiting"
    PAUSED = "paused"
    COMPLETED = "completed"
    DISMISSED = "dismissed"


@dataclass(frozen=True)
class PerceptEvent:
    source: str
    kind: str
    summary: str
    salience: float = 0.5
    novelty: float = 0.5
    confidence: float = 0.8
    cost: float = 0.0
    risk: float = 0.0
    dedupe_key: str = ""
    payload_ref: str = ""
    related_goal_ids: tuple[str, ...] = ()
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    observed_at: float = field(default_factory=time.time)

    def normalized(self) -> "PerceptEvent":
        clamp = lambda value: max(0.0, min(1.0, float(value)))
        return PerceptEvent(
            id=self.id,
            source=(self.source or "unknown").strip(),
            kind=(self.kind or "unknown").strip(),
            summary=(self.summary or "").strip()[:1000],
            salience=clamp(self.salience),
            novelty=clamp(self.novelty),
            confidence=clamp(self.confidence),
            cost=clamp(self.cost),
            risk=clamp(self.risk),
            dedupe_key=(self.dedupe_key or "").strip()[:300],
            payload_ref=(self.payload_ref or "").strip()[:1000],
            related_goal_ids=tuple(self.related_goal_ids),
            observed_at=float(self.observed_at),
        )

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class ExplorationCandidate:
    event_id: str
    drive: Drive
    title: str
    reason: str
    observation_intent: str
    activation: float
    expected_information_gain: float
    dedupe_key: str = ""
    created_at: float = field(default_factory=time.time)
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    status: str = "proposed"

    def as_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["drive"] = self.drive.value
        return data


@dataclass(frozen=True)
class GoalBudget:
    max_wall_seconds: int = 300
    max_tokens: int = 4000
    max_tool_calls: int = 5
    max_network_requests: int = 0

    def as_dict(self) -> dict[str, int]:
        return asdict(self)


@dataclass(frozen=True)
class GoalSeed:
    dedupe_key: str
    drive: Drive
    title: str
    reason: str
    observation_intent: str
    evidence_refs: tuple[str, ...]
    expected_value: float
    urgency: float
    estimated_cost: float
    budget: GoalBudget
    stop_conditions: tuple[str, ...]
    candidate_ids: tuple[str, ...]
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    next_check_at: float | None = None
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    status: GoalStatus = GoalStatus.PROPOSED

    def as_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["drive"] = self.drive.value
        data["status"] = self.status.value
        data["evidence_refs"] = list(self.evidence_refs)
        data["stop_conditions"] = list(self.stop_conditions)
        data["candidate_ids"] = list(self.candidate_ids)
        return data
