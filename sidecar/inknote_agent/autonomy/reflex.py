from __future__ import annotations

import math
import time
from dataclasses import dataclass, field

from .models import Drive, ExplorationCandidate, PerceptEvent


@dataclass(frozen=True)
class ReflexConfig:
    threshold: float = 0.62
    half_life_seconds: float = 3600.0
    cooldown_seconds: float = 900.0
    max_candidates: int = 50
    pressure_weight: float = 0.55
    stimulus_weight: float = 0.70
    cost_weight: float = 0.35
    risk_weight: float = 0.55


@dataclass
class ReflexState:
    drives: dict[Drive, float] = field(
        default_factory=lambda: {drive: 0.0 for drive in Drive}
    )
    seen_counts: dict[str, int] = field(default_factory=dict)
    cooldown_until: dict[str, float] = field(default_factory=dict)
    candidates: list[ExplorationCandidate] = field(default_factory=list)
    last_updated_at: float = field(default_factory=time.time)


_EVENT_DRIVES: dict[str, dict[Drive, float]] = {
    "user_input": {Drive.UNCERTAINTY: 0.18, Drive.OPPORTUNITY: 0.12},
    "user_correction": {Drive.CONTRADICTION: 0.55, Drive.UNCERTAINTY: 0.20},
    "tool_result": {Drive.OPPORTUNITY: 0.22},
    "tool_failure": {Drive.FAILURE: 0.58, Drive.UNCERTAINTY: 0.16},
    "task_completed": {Drive.UNFINISHED: -0.30, Drive.UNCERTAINTY: -0.08},
    "task_blocked": {Drive.UNFINISHED: 0.50, Drive.FAILURE: 0.25},
    "stale_fact": {Drive.STALENESS: 0.60, Drive.UNCERTAINTY: 0.15},
    "new_evidence": {Drive.OPPORTUNITY: 0.38, Drive.UNCERTAINTY: -0.10},
    "contradiction": {Drive.CONTRADICTION: 0.65},
}


class RuleReflexEngine:
    """Explainable temporal gate used before any expensive LLM wake-up."""

    def __init__(
        self,
        config: ReflexConfig | None = None,
        state: ReflexState | None = None,
    ) -> None:
        self.config = config or ReflexConfig()
        self.state = state or ReflexState()

    def decay(self, now: float | None = None) -> None:
        current = float(now or time.time())
        elapsed = max(0.0, current - self.state.last_updated_at)
        if elapsed <= 0:
            return
        factor = math.pow(0.5, elapsed / max(1.0, self.config.half_life_seconds))
        for drive in Drive:
            self.state.drives[drive] *= factor
        self.state.last_updated_at = current

    def ingest(
        self,
        raw_event: PerceptEvent,
        now: float | None = None,
        *,
        form_candidate: bool = True,
    ) -> ExplorationCandidate | None:
        event = raw_event.normalized()
        current = float(now or event.observed_at or time.time())
        self.decay(current)

        key = event.dedupe_key or f"{event.source}:{event.kind}:{event.summary[:120]}"
        seen = self.state.seen_counts.get(key, 0)
        self.state.seen_counts[key] = seen + 1
        habituation = 1.0 / (1.0 + 0.5 * seen)
        stimulus = event.salience * event.novelty * event.confidence * habituation

        weights = _EVENT_DRIVES.get(
            event.kind,
            {Drive.UNCERTAINTY: 0.20},
        )
        for drive, weight in weights.items():
            next_value = self.state.drives[drive] + weight * stimulus
            self.state.drives[drive] = max(0.0, min(1.0, next_value))

        dominant = max(Drive, key=lambda drive: self.state.drives[drive])
        pressure = self.state.drives[dominant]
        activation = (
            self.config.stimulus_weight * stimulus
            + self.config.pressure_weight * pressure
            - self.config.cost_weight * event.cost
            - self.config.risk_weight * event.risk
        )
        activation = max(0.0, min(1.0, activation))

        if not form_candidate:
            return None
        if activation < self.config.threshold:
            return None
        if self.state.cooldown_until.get(key, 0.0) > current:
            return None

        candidate = ExplorationCandidate(
            event_id=event.id,
            drive=dominant,
            title=self._title(event, dominant),
            reason=(
                f"{event.kind} raised {dominant.value}; "
                f"activation={activation:.3f}, habituation={habituation:.3f}"
            ),
            observation_intent=self._intent(event, dominant),
            activation=activation,
            expected_information_gain=max(
                0.0,
                min(1.0, event.novelty * event.confidence),
            ),
            dedupe_key=key,
            created_at=current,
        )
        self.state.candidates.insert(0, candidate)
        del self.state.candidates[self.config.max_candidates :]
        self.state.cooldown_until[key] = current + self.config.cooldown_seconds
        return candidate

    @staticmethod
    def _title(event: PerceptEvent, drive: Drive) -> str:
        summary = event.summary.strip().replace("\n", " ")
        if len(summary) > 80:
            summary = summary[:77] + "..."
        return summary or f"Investigate {drive.value}"

    @staticmethod
    def _intent(event: PerceptEvent, drive: Drive) -> str:
        if drive is Drive.FAILURE:
            return "Inspect the failure trace, isolate the smallest cause, and test one repair."
        if drive is Drive.CONTRADICTION:
            return "Retrieve the conflicting evidence and determine which claim needs revision."
        if drive is Drive.STALENESS:
            return "Check the cheapest authoritative source for a material update."
        if drive is Drive.UNFINISHED:
            return "Identify the next executable step or the external condition still missing."
        if drive is Drive.OPPORTUNITY:
            return "Validate whether this signal can advance an active long-term goal."
        return "Acquire the minimum additional evidence needed to reduce uncertainty."
