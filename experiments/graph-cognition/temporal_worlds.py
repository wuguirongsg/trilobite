"""Streaming latest-state task. Oracle and explicit-storage controls only."""

from dataclasses import asdict, dataclass
import hashlib
import json
import random

import torch


@dataclass
class Episode:
    uid: str
    n: int
    events: list[list[int]]  # addressed entity, explicit status (0 or 1)
    query: int
    gap: int
    label: int  # unknown=0; latest explicit status+1 otherwise

    def to_dict(self):
        return asdict(self)


def oracle(episode):
    for entity, value in reversed(episode.events):
        if entity == episode.query:
            return value + 1
    return 0


def make_episodes(seed, count, gaps, n, split):
    rng = random.Random(seed)
    episodes = []
    for i in range(count):
        label = i % 3
        gap = gaps[(i // 3) % len(gaps)]
        query = rng.randrange(n)
        other = [j for j in range(n) if j != query]
        events = [[rng.choice(other), rng.randrange(2)] for _ in range(12 + gap)]
        if label:
            # Initial and revised facts are independent; no fixed "flip first"
            # shortcut. Latest target event is at the prefix/suffix boundary.
            positions = rng.sample(range(11), rng.randrange(1, 4)) + [11]
            for position in positions:
                events[position] = [query, rng.randrange(2)]
            events[11] = [query, label - 1]
        episode = Episode(f"{split}:{seed}:{i}", n, events, query, gap, label)
        if oracle(episode) != label:
            raise AssertionError("Temporal generator/oracle disagreement")
        episodes.append(episode)
    rng.shuffle(episodes)
    return episodes


def collate(episodes):
    size = len(episodes)
    n = episodes[0].n
    lengths = [len(e.events) for e in episodes]
    inputs = torch.zeros(size, max(lengths), n, 2)
    for i, episode in enumerate(episodes):
        if episode.n != n:
            raise ValueError("Mixed entity counts in one batch")
        for tick, (entity, value) in enumerate(episode.events):
            if entity >= 0:
                inputs[i, tick, entity, value] = 1
    return {"events": inputs, "query": torch.tensor([e.query for e in episodes]),
            "lengths": torch.tensor(lengths)}


def cache(episodes, batch_size):
    return [(collate(episodes[i:i + batch_size]),
             torch.tensor([e.label for e in episodes[i:i + batch_size]]))
            for i in range(0, len(episodes), batch_size)]


def changed_last(episode):
    result = Episode(**episode.to_dict())
    for tick in range(len(result.events) - 1, -1, -1):
        entity, value = result.events[tick]
        if entity == result.query:
            result.events[tick] = [entity, 1 - value]
            result.label = oracle(result)
            if result.label == episode.label:
                raise AssertionError("Counterfactual truth did not change")
            return result
    raise ValueError("Unknown episode has no fact to revise")


def renamed(episode, seed):
    rng = random.Random(seed)
    ids = list(range(episode.n))
    rng.shuffle(ids)
    return Episode(episode.uid, episode.n, [[ids[a] if a >= 0 else -1, v] for a, v in episode.events],
                   ids[episode.query], episode.gap, episode.label)


def bounded_log(episode, capacity):
    observed_events = [event for event in episode.events if event[0] >= 0]
    for entity, value in reversed(observed_events[-capacity:]):
        if entity == episode.query:
            return value + 1
    return 0


def exact_register(episode):
    state = {}
    for entity, value in episode.events:
        if entity >= 0:
            state[entity] = value + 1
    return state.get(episode.query, 0)


def fingerprint(episodes):
    payload = json.dumps([e.to_dict() for e in episodes], sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode()).hexdigest()
