"""Anonymous relation-composition worlds. No model or LLM dependencies."""

from collections import deque
from dataclasses import asdict, dataclass
import hashlib
import json
import random


# Scorer/generator semantics only. Neural models never import this table.
PERMUTATIONS = ((0, 1, 2), (1, 0, 2), (0, 2, 1), (2, 1, 0), (1, 2, 0), (2, 0, 1))
HELD_PAIRS = frozenset(((0, 1), (1, 0), (2, 3), (3, 2), (4, 5), (5, 4)))


@dataclass
class World:
    uid: str
    n: int
    edges: list[list[int]]  # source, target, relation
    source: int
    target: int
    depth: int
    label: int

    def to_dict(self):
        return asdict(self)


def oracle(world):
    """Exact product-graph reachability, not a planted-path label lookup."""
    adjacency = [[] for _ in range(world.n)]
    for src, dst, relation in world.edges:
        adjacency[src].append((dst, relation))
    queue = deque([(world.source, 0)])
    seen = set(queue)
    answers = set()
    while queue:
        node, state = queue.popleft()
        if node == world.target:
            answers.add(state)
        for dst, relation in adjacency[node]:
            nxt = dst, PERMUTATIONS[relation][state]
            if nxt not in seen:
                seen.add(nxt)
                queue.append(nxt)
    if len(answers) != 1:
        raise ValueError(f"Expected one entailed state, found {answers}")
    return answers.pop()


def sequence_state(sequence):
    state = 0
    for relation in sequence:
        state = PERMUTATIONS[relation][state]
    return state


def held(sequence):
    return any(pair in HELD_PAIRS for pair in zip(sequence, sequence[1:]))


def make_world(rng, uid, depth, desired_label, novel, n=64, distractors=96):
    while True:
        sequence = [rng.randrange(6) for _ in range(depth)]
        if held(sequence) == novel and sequence_state(sequence) == desired_label:
            break
    # Distractors may cycle, but never lead into the query path. Their topology
    # is sampled independently of labels; path nodes have no semantic features.
    first_noise = depth + 1
    edges = [[i, i + 1, relation] for i, relation in enumerate(sequence)]
    noise_edges = set()
    while len(noise_edges) < distractors:
        src = rng.randrange(first_noise, n)
        dst = rng.randrange(first_noise, n)
        if src != dst:
            noise_edges.add((src, dst, rng.randrange(6)))
    edges += [list(edge) for edge in sorted(noise_edges)]
    # Activate dead-end branches too, so "active" is not a sufficient answer.
    for i in range(depth):
        edges.append([i, rng.randrange(depth + 1, n), rng.randrange(6)])
    permutation = list(range(n))
    rng.shuffle(permutation)
    edges = [[permutation[a], permutation[b], r] for a, b, r in edges]
    rng.shuffle(edges)
    world = World(uid, n, edges, permutation[0], permutation[depth], depth, desired_label)
    if oracle(world) != desired_label:
        raise AssertionError("Generator disagrees with independent graph oracle")
    return world


def make_split(seed, count, depths, novel, split):
    rng = random.Random(seed)
    worlds = [
        make_world(rng, f"{split}:{seed}:{i}", depths[(i // 3) % len(depths)], i % 3, novel)
        for i in range(count)
    ]
    rng.shuffle(worlds)
    return worlds


def renamed(world, seed):
    rng = random.Random(seed)
    permutation = list(range(world.n))
    rng.shuffle(permutation)
    edges = [[permutation[a], permutation[b], r] for a, b, r in world.edges]
    rng.shuffle(edges)
    return World(world.uid, world.n, edges, permutation[world.source],
                 permutation[world.target], world.depth, world.label)


def fingerprint(worlds):
    payload = json.dumps([w.to_dict() for w in worlds], sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode()).hexdigest()
