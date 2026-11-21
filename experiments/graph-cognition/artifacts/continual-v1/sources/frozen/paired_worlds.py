"""J5: truth-preserving interventions on the queried gate only."""

from copy import deepcopy
import random

import evidence_worlds as worlds

TRANSFORMS = ('base', 'duplicate1', 'duplicate2', 'neutral1', 'neutral2')


def paired(w, seed):
    rng = random.Random(seed)
    base = deepcopy(w)
    used = set(base.sources) | {a for a, _, _ in base.edges} | {b for _, b, _ in base.edges}
    spare = [i for i in range(base.n) if i not in used and base.ops[i] == 0]
    neutral = rng.sample(spare, 2)
    value = {1: 1, 2: 2, 3: 0}[base.ops[base.target]]
    # All five members see identical extra source events and query times.
    # Only their final gate's edge multiset differs.
    base.sources += neutral
    base.events = base.events[:8] + [[i, value] for i in neutral] + base.events[8:]
    base.query_times = [t + 2 for t in base.query_times]
    base.labels = [worlds.oracle(base, t) for t in base.query_times]
    edge = deepcopy(rng.choice([e for e in base.edges if e[1] == base.target]))
    members = {'base': base}
    for kind in TRANSFORMS[1:]:
        v = deepcopy(base)
        count = int(kind[-1])
        v.uid = base.uid + '/' + kind
        v.edges += ([deepcopy(edge) for _ in range(count)] if kind.startswith('duplicate')
                    else [[i, base.target, 0] for i in neutral[:count]])
        v.labels = [worlds.oracle(v, t) for t in v.query_times]
        if v.labels != base.labels:
            raise AssertionError('Intervention changed semantic truth')
        members[kind] = v
    return members


def make_data(config):
    specs = [('iid', [2, 3], False), ('novel', [2, 3], True), ('deep', [4, 5], False)]
    result = {}
    for j, (name, depths, novel) in enumerate(specs):
        examples = worlds.make_split(config['test_seed'] + j, config['count'], depths,
                                     [2, 4], 2, novel, name, mixed=True)
        pairs = [paired(w, config['pair_seed'] + i + j * config['count']) for i, w in enumerate(examples)]
        result[name] = {kind: [p[kind] for p in pairs] for kind in TRANSFORMS}
    return result
