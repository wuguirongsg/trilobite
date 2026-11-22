"""J4: four evidence states, converging DAGs, withdrawal and restoration."""

from dataclasses import dataclass, asdict
import hashlib
import json
import random
import torch

# State codes: no support, positive only, negative only, both.
BITS = ((0, 0), (1, 0), (0, 1), (1, 1))


@dataclass
class EvidenceWorld:
    uid: str
    n: int
    ops: list[int]
    edges: list[list[int]]
    sources: list[int]
    events: list[list[int]]
    memory: int
    target: int
    query_times: list[int]
    labels: list[list[int]]
    redundant: bool

    def to_dict(self):
        return asdict(self)


def combine(op, values):
    if op == 1:  # conjunction: all positive, any negative
        return int(all(t for t, f in values)), int(any(f for t, f in values))
    if op == 2:  # disjunction: any positive, all negative
        return int(any(t for t, f in values)), int(all(f for t, f in values))
    if op == 3:  # evidence union for the same proposition
        return int(any(t for t, f in values)), int(any(f for t, f in values))
    raise ValueError('Unknown gate')


def oracle(world, tick):
    """Iterative topological forward evaluation, independent of neural models."""
    current = {s: 0 for s in world.sources}
    for node, value in world.events[:tick]:
        if node >= 0:
            current[node] = value
    incoming = [[] for _ in range(world.n)]
    for a, b, r in world.edges:
        incoming[b].append((a, r))
    answer = {i: current.get(i, 0) for i in range(world.n) if world.ops[i] == 0}
    while len(answer) < world.n:
        changed = False
        for i in range(world.n):
            if i in answer or not all(a in answer for a, _ in incoming[i]):
                continue
            values = []
            for a, r in incoming[i]:
                t, f = BITS[answer[a]]
                values.append((f, t) if r else (t, f))
            answer[i] = BITS.index(combine(world.ops[i], values))
            changed = True
        if not changed:
            raise ValueError('Cycle or unsupported gate')
    return [answer[i] for i in range(world.n)]


def ancestors(world):
    found = {world.target}
    while True:
        new = found | {a for a, b, _ in world.edges if b in found}
        if new == found:
            return found
        found = new


def held(world):
    return any(world.ops[a] == 1 and world.ops[b] == 2 for a, b, _ in world.edges)


def target_held(world):
    relevant = ancestors(world)
    return any(a in relevant and b in relevant and world.ops[a] == 1 and world.ops[b] == 2
               for a, b, _ in world.edges)


def make_split(seed, count, depths, idles, fanin, novel, name, redundant=False, mixed=False):
    rng = random.Random(seed)
    result = []
    for i in range(count):
        desired = i % 4
        depth = depths[(i // 4) % len(depths)]
        idle = idles[(i // (4 * len(depths))) % len(idles)]
        want_redundant = redundant or (mixed and (i // 4) % 2 == 0)
        for attempt in range(20000):
            ops = [0] * 32
            edges = []
            previous = list(range(8))
            for layer in range(depth):
                nodes = list(range(8 + 4 * layer, 12 + 4 * layer))
                for node in nodes:
                    parents = rng.sample(previous, fanin)
                    allowed = [1, 2, 3] if novel or not any(ops[a] == 1 for a in parents) else [1, 3]
                    ops[node] = rng.choice(allowed)
                    edges.extend([a, node, rng.randrange(2)] for a in parents)
                previous = nodes
            target = rng.choice(previous)
            values = [rng.randrange(3) for _ in range(8)]
            order = list(range(8))
            rng.shuffle(order)
            events = [[s, values[s]] for s in order]
            events += [[-1, 0]] * (depth + idle)
            w = EvidenceWorld(f'{name}:{seed}:{i}', 32, ops, edges, list(range(8)), events, 0, target, [], [], want_redundant)
            if (novel and not target_held(w)) or (not novel and held(w)):
                continue
            initial = oracle(w, len(events))
            if initial[target] != desired:
                continue
            relevant = ancestors(w)
            candidates = []
            for source in range(8):
                if source not in relevant or values[source] == 0:
                    continue
                w.events = events + [[source, 0]]
                after = oracle(w, len(w.events))
                changes = after[target] != initial[target]
                if (desired == 0 or want_redundant) and not changes or desired != 0 and not want_redundant and changes:
                    candidates.append(source)
            w.events = events
            if not candidates:
                continue
            memory = rng.choice(candidates)
            first = len(events)
            w.memory = memory
            w.events = events + [[memory, 0]] + [[-1, 0]] * (depth + idle)
            second = len(w.events)
            w.events += [[memory, values[memory]]] + [[-1, 0]] * (depth + idle)
            third = len(w.events)
            w.query_times = [first, second, third]
            w.labels = [oracle(w, t) for t in w.query_times]
            if w.labels[0] != w.labels[2]:
                raise AssertionError('Restoration must restore full truth')
            ids = list(range(32))
            rng.shuffle(ids)
            w = renamed(w, ids, rng)
            result.append(w)
            break
        else:
            raise RuntimeError(f'Could not construct {name}/{i}/{desired}')
    rng.shuffle(result)
    return result


def renamed(w, ids, rng=None):
    v = EvidenceWorld(**w.to_dict())
    v.ops = [0] * w.n
    for i, op in enumerate(w.ops):
        v.ops[ids[i]] = op
    v.edges = [[ids[a], ids[b], r] for a, b, r in w.edges]
    if rng is not None:
        rng.shuffle(v.edges)
    v.sources = [ids[i] for i in w.sources]
    v.events = [[ids[n] if n >= 0 else -1, value] for n, value in w.events]
    v.memory, v.target = ids[w.memory], ids[w.target]
    v.labels = [[0] * w.n for _ in w.labels]
    for k, labels in enumerate(w.labels):
        for i, value in enumerate(labels):
            v.labels[k][ids[i]] = value
    return v


def fingerprint(values):
    return hashlib.sha256(json.dumps([w.to_dict() for w in values], sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def make_data(config, confirm):
    data = {'train': make_split(config['train_seed'], config['train_count'], [2, 3], [2, 4], 2, False, 'train', mixed=True),
            'dev': make_split(config['dev_seed'], config['dev_count'], [2, 3], [2, 4], 2, False, 'dev', mixed=True)}
    if confirm:
        spec = [('iid', [2, 3], [2, 4], 2, False, False), ('novel', [2, 3], [2, 4], 2, True, False),
                ('deep', [4, 5], [2, 4], 2, False, False), ('delay', [2, 3], [48, 96], 2, False, False),
                ('fanin3', [2, 3], [2, 4], 3, False, False), ('combined', [4, 5], [48, 96], 3, True, False),
                ('redundant', [2, 3], [2, 4], 2, False, True)]
        for i, (name, depths, idles, degree, novel, redundant) in enumerate(spec):
            data[name] = make_split(config['test_seed'] + i, config['test_count'], depths, idles, degree, novel, name, redundant)
    return data


def collate(values, phase):
    b, n = len(values), values[0].n
    lengths = [w.query_times[phase] for w in values]
    events = torch.zeros(b, max(lengths), n, 4)
    src, dst, rel = [], [], []
    labels = []
    for i, w in enumerate(values):
        for t, (node, value) in enumerate(w.events[:lengths[i]]):
            if node >= 0:
                events[i, t, node, value] = 1
        for a, c, r in w.edges:
            src.append(i * n + a)
            dst.append(i * n + c)
            rel.append(r)
        labels.append(w.labels[phase])
    degree = torch.zeros(b * n)
    degree.index_add_(0, torch.tensor(dst), torch.ones(len(dst)))
    inputs = {'events': events, 'lengths': torch.tensor(lengths), 'src': torch.tensor(src), 'dst': torch.tensor(dst),
              'rel': torch.tensor(rel), 'ops': torch.nn.functional.one_hot(torch.tensor([op for w in values for op in w.ops]), 4).float(),
              'degree': degree.unsqueeze(1) / 3, 'nodes': b * n, 'batch': b, 'n': n}
    return inputs, torch.tensor(labels), torch.tensor([w.memory for w in values]), torch.tensor([w.target for w in values])


def cache(values, batch_size):
    return [[collate(values[i:i + batch_size], phase) for phase in range(3)] for i in range(0, len(values), batch_size)]
