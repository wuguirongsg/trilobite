"""Test B-message supervision with frozen data, weights and comparison budget."""

import argparse
from collections import defaultdict
import gzip
import json
from pathlib import Path
from random import Random

import torch
import torch.nn.functional as F

import diagnostic_worlds as tasks
from deep_message_trace import reachable, verified_archive
from diagnostic_run import ROOT, model_from, node_depths, write
from evidence_worlds import EvidenceWorld, collate
from message_intervention import PARENT, PARENT_HASH, forward, last_updates, normalize

RETENTION = ROOT / "artifacts/retention-v1"
RETENTION_HASH = "a6af099e5d8b490cc03f2f6c64d1d54d961f1a3050b3fe7ab6d8f818799fe08c"
DIAGNOSTIC = ROOT / "artifacts/b-relation-aggregation-v1"
DIAGNOSTIC_HASH = "6cda7b0f880b0483be1553ad96491be1dd980e938df65cee91b2c2e3241a0de0"
MODES = ("frozen", "query", "message")
BATCH = 24


def load_gzip(path):
    with gzip.open(path, "rt") as stream:
        return json.load(stream)


def inputs_key(world):
    return json.dumps({k: v for k, v in world.to_dict().items()
                       if k not in ("uid", "labels", "redundant")}, sort_keys=True)


def make_eval(original, revised, training, old_graphs, diagnostic):
    specs = (("deep_AB", 9430201, 64, [2, 3], "A_B"),
             ("deep_B", 9430202, 64, [3], "old_B"),
             ("deep_A", 9430203, 32, [2], "old_A"))
    previous = {inputs_key(w) for w in training}
    previous.update(inputs_key(EvidenceWorld(**w)) for w in diagnostic)
    previous.update(inputs_key(EvidenceWorld(**w)) for g in old_graphs.values() for w in g)
    groups = {3: {}, 4: {}}
    for name, seed, count, predicates, pattern in specs:
        values = tasks.split(seed, count, [4], predicates, original, name,
                             secondary_tables=revised, pattern=pattern)
        for world in values:
            key = inputs_key(world)
            if key in previous:
                raise ValueError("Evaluation instance overlaps previous inputs")
            previous.add(key)
        for stage, tables in ((3, original), (4, revised)):
            groups[stage][name] = [tasks.relabel(w, tables) for w in values]
            for world in groups[stage][name]:
                for phase, tick in enumerate(world.query_times):
                    if world.labels[phase] != tasks.reference(world, tick, tables):
                        raise ValueError("Evaluation rule solvers disagreed")
    return groups


@torch.no_grad()
def targets_for_messages(model, worlds, phase, tables):
    inputs, _, _, _ = collate(worlds, phase)
    output, hidden, messages = forward(model, inputs, observe=True)
    labels = output.argmax(-1)
    last = last_updates(inputs)

    donors = defaultdict(list)
    queries = []
    offset = 0
    for row, world in enumerate(worlds):
        depth = node_depths(world)
        out_edges, degree = defaultdict(list), defaultdict(int)
        b_edge = None
        for index, (src, dst, rel) in enumerate(world.edges, offset):
            degree[dst] += 1
            out_edges[src].append((src, dst, rel, index))
            if rel >= 2:
                if rel != 3 or b_edge is not None:
                    raise ValueError("Training must contain exactly one B edge per graph")
                b_edge = (src, dst, index)
        if b_edge is None:
            raise ValueError("No B edge found")
        offset += len(world.edges)
        src, dst, index = b_edge
        state = world.labels[phase]
        excluded = reachable(dst, out_edges)
        signature = {n: (world.ops[n], depth[n], degree[n]) for n in depth}
        for node in depth:
            if node not in excluded and (depth[node] or node in world.sources) and labels[row, node] == state[node]:
                representative = hidden[last[row * world.n + node]][row * world.n + node]
                value = representative @ model.core.relations[0]
                if value.norm() >= 1e-6:
                    donors[(*signature[node], state[node])].append((row, node, value, float(value.norm())))
        tick, st = last[row * world.n + dst], last[row * world.n + src]
        if not st < tick < world.query_times[phase]:
            raise ValueError("Unexpected B update schedule")
        source = hidden[st][row * world.n + src]
        ordinary = messages[tick][index]
        torch.testing.assert_close(source @ model.new_relations[1], ordinary, atol=2e-6, rtol=1e-5)
        queries.append((row, source, float(ordinary.norm()), (*signature[src], tables[3][state[src]])))

    result = {}
    for row, source, norm, signature in queries:
        options = [donor for donor in donors[signature] if donor[0] != row]
        if options and norm >= 1e-6:
            reference = min(options, key=lambda d: (abs(d[3] - norm), d[0], d[1]))[2]
            result[row] = (source, normalize(reference, norm), norm)
    return result


def train(model, worlds, schedule, teacher, mode):
    old = {name: value.clone() for name, value in model.state_dict().items()}
    relation = model.new_relations[1]
    relation.requires_grad_(True)
    optimizer = torch.optim.Adam([relation], lr=0.003)
    losses = []
    for phase, indices in schedule:
        inputs, labels, memory, target = collate([worlds[i] for i in indices], phase)
        rows = torch.arange(len(indices))
        logits = model(inputs)
        query = (F.cross_entropy(logits[rows, memory], labels[rows, memory]) +
                 F.cross_entropy(logits[rows, target], labels[rows, target])) / 2
        extra = query.new_zeros(())
        if mode == "message":
            refs = [teacher[phase][i] for i in indices if i in teacher[phase]]
            if refs:
                source, value, norm = zip(*refs)
                residual = torch.stack(source) @ relation - torch.stack(value)
                extra = (residual.square().sum(dim=1) / residual.new_tensor(norm).square()).mean()
        loss = query + 0.5 * extra
        optimizer.zero_grad()
        loss.backward()
        optimizer.step()
        losses.append([float(query.detach()), float(extra.detach())])
    if any(name != "new_relations.1" and not torch.equal(old[name], value)
           for name, value in model.state_dict().items()):
        raise ValueError("An unrelated parameter changed")
    return relation.detach().clone(), losses


@torch.no_grad()
def predict(model, worlds):
    logits, truth, chosen = [], [], []
    for phase in range(3):
        inputs, labels, memory, target = collate(worlds, phase)
        scores = model(inputs)
        rows = torch.arange(len(worlds))
        logits.append(scores)
        chosen.append(torch.stack((scores[rows, memory].argmax(-1), scores[rows, target].argmax(-1)), -1))
        truth.append(torch.stack((labels[rows, memory], labels[rows, target]), -1))
    predicted, expected = torch.stack(chosen, 1), torch.stack(truth, 1)
    correct = predicted == expected
    return logits, predicted.tolist(), {
        "six_correct": int(correct.all(dim=(1, 2)).sum()), "worlds": len(worlds),
        "target_correct": int(correct[:, :, 1].sum()), "target_queries": len(worlds) * 3,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    output = parser.parse_args().output
    output.mkdir(parents=True, exist_ok=False)
    torch.set_num_threads(1)
    torch.use_deterministic_algorithms(True)
    weights = {(seed, stage): f"diagnostic/checkpoints/relation_all-{seed}-stage{stage}.pt"
               for seed in range(5) for stage in (3, 4)}
    paths = ["diagnostic/data.json.gz", *weights.values()]
    verified_archive(PARENT, PARENT_HASH, paths)
    verified_archive(RETENTION, RETENTION_HASH, ["data.json.gz"])
    verified_archive(DIAGNOSTIC, DIAGNOSTIC_HASH, ["fresh-worlds.json.gz"])
    train_raw = load_gzip(RETENTION / "data.json.gz")["train/B"]
    training = [EvidenceWorld(**w) for w in train_raw]
    original, revised = tasks.rules(7310001)
    groups = make_eval(original, revised, training, load_gzip(PARENT / paths[0]),
                       load_gzip(DIAGNOSTIC / "fresh-worlds.json.gz"))
    rng = Random(9430255)
    schedule = []
    for _ in range(2):
        for phase in range(3):
            order = list(range(len(training)))
            rng.shuffle(order)
            schedule.extend((phase, order[i:i + BATCH]) for i in range(0, len(order), BATCH))
    if len(schedule) != 48:
        raise ValueError("Unexpected optimizer budget")

    stats, detailed, fitted = {}, {}, {}
    for seed in range(5):
        def load(stage):
            return model_from(PARENT / weights[seed, stage], seed)

        base = load(3)
        teacher = [targets_for_messages(base, training, phase, original) for phase in range(3)]
        per_mode = {"frozen": base.new_relations[1]}
        fitted[seed] = {"match_counts": [len(m) for m in teacher], "training": {}}
        for mode in MODES[1:]:
            matrix, losses = train(load(3), training, schedule, teacher, mode)
            per_mode[mode] = matrix
            fitted[seed]["training"][mode] = {"matrix": matrix.tolist(), "losses": losses}
        for stage, data in groups.items():
            model = load(stage)
            if not torch.equal(model.new_relations[1], per_mode["frozen"]):
                raise ValueError("B matrices differ before transfer")
            for name, worlds in data.items():
                prior = None
                for mode in MODES:
                    with torch.no_grad():
                        model.new_relations[1].copy_(per_mode[mode])
                    logits, predictions, scores = predict(model, worlds)
                    if mode == "frozen":
                        prior = logits
                    elif name == "deep_A" and any(not torch.equal(a, b) for a, b in zip(prior, logits, strict=True)):
                        raise ValueError("No-B evaluation logits changed")
                    key = f"{seed}/{stage}/{name}/{mode}"
                    stats[key], detailed[key] = scores, predictions
        print(f"seed={seed} complete, teacher coverage={fitted[seed]['match_counts']}", flush=True)

    write(output / "summary.json", stats)
    details = {"groups": {s: {g: [w.to_dict() for w in worlds] for g, worlds in d.items()}
                          for s, d in groups.items()}, "predictions": detailed, "fitted": fitted,
               "torch": torch.__version__}
    with gzip.GzipFile(output / "details.json.gz", "wb", mtime=0) as stream:
        stream.write(json.dumps(details, separators=(",", ":")).encode())


if __name__ == "__main__":
    main()
