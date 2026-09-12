"""Small online predictors used by the learning-progress measurement.

Two families are enough for V1: recursive least squares for continuous lab
outcomes and Beta-Bernoulli for binary real-workspace outcomes. They are
deliberately small; the point is an independent, measurable predictor, not a
world model.
"""

from __future__ import annotations

import hashlib
from collections.abc import Sequence


def stable_key(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


class RecursiveLeastSquares:
    """Least-squares predictor updated online with a forgetting factor."""

    def __init__(
        self,
        n_features: int,
        *,
        forgetting: float = 1.0,
        delta: float = 0.01,
    ) -> None:
        self.n_features = max(1, int(n_features))
        self.forgetting = float(forgetting)
        self.delta = float(delta)
        self.reset()

    def reset(self) -> None:
        self.theta = [0.0] * self.n_features
        prior = 1.0 / max(self.delta, 1e-9)
        self.p_matrix = [
            [prior if row == col else 0.0 for col in range(self.n_features)]
            for row in range(self.n_features)
        ]

    def predict(self, features: Sequence[float]) -> float:
        vector = self._vector(features)
        return sum(weight * value for weight, value in zip(self.theta, vector))

    def update(self, features: Sequence[float], target: float) -> None:
        vector = self._vector(features)
        p_x = [
            sum(self.p_matrix[row][col] * vector[col] for col in range(self.n_features))
            for row in range(self.n_features)
        ]
        denominator = self.forgetting + sum(
            vector[col] * p_x[col] for col in range(self.n_features)
        )
        if abs(denominator) < 1e-12:
            return
        gain = [value / denominator for value in p_x]
        error = float(target) - self.predict(vector)
        self.theta = [
            weight + gain[index] * error for index, weight in enumerate(self.theta)
        ]
        for row in range(self.n_features):
            for col in range(self.n_features):
                self.p_matrix[row][col] = (
                    self.p_matrix[row][col] - gain[row] * p_x[col]
                ) / self.forgetting

    def loss(self, features: Sequence[float], target: float) -> float:
        error = self.predict(features) - float(target)
        return error * error

    def _vector(self, features: Sequence[float]) -> list[float]:
        vector = [float(value) for value in features[: self.n_features]]
        while len(vector) < self.n_features:
            vector.append(0.0)
        return vector


class BetaBernoulliPredictor:
    """Conjugate predictor for binary outcomes; score is the Brier loss."""

    def __init__(self, *, alpha: float = 1.0, beta: float = 1.0) -> None:
        self.alpha0 = float(alpha)
        self.beta0 = float(beta)
        self.reset()

    def reset(self) -> None:
        self.alpha = self.alpha0
        self.beta = self.beta0

    def predict(self, features: Sequence[float] = ()) -> float:
        del features
        return self.alpha / (self.alpha + self.beta)

    def update(self, features: Sequence[float], target: float) -> None:
        del features
        outcome = 1.0 if float(target) >= 0.5 else 0.0
        self.alpha += outcome
        self.beta += 1.0 - outcome

    def loss(self, features: Sequence[float], target: float) -> float:
        prediction = self.predict(features)
        outcome = 1.0 if float(target) >= 0.5 else 0.0
        return (prediction - outcome) ** 2


__all__ = ["BetaBernoulliPredictor", "RecursiveLeastSquares", "stable_key"]
