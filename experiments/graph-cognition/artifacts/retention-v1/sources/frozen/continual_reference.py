"""Finite rule-induction reference, with explicit stronger symbolic priors."""

from itertools import product

from continual_memory import decode
from continual_worlds import RULE_POOL, oracle


class RuleReference:
    def __init__(self):
        self.candidates = {p: list(RULE_POOL) for p in (2, 3, 4)}
        self.counts = {p: 0 for p in (2, 3, 4)}
        self.identified_after = {}

    def correct(self, predicate):
        self.candidates[predicate] = list(RULE_POOL)
        self.counts[predicate] = 0
        self.identified_after.pop(predicate, None)

    def observe(self, item, predicate):
        world = decode(item)
        base = {0: (0, 1, 2, 3), 1: (0, 2, 1, 3)}
        self.candidates[predicate] = [c for c in self.candidates[predicate]
            if oracle(world, world.query_times[0], {**base, predicate: c})[world.target] == item['label']]
        if not self.candidates[predicate]:
            raise ValueError('Feedback contradicts the reference hypothesis class')
        self.counts[predicate] += 1
        if len(self.candidates[predicate]) == 1:
            self.identified_after.setdefault(predicate, self.counts[predicate])

    def score(self, examples):
        predictions, truth = [], []
        for world in examples:
            active = sorted({r for _, _, r in world.edges if r >= 2})
            possibilities = product(*(self.candidates[r] for r in active))
            assignments = [dict(zip(active, values)) for values in possibilities]
            for phase, tick in enumerate(world.query_times):
                labels = {oracle(world, tick, {0: (0, 1, 2, 3), 1: (0, 2, 1, 3), **a})[world.target]
                          for a in assignments}
                predictions.append(next(iter(labels)) if len(labels) == 1 else None)
                truth.append(world.labels[phase][world.target])
        count = len(truth)
        return {'accuracy': sum(a == b for a, b in zip(predictions, truth)) / count,
                'coverage': sum(v is not None for v in predictions) / count,
                'queries': count, 'predictions': predictions,
                'candidate_counts': {str(k): len(v) for k, v in self.candidates.items()}}
