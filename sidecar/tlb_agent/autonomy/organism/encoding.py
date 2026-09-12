"""Fixed, versioned feature encoder for the SNN policy.

Layout (section 7.1): 8 slots x 16 dims + 8 global dims = 136. Each slot has
12 normalised motivational stats plus 4 structured adapter perception dims.
All values are clamped to [0, 1]; missing adapter dims are recorded as 0 while
the caller keeps the original availability separately.
"""

from __future__ import annotations

from dataclasses import dataclass, field

ENCODER_VERSION = 1
N_SLOTS = 8
SLOT_DIM = 16
GLOBAL_DIM = 8
FEATURE_DIM = N_SLOTS * SLOT_DIM + GLOBAL_DIM

SLOT_FIELDS = (
    "new_content_ratio",
    "recent_prediction_loss",
    "prediction_uncertainty",
    "positive_learning_progress",
    "negative_learning_progress",
    "time_since_last_visit",
    "unresolved_proposition_ratio",
    "recent_repeat_ratio",
    "recent_tool_failure_rate",
    "attempts_log_scaled",
    "associated_new_event_strength",
    "estimated_action_cost",
)

GLOBAL_FIELDS = (
    "remaining_episode_budget",
    "remaining_token_budget",
    "unserved_frontier_ratio",
    "time_since_active_observation",
    "recent_invalid_action_ratio",
    "execution_busy",
    "user_busy",
    "new_external_event",
)


def _clamp(value: float) -> float:
    return max(0.0, min(1.0, float(value)))


@dataclass
class SlotFeatures:
    """12 motivational stats + up to 4 adapter perception dims."""

    new_content_ratio: float = 0.0
    recent_prediction_loss: float = 0.0
    prediction_uncertainty: float = 0.0
    positive_learning_progress: float = 0.0
    negative_learning_progress: float = 0.0
    time_since_last_visit: float = 0.0
    unresolved_proposition_ratio: float = 0.0
    recent_repeat_ratio: float = 0.0
    recent_tool_failure_rate: float = 0.0
    attempts_log_scaled: float = 0.0
    associated_new_event_strength: float = 0.0
    estimated_action_cost: float = 0.0
    adapter: tuple[float, ...] = (0.0, 0.0, 0.0, 0.0)

    def vector(self) -> list[float]:
        base = [_clamp(getattr(self, name)) for name in SLOT_FIELDS]
        adapter = list(self.adapter[:4])
        while len(adapter) < 4:
            adapter.append(0.0)
        return base + [_clamp(value) for value in adapter]


@dataclass
class GlobalFeatures:
    """8 normalised global state dims; budgets default to 1.0 when disabled."""

    remaining_episode_budget: float = 1.0
    remaining_token_budget: float = 1.0
    unserved_frontier_ratio: float = 0.0
    time_since_active_observation: float = 0.0
    recent_invalid_action_ratio: float = 0.0
    execution_busy: float = 0.0
    user_busy: float = 0.0
    new_external_event: float = 0.0

    def vector(self) -> list[float]:
        return [_clamp(getattr(self, name)) for name in GLOBAL_FIELDS]


@dataclass
class OrganismEncoder:
    version: int = ENCODER_VERSION
    n_slots: int = N_SLOTS

    def encode(
        self,
        slots: list[SlotFeatures] | tuple[SlotFeatures, ...] = (),
        globals_: GlobalFeatures | None = None,
    ) -> list[float]:
        features: list[float] = []
        for index in range(self.n_slots):
            if index < len(slots):
                features.extend(slots[index].vector())
            else:
                features.extend([0.0] * SLOT_DIM)
        features.extend((globals_ or GlobalFeatures()).vector())
        assert len(features) == FEATURE_DIM
        return features


def zero_features() -> list[float]:
    return [0.0] * FEATURE_DIM


__all__ = [
    "ENCODER_VERSION",
    "FEATURE_DIM",
    "GLOBAL_DIM",
    "GLOBAL_FIELDS",
    "N_SLOTS",
    "SLOT_DIM",
    "SLOT_FIELDS",
    "GlobalFeatures",
    "OrganismEncoder",
    "SlotFeatures",
    "zero_features",
]
