"""New J7 worlds using frozen J6 semantics and sampling, mixed training only."""

import random

import evidence_worlds as w
from paired_worlds import paired, TRANSFORMS


def split(seed, count, depths, idles, fanins, novel, name):
    # J6's identical rejection sampler, with a larger attempt cap. Keep its file frozen.
    rng = random.Random(seed)
    result = []
    for i in range(count):
        desired, redundant = i % 4, (i // 4) % 2 == 0
        depth = depths[(i // 4) % len(depths)]
        idle = idles[(i // (4 * len(depths))) % len(idles)]
        for _ in range(200000):
            ops, edges, previous = [0] * 48, [], list(range(8))
            for layer in range(depth):
                nodes = list(range(8 + 6 * layer, 14 + 6 * layer))
                for node in nodes:
                    parents = rng.sample(previous, rng.choice(fanins))
                    allowed = [1, 2, 3] if novel or not any(ops[a] == 1 for a in parents) else [1, 3]
                    ops[node] = rng.choice(allowed)
                    edges.extend([a, node, rng.randrange(2)] for a in parents)
                previous = nodes
            values = [rng.randrange(3) for _ in range(8)]
            order = list(range(8)); rng.shuffle(order)
            events = [[s, values[s]] for s in order] + [[-1, 0]] * (depth + idle)
            v = w.EvidenceWorld(f'{name}:{seed}:{i}', 48, ops, edges, list(range(8)), events,
                                0, rng.choice(previous), [], [], redundant)
            if (novel and not w.target_held(v)) or (not novel and w.held(v)):
                continue
            initial = w.oracle(v, len(events))
            if initial[v.target] != desired:
                continue
            candidates = []
            for source in sorted(w.ancestors(v) & set(range(8))):
                if values[source] == 0:
                    continue
                v.events = events + [[source, 0]]
                changes = w.oracle(v, len(v.events))[v.target] != initial[v.target]
                if ((desired == 0 or redundant) and not changes) or (desired != 0 and not redundant and changes):
                    candidates.append(source)
            v.events = events
            if not candidates:
                continue
            v.memory = rng.choice(candidates)
            v.query_times = [len(events)]
            v.events += [[v.memory, 0]] + [[-1, 0]] * (depth + idle)
            v.query_times.append(len(v.events))
            v.events += [[v.memory, values[v.memory]]] + [[-1, 0]] * (depth + idle)
            v.query_times.append(len(v.events))
            v.labels = [w.oracle(v, tick) for tick in v.query_times]
            assert v.labels[0] == v.labels[2]
            ids = list(range(v.n)); rng.shuffle(ids)
            result.append(w.renamed(v, ids, rng))
            break
        else:
            raise RuntimeError(f'No valid world: {name}/{i}')
    rng.shuffle(result)
    return result


def data(config, confirm):
    result = {
        'train_mixed': split(config['train_seed'], config['train_count'], [2, 3], [2, 4],
                             [2, 3], False, 'train_mixed'),
        'dev_mixed': split(config['dev_seed'], config['dev_count'], [2, 3], [2, 4],
                           [2, 3], False, 'dev_mixed'),
    }
    if not confirm:
        return result
    specs = [('iid2', [2, 3], [2, 4], [2], False),
             ('seen3', [2, 3], [2, 4], [3], False),
             ('novel', [2, 3], [2, 4], [2, 3], True),
             ('deep', [4, 5], [2, 4], [2, 3], False),
             ('arity4', [2, 3], [2, 4], [4], False),
             ('arity5', [2, 3], [2, 4], [5], False),
             ('combined', [4, 5], [16, 32], [5], True)]
    for i, (name, depths, idles, fanins, novel) in enumerate(specs):
        result[name] = split(config['test_seed'] + i, config['test_count'], depths, idles,
                             fanins, novel, name)
    for i, (name, depths, novel) in enumerate([
            ('pair_iid', [2, 3], False), ('pair_novel', [2, 3], True), ('pair_deep', [4, 5], False)]):
        base = split(config['pair_seed'] + i, config['test_count'], depths, [2, 4], [2], novel, name)
        members = [paired(w, config['pair_seed'] + 100 + i * config['test_count'] + j)
                   for j, w in enumerate(base)]
        for kind in TRANSFORMS:
            result[name + '/' + kind] = [v[kind] for v in members]
    return result
