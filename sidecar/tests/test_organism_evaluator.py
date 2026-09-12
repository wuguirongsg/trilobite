from __future__ import annotations

from tlb_agent.autonomy.organism.evaluator import (
    LLM_SOURCE,
    EvidenceRecord,
    FrontierEvaluator,
    MeasurementEngine,
    calculate_reward,
)
from tlb_agent.autonomy.organism.models import MeasurementAvailability
from tlb_agent.autonomy.organism.predictor import (
    BetaBernoulliPredictor,
    RecursiveLeastSquares,
)


def _linear_records(count: int, version: str = "v1") -> list[EvidenceRecord]:
    records = []
    for index in range(count):
        x = index / max(1, count - 1)
        records.append(
            EvidenceRecord(
                frontier_id="f1",
                content_version=version,
                key=f"s{index}",
                features=(x, 1.0),
                target=2.0 * x + 1.0,
            )
        )
    return records


def test_rls_learns_linear_relation() -> None:
    predictor = RecursiveLeastSquares(2)
    for index in range(20):
        x = index / 19
        predictor.update((x, 1.0), 2.0 * x + 1.0)

    assert abs(predictor.predict((0.5, 1.0)) - 2.0) < 0.05


def test_beta_bernoulli_tracks_frequency() -> None:
    predictor = BetaBernoulliPredictor()
    for _ in range(9):
        predictor.update((), 1.0)
    predictor.update((), 0.0)

    assert abs(predictor.predict() - 10.0 / 12.0) < 1e-6
    assert predictor.loss((), 0.0) > predictor.loss((), 1.0)


def test_measurement_insufficient_below_min_samples() -> None:
    evaluator = FrontierEvaluator(n_features=2)
    for record in _linear_records(7):
        evaluator.observe(record)

    measurement = evaluator.measure(episode_id="e1", records=_linear_records(7))

    assert measurement.availability is MeasurementAvailability.INSUFFICIENT_DATA
    assert measurement.lp == 0.0


def test_learning_progress_positive_on_real_improvement() -> None:
    evaluator = FrontierEvaluator(n_features=2)
    records = _linear_records(8)
    for record in records:
        evaluator.observe(record)

    lp, availability = evaluator.compute_lp()

    assert availability is MeasurementAvailability.OK
    assert lp > 0.0


def test_reward_does_not_reward_high_error() -> None:
    good = calculate_reward(lp=1.0, v=0.0, n=0.0)
    bad = calculate_reward(lp=-1.0, v=0.0, n=0.0)

    assert good > bad
    assert good <= 1.0 and bad >= -1.0


def test_llm_claims_do_not_score() -> None:
    engine = MeasurementEngine(kind="continuous", n_features=2)
    engine.observe(
        EvidenceRecord(
            frontier_id="f1",
            content_version="v1",
            key="claim",
            source=LLM_SOURCE,
            verified=False,
            question_id="q1",
        )
    )
    claim = EvidenceRecord(
        frontier_id="f1",
        content_version="v1",
        key="claim",
        source=LLM_SOURCE,
        verified=False,
        question_id="q1",
    )

    measurement = engine.measure(episode_id="e1", frontier_id="f1", records=[claim])

    assert measurement.availability is MeasurementAvailability.INSUFFICIENT_DATA
    assert measurement.v == 0.0
    assert measurement.lp == 0.0


def test_unverified_or_refuted_proposition_does_not_score() -> None:
    evaluator = FrontierEvaluator(n_features=2)
    record = EvidenceRecord(
        frontier_id="f1",
        content_version="v1",
        key="s0",
        source="fact",
        verified=False,
        question_id="q1",
        evidence_hash="h1",
    )

    measurement = evaluator.measure(episode_id="e1", records=[record])

    assert measurement.v == 0.0


def test_verified_proposition_scores_once() -> None:
    evaluator = FrontierEvaluator(n_features=2)
    record = EvidenceRecord(
        frontier_id="f1",
        content_version="v1",
        key="s0",
        source="fact",
        verified=True,
        question_id="q1",
        evidence_hash="h1",
    )

    first = evaluator.measure(episode_id="e1", records=[record])
    second = evaluator.measure(episode_id="e2", records=[record])

    assert first.v == 1.0
    assert second.v == 0.0


def test_duplicate_evidence_is_penalised() -> None:
    evaluator = FrontierEvaluator(n_features=2)
    record = EvidenceRecord(
        frontier_id="f1",
        content_version="v1",
        key="s0",
        source="fact",
        verified=True,
        question_id="q1",
        evidence_hash="h1",
    )

    measurement = evaluator.measure(episode_id="e1", records=[record, record])

    assert measurement.d == 1.0


def test_cost_is_zero_when_budget_disabled() -> None:
    engine = MeasurementEngine(n_features=2)
    records = _linear_records(8)
    for record in records:
        engine.observe(record)

    measurement = engine.measure(
        episode_id="e1", frontier_id="f1", records=records
    )

    assert measurement.c == 0.0
    assert -1.0 <= measurement.reward <= 1.0


def test_new_content_version_resets_comparison_base() -> None:
    evaluator = FrontierEvaluator(n_features=2)
    for record in _linear_records(8, "v1"):
        evaluator.observe(record)
    assert evaluator.version == "v1"

    for record in _linear_records(8, "v2"):
        evaluator.observe(record)

    assert evaluator.version == "v2"
    assert len(evaluator.samples) == 8
