"""Streamed facts plus typed relation chains; scorer separate from networks."""

from collections import deque
from dataclasses import asdict, dataclass
import hashlib
import json
import random

import torch
from worlds import PERMUTATIONS, held


@dataclass
class StreamGraph:
    uid: str
    n: int
    edges: list[list[int]]
    events: list[list[int]]
    memory_node: int
    target_node: int
    depth: int
    idle: int
    memory_label: int
    label: int

    def to_dict(self):
        return asdict(self)


def latest_facts(world):
    result = {}
    for node, value in world.events:
        if node >= 0:
            result[node] = value
    return result


def oracle(world):
    facts = latest_facts(world)
    adjacency = [[] for _ in range(world.n)]
    for a, b, relation in world.edges:
        adjacency[a].append((b, relation))
    queue = deque(facts.items())
    seen = set(queue)
    answers = set()
    while queue:
        node, state = queue.popleft()
        if node == world.target_node:
            answers.add(state)
        for dst, relation in adjacency[node]:
            nxt = dst, PERMUTATIONS[relation][state]
            if nxt not in seen:
                seen.add(nxt)
                queue.append(nxt)
    if len(answers) > 1:
        raise ValueError("Ambiguous target; multi-premise inference is outside this pilot")
    return facts.get(world.memory_node, -1) + 1, (next(iter(answers)) + 1 if answers else 0)


def transform(sequence, state):
    for relation in sequence:
        state = PERMUTATIONS[relation][state]
    return state


def make_split(seed, count, depths, idles, novel, name):
    rng = random.Random(seed)
    worlds = []
    for i in range(count):
        label = i % 4
        depth = depths[(i // 4) % len(depths)]
        idle = idles[(i // (4 * len(depths))) % len(idles)]
        sequences = []
        for _ in range(2):
            while True:
                sequence = [rng.randrange(6) for _ in range(depth)]
                if held(sequence) == novel:
                    sequences.append(sequence)
                    break
        roots = [0, depth + 1]
        chosen = rng.randrange(2)
        root, target = roots[chosen], roots[chosen] + depth
        other = roots[1 - chosen]
        edges = [[base + j, base + j + 1, r] for base, seq in zip(roots, sequences) for j, r in enumerate(seq)]
        noise_start = 2 * (depth + 1)
        noise = set()
        while len(noise) < 4:
            a, b = rng.randrange(noise_start, 16), rng.randrange(noise_start, 16)
            if a != b:
                noise.add((a, b, rng.randrange(6)))
        edges += [list(e) for e in sorted(noise)]
        prefix = rng.choice([8, 12])
        events = [[other, rng.randrange(3)] for _ in range(prefix + depth + idle)]
        if label:
            value = next(s for s in range(3) if transform(sequences[chosen], s) == label - 1)
            for t in rng.sample(range(prefix - 1), rng.randrange(1, 4)):
                events[t] = [root, rng.randrange(3)]
            events[prefix - 1] = [root, value]
        ids = list(range(16))
        rng.shuffle(ids)
        edges = [[ids[a], ids[b], r] for a, b, r in edges]
        events = [[ids[a], v] for a, v in events]
        rng.shuffle(edges)
        world = StreamGraph(f"{name}:{seed}:{i}", 16, edges, events, ids[root], ids[target], depth, idle, 0, label)
        world.memory_label, actual = oracle(world)
        if actual != label:
            raise AssertionError("Generator/oracle target mismatch")
        worlds.append(world)
    rng.shuffle(worlds)
    return worlds


def revise(world, seed):
    """Append a genuinely new fact; keep the entire old history unchanged."""
    rng = random.Random(seed)
    result = StreamGraph(**world.to_dict())
    facts = latest_facts(world)
    old = facts.get(world.memory_node)
    value = rng.randrange(3) if old is None else (old + 1) % 3
    others = sorted(node for node in facts if node != world.memory_node)
    result.events += [[world.memory_node, value]]
    result.events += [[rng.choice(others), rng.randrange(3)] for _ in range(world.depth + world.idle)]
    result.uid += ":revised"
    result.memory_label, result.label = oracle(result)
    if result.label == world.label or result.memory_label == world.memory_label:
        raise AssertionError("Revision must change both answers")
    return result


def renamed(world, seed):
    rng = random.Random(seed)
    ids = list(range(world.n))
    rng.shuffle(ids)
    edges = [[ids[a], ids[b], r] for a, b, r in world.edges]
    rng.shuffle(edges)
    return StreamGraph(world.uid, world.n, edges, [[ids[a], v] for a, v in world.events],
                       ids[world.memory_node], ids[world.target_node], world.depth, world.idle,
                       world.memory_label, world.label)


def collate(worlds, snapshot=False, snapshot_ticks=12):
    b, n = len(worlds), worlds[0].n
    lengths = [snapshot_ticks if snapshot else len(w.events) for w in worlds]
    events = torch.zeros(b, max(lengths), n, 3)
    src, dst, rel = [], [], []
    for i, world in enumerate(worlds):
        if snapshot:
            for node, value in latest_facts(world).items():
                events[i, :, node, value] = 1
        else:
            for tick, (node, value) in enumerate(world.events):
                events[i, tick, node, value] = 1
        for a, c, r in world.edges:
            src.append(i * n + a)
            dst.append(i * n + c)
            rel.append(r)
    return {"events": events, "lengths": torch.tensor(lengths), "src": torch.tensor(src),
            "dst": torch.tensor(dst), "rel": torch.tensor(rel), "nodes": b * n, "batch": b,
            "memory": torch.tensor([i * n + w.memory_node for i, w in enumerate(worlds)]),
            "target": torch.tensor([i * n + w.target_node for i, w in enumerate(worlds)])}


def cache(worlds, batch_size, snapshot_ticks=12):
    result = []
    for i in range(0, len(worlds), batch_size):
        group = worlds[i:i + batch_size]
        result.append((collate(group), collate(group, snapshot=True, snapshot_ticks=snapshot_ticks),
                       torch.tensor([[w.memory_label, w.label] for w in group])))
    return result


def fingerprint(worlds):
    payload = json.dumps([w.to_dict() for w in worlds], sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode()).hexdigest()
