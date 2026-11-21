"""Bounded feedback memory; no future events or intermediate oracle labels."""

from copy import deepcopy
import hashlib
import json
import random

import torch
import evidence_worlds as worlds


def case(world, phase, family, version):
    raw = deepcopy(world.to_dict())
    tick = raw['query_times'][phase]
    label = raw['labels'][phase][world.target]
    del raw['labels']
    raw['memory'] = 0
    raw['redundant'] = False
    raw['events'] = raw['events'][:tick]
    raw['query_times'] = [tick] * 3
    return {'world': raw, 'label': label, 'family': family, 'version': version,
            'phase': phase, 'origin_uid': world.uid}


def decode(item):
    raw = deepcopy(item['world']); raw['labels'] = [[0] * raw['n'] for _ in range(3)]
    return worlds.EvidenceWorld(**raw)


def key(item):
    raw = dict(item['world']); raw.pop('uid')
    return hashlib.sha256(json.dumps(raw, sort_keys=True).encode()).hexdigest()


def collate(items):
    values = [decode(v) for v in items]
    inputs, _, _, target = worlds.collate(values, 0)
    return inputs, torch.tensor([v['label'] for v in items]), target


class FeedbackMemory:
    def __init__(self, quota, byte_limit, seed):
        self.quota, self.byte_limit = quota, byte_limit
        self.buckets = {k: [] for k in ('base', 'A', 'B', 'C')}
        self.seen = {k: 0 for k in self.buckets}
        self.population_rng = random.Random(seed)
        self.sample_rng = random.Random(seed + 1)

    def add(self, item):
        family = item['family']
        self.seen[family] += 1
        values = self.buckets[family]
        if len(values) < self.quota:
            values.append(deepcopy(item))
        else:
            index = self.population_rng.randrange(self.seen[family])
            if index < self.quota:
                values[index] = deepcopy(item)
        if self.size_bytes() > self.byte_limit:
            raise ValueError('Feedback memory byte budget exceeded')

    def sample(self, count):
        values = [v for bucket in self.buckets.values() for v in bucket]
        return [deepcopy(self.sample_rng.choice(values)) for _ in range(count)] if values else []

    def invalidate(self, family, version):
        old = len(self.buckets[family])
        self.buckets[family] = [v for v in self.buckets[family] if v['version'] == version]
        self.seen[family] = len(self.buckets[family])
        return old - len(self.buckets[family])

    def size_bytes(self):
        return len(json.dumps(self.buckets, sort_keys=True, separators=(',', ':')).encode())

    def state(self):
        return {'buckets': deepcopy(self.buckets), 'seen': dict(self.seen),
                'population_rng': self.population_rng.getstate(), 'sample_rng': self.sample_rng.getstate(),
                'quota': self.quota, 'byte_limit': self.byte_limit}

    @classmethod
    def restore(cls, state):
        value = cls(state['quota'], state['byte_limit'], 0)
        value.buckets, value.seen = deepcopy(state['buckets']), dict(state['seen'])
        value.population_rng.setstate(state['population_rng']); value.sample_rng.setstate(state['sample_rng'])
        return value


def stream(examples, family, version, seed):
    order = list(examples); random.Random(seed).shuffle(order)
    return [case(w, phase, family, version) for w in order for phase in range(3)]
