"""Paired short/wide histories, explicit silent ticks, no answer in inputs."""

import random
import torch
import joint_worlds as base
from revision_run import late_worlds


def extend(world, count, seed, silent=False):
    v = base.StreamGraph(**world.to_dict())
    rng = random.Random(seed)
    others = sorted(n for n in base.latest_facts(world) if n != world.memory_node)
    v.events += [[-1, 0] if silent else [rng.choice(others), rng.randrange(3)] for _ in range(count)]
    assert base.oracle(v) == (v.memory_label, v.label)
    return v


def retime(values, idles, seed):
    result = []
    for i, world in enumerate(values):
        idle = idles[i % len(idles)]
        v = extend(world, idle - world.idle, seed + i)
        v.idle = idle
        result.append(v)
    return result


def revise(values, seed):
    result = []
    for i, world in enumerate(values):
        v = base.revise(world, seed + i)
        if ':silent' in world.uid:
            v.events = v.events[:len(world.events) + 1] + [[-1, 0]] * (world.depth + world.idle)
        assert base.oracle(v) == (v.memory_label, v.label)
        result.append(v)
    return result


def make_data(config, confirm):
    data = {}
    for name, seed, count in [('train', config['train_seed'], config['train_count']),
                              ('dev', config['dev_seed'], config['dev_count'])]:
        values = base.make_split(seed, count, [2, 3], [2], False, name)
        data[name + '_short'] = retime(values, [2, 4], seed + 10000)
        data[name + '_wide'] = retime(values, [2, 4, 12, 24], seed + 10000)
    groups = []
    if confirm:
        spec = [('iid', [2, 3], [2, 4], False), ('novel', [2, 3], [2, 4], True),
                ('delay', [2, 3], [12, 24], False), ('path', [4, 5, 6], [2, 4], False),
                ('combined', [4, 5, 6], [12, 24], True), ('late', [2, 3], [2, 4], False),
                ('extreme', [2, 3], [48, 96], False), ('extreme_combined', [4, 5, 6], [48, 96], True),
                ('silent', [2, 3], [48, 96], False)]
        for i, (name, depths, idles, novel) in enumerate(spec):
            values = base.make_split(config['test_seed'] + i, config['test_count'], depths, idles, novel, name)
            if name == 'late':
                values = late_worlds(values)
            if name == 'silent':
                for w in values:
                    wait = w.depth + w.idle
                    w.events = w.events[:-wait] + [[-1, 0]] * wait
                    w.uid += ':silent'
            data[name] = values
            groups.append(name)
    for name in list(data):
        data[name + '_after'] = revise(data[name], config['revision_seed'])
        if name in groups:
            data[name + '_twice'] = revise(data[name + '_after'], config['revision_seed'] + 100000)
            data[name + '_hold'] = [extend(w, 64, i, silent=True) for i, w in enumerate(data[name])]
    return data, groups


def collate(values):
    # The shared collator does not know the -1 no-observation sentinel.
    safe = []
    for w in values:
        v = base.StreamGraph(**w.to_dict())
        v.events = [[max(0, n), value] for n, value in w.events]
        safe.append(v)
    result = base.collate(safe)
    for i, w in enumerate(values):
        for t, (node, _) in enumerate(w.events):
            if node < 0:
                result['events'][i, t] = 0
    return result


def cache(values, batch_size):
    result = []
    for i in range(0, len(values), batch_size):
        batch = values[i:i + batch_size]
        inputs = collate(batch)
        labels = torch.tensor([[w.memory_label, w.label] for w in batch])
        result.append((inputs, inputs, labels))
    return result


def renamed(world, seed):
    rng = random.Random(seed)
    ids = list(range(world.n))
    rng.shuffle(ids)
    v = base.StreamGraph(**world.to_dict())
    v.edges = [[ids[a], ids[b], r] for a, b, r in world.edges]
    rng.shuffle(v.edges)
    v.events = [[ids[n] if n >= 0 else -1, value] for n, value in world.events]
    v.memory_node, v.target_node = ids[world.memory_node], ids[world.target_node]
    return v
