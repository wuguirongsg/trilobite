"""Additional timing stress, specified before E2a training/evaluation starts.

Keep primary training/gates fixed. Ask once before a late revision, and once
after. Independent replays of the two prefixes have identical pre-revision
states; there is no model reset inserted into the full post-revision sequence.
"""

import random

from temporal_worlds import Episode, make_episodes, oracle


def make_stress(seed=1650001, count=360):
    originals = make_episodes(seed, count, [3, 6], 4, "late_revision")
    rng = random.Random(seed + 1)
    before, after = [], []
    for i, original in enumerate(originals):
        delay = [12, 24][i % 2]
        others = [j for j in range(original.n) if j != original.query]
        middle = [[rng.choice(others), rng.randrange(2)] for _ in range(delay)]
        prefix = original.events[:11] + middle
        post = original.events[:11] + middle + original.events[11:]
        a = Episode(original.uid + ":before", original.n, prefix, original.query, delay, 0)
        b = Episode(original.uid + ":after", original.n, post, original.query, original.gap, 0)
        a.label, b.label = oracle(a), oracle(b)
        before.append(a)
        after.append(b)
    return before, after
