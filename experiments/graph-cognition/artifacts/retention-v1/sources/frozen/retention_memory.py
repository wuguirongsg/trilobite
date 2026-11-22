"""E3b keeps the same reservoir; past sampling changes use, never retention."""

from copy import deepcopy

from continual_memory import FeedbackMemory as PreviousMemory


class FeedbackMemory(PreviousMemory):
    def sample_past(self, count, current_family):
        families = [f for f, values in self.buckets.items() if values and f != current_family]
        if not families or count % len(families):
            raise ValueError('Past-task replay requires nonempty, evenly divisible buckets')
        result = [deepcopy(self.sample_rng.choice(self.buckets[f]))
                  for f in families for _ in range(count // len(families))]
        self.sample_rng.shuffle(result)
        return result
