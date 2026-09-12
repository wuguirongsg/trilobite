"""Reward measurement: LP/V/N/D with independent validation.

The predictor is updated only on training samples; learning progress compares
its loss on a fixed, hash-chosen validation set before and after that update.
Measurement is separate from the fact observation and from any LLM claim: an
unverified LLM claim can never contribute LP or V. Budget cost C is reserved
and stays 0 while MVP enforcement is off.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .models import Measurement, MeasurementAvailability
from .predictor import BetaBernoulliPredictor, RecursiveLeastSquares, stable_key

MIN_SAMPLES = 8
MIN_VALIDATION = 4
LP_SCALE = 0.25
FACT_SOURCE = "fact"
LLM_SOURCE = "llm_claim"


@dataclass(frozen=True)
class RewardWeights:
    lp: float = 0.6
    v: float = 0.2
    n: float = 0.1
    c: float = 0.1
    d: float = 0.2


@dataclass(frozen=True)
class EvidenceRecord:
    frontier_id: str
    content_version: str
    key: str
    features: tuple[float, ...] = ()
    target: float = 0.0
    source: str = FACT_SOURCE
    verified: bool = False
    question_id: str = ""
    evidence_hash: str = ""
    observed_at: float = 0.0


def calculate_reward(
    *,
    lp: float,
    v: float,
    n: float,
    c: float = 0.0,
    d: float = 0.0,
    weights: RewardWeights | None = None,
) -> float:
    w = weights or RewardWeights()
    value = w.lp * lp + w.v * v + w.n * n - w.c * c - w.d * d
    return max(-1.0, min(1.0, value))


class FrontierEvaluator:
    """Per-frontier, per-content-version learning measurement."""

    def __init__(
        self,
        *,
        kind: str = "continuous",
        n_features: int = 3,
        weights: RewardWeights | None = None,
        scale: float = LP_SCALE,
    ) -> None:
        self.kind = kind
        self.n_features = max(1, int(n_features))
        self.weights = weights or RewardWeights()
        self.scale = float(scale)
        self.predictor = self._build_predictor()
        self._reset_version()

    def _build_predictor(self):
        if self.kind == "binary":
            return BetaBernoulliPredictor()
        return RecursiveLeastSquares(self.n_features)

    def _reset_version(self) -> None:
        self.version: str | None = None
        self.samples: list[EvidenceRecord] = []
        self.validation_keys: set[str] = set()
        self.settled_propositions: set[tuple[str, str]] = set()
        self.seen_evidence: set[tuple[str, str, str]] = set()
        self.visits: dict[str, int] = {}
        self.predictor.reset()

    def observe(self, record: EvidenceRecord) -> None:
        if record.source == LLM_SOURCE and not record.verified:
            # LLM self-claims never score; they are kept for the discovery card.
            return
        if self.version != record.content_version:
            self._reset_version()
            self.version = record.content_version
        self.samples.append(record)
        self.visits[record.content_version] = self.visits.get(record.content_version, 0) + 1
        if (
            len(self.validation_keys) < MIN_VALIDATION
            and len(self.samples) >= MIN_SAMPLES
        ):
            self._freeze_validation()

    def _freeze_validation(self) -> None:
        ordered = sorted(self.samples, key=lambda item: stable_key(item.key))
        count = max(MIN_VALIDATION, len(ordered) // 4)
        count = min(count, max(MIN_VALIDATION, len(ordered)))
        self.validation_keys = {item.key for item in ordered[:count]}

    def compute_lp(self) -> tuple[float, MeasurementAvailability]:
        validation = [item for item in self.samples if item.key in self.validation_keys]
        if len(self.samples) < MIN_SAMPLES or len(validation) < MIN_VALIDATION:
            return 0.0, MeasurementAvailability.INSUFFICIENT_DATA
        training = [item for item in self.samples if item.key not in self.validation_keys]
        before = self._validation_loss(validation)
        for item in training:
            self.predictor.update(item.features, item.target)
        after = self._validation_loss(validation)
        lp = max(-1.0, min(1.0, (before - after) / max(self.scale, 1e-6)))
        return lp, MeasurementAvailability.OK

    def _validation_loss(self, validation: list[EvidenceRecord]) -> float:
        if not validation:
            return 0.0
        return sum(
            self.predictor.loss(item.features, item.target) for item in validation
        ) / len(validation)

    def current_loss(self) -> float:
        validation = [item for item in self.samples if item.key in self.validation_keys]
        return self._validation_loss(validation)

    def measure(
        self,
        *,
        episode_id: str,
        records: list[EvidenceRecord],
        cost: float = 0.0,
    ) -> Measurement:
        lp, availability = self.compute_lp()
        v = self._proposition_score(records)
        n = self._coverage_score(records)
        d = self._duplicate_score(records)
        reward = calculate_reward(
            lp=lp, v=v, n=n, c=cost, d=d, weights=self.weights
        )
        return Measurement(
            episode_id=episode_id,
            lp=round(lp, 6),
            v=round(v, 6),
            n=round(n, 6),
            c=round(cost, 6),
            d=round(d, 6),
            validation_set_id=self.version or "",
            reward=round(reward, 6),
            prediction_loss=round(self.current_loss(), 6),
            availability=availability,
            confidence=round(min(1.0, len(self.samples) / (MIN_SAMPLES * 2)), 6),
        )

    def _proposition_score(self, records: list[EvidenceRecord]) -> float:
        new = 0
        for record in records:
            if record.source != FACT_SOURCE or not record.verified or not record.question_id:
                continue
            key = (record.question_id, record.content_version)
            if key in self.settled_propositions:
                continue
            self.settled_propositions.add(key)
            new += 1
        return min(1.0, float(new))

    def _coverage_score(self, records: list[EvidenceRecord]) -> float:
        version = self.version
        if version is None or not records:
            return 0.0
        visits_prior = self.visits.get(version, 0) - len(records)
        if visits_prior <= 0:
            return 1.0
        return 1.0 / (1.0 + visits_prior)

    def _duplicate_score(self, records: list[EvidenceRecord]) -> float:
        duplicate = 0.0
        for record in records:
            if not record.evidence_hash:
                continue
            key = (record.question_id, record.content_version, record.evidence_hash)
            if key in self.seen_evidence:
                duplicate = 1.0
            self.seen_evidence.add(key)
        return duplicate


class MeasurementEngine:
    """Routes evidence to per-frontier evaluators and produces measurements."""

    def __init__(
        self,
        *,
        kind: str = "continuous",
        n_features: int = 3,
        weights: RewardWeights | None = None,
        scale: float = LP_SCALE,
    ) -> None:
        self.default_kind = kind
        self.n_features = max(1, int(n_features))
        self.weights = weights or RewardWeights()
        self.scale = float(scale)
        self._evaluators: dict[str, FrontierEvaluator] = {}
        self._kinds: dict[str, str] = {}

    def register(self, frontier_id: str, *, kind: str) -> None:
        self._kinds[str(frontier_id)] = kind

    def observe(self, record: EvidenceRecord) -> None:
        self._evaluator(record.frontier_id).observe(record)

    def measure(
        self,
        *,
        episode_id: str,
        frontier_id: str,
        records: list[EvidenceRecord],
        cost: float = 0.0,
    ) -> Measurement:
        return self._evaluator(frontier_id).measure(
            episode_id=episode_id, records=records, cost=cost
        )

    def _evaluator(self, frontier_id: str) -> FrontierEvaluator:
        if frontier_id not in self._evaluators:
            self._evaluators[frontier_id] = FrontierEvaluator(
                kind=self._kinds.get(frontier_id, self.default_kind),
                n_features=self.n_features,
                weights=self.weights,
                scale=self.scale,
            )
        return self._evaluators[frontier_id]


__all__ = [
    "FACT_SOURCE",
    "LLM_SOURCE",
    "LP_SCALE",
    "MIN_SAMPLES",
    "MIN_VALIDATION",
    "EvidenceRecord",
    "FrontierEvaluator",
    "MeasurementEngine",
    "RewardWeights",
    "calculate_reward",
]
