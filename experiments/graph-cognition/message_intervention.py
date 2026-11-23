"""Paired diagnostics with a single frozen-edge message replacement."""

import argparse
from collections import Counter, defaultdict
import gzip
import json
from pathlib import Path
from unittest.mock import patch

import torch

from diagnostic_run import ROOT, digest, model_from, node_depths, write
from evidence_worlds import EvidenceWorld, collate

PARENT = ROOT / "artifacts/diagnostic-demo-v1"
PARENT_HASH = "525accdcb42374a549a49cd853848dad1b251d6413781e8e51ec2f91b9611dfc"
CONDITIONS = ("original", "same_class", "random_direction", "different_class")


def last_updates(inputs):
    dirty = torch.zeros(inputs["nodes"], dtype=torch.bool)
    last = torch.full((inputs["nodes"],), -1, dtype=torch.long)
    for tick, events in enumerate(inputs["events"].transpose(0, 1)):
        received = torch.zeros_like(last)
        received.index_add_(0, inputs["dst"], dirty[inputs["src"]].long())
        dirty = events.reshape(-1, 4).any(1) | (received > 0)
        if tick == 0:
            dirty.fill_(True)
        last[dirty] = tick
    return last.tolist()


def forward(model, inputs, edits=None, observe=False):
    messages, states = [], []
    aggregate = model.core.aggregate
    tick = 0

    def edit(values, *args):
        nonlocal tick
        if observe:
            messages.append(values.clone())
        if edits and tick in edits:
            indices, replacements = zip(*edits[tick])
            values = values.clone()
            values[list(indices)] = torch.stack(replacements)
        tick += 1
        return aggregate(values, *args)

    handle = model.core.readout.register_forward_pre_hook(
        lambda _, args: states.append(args[0].clone()) if observe else None)
    try:
        with patch.object(model.core, "aggregate", edit):
            return model(inputs), states, messages
    finally:
        handle.remove()


def normalize(message, norm):
    return message * (norm / message.norm())


def random_control(original, replacement, generator):
    original64 = original.double()
    norm = original64.norm()
    axis = original64 / norm
    # The chord length avoids loss of precision from a near-unit dot product.
    chord = (replacement.double() - original64).norm() / norm
    cosine = (1 - chord.square() / 2).clamp(-1, 1)
    direction = torch.randn(original.shape, generator=generator).double()
    orthogonal = direction - torch.dot(direction, axis) * axis
    perturbed = norm * (cosine * axis + (1 - cosine.square()).sqrt() * normalize(orthogonal, 1))
    return perturbed.to(original.dtype)


def select_cases(model, worlds, phase, inputs, output, states, messages, generator):
    classes = output.argmax(-1)
    last = last_updates(inputs)
    matrices = torch.cat((model.core.relations, torch.stack(list(model.new_relations))))
    donors = defaultdict(list)
    candidates = []
    offset = 0
    for row, world in enumerate(worlds):
        depth = node_depths(world)
        incoming = defaultdict(list)
        for index, (source, target, rel) in enumerate(world.edges, offset):
            incoming[target].append((source, rel, index))
        offset += len(world.edges)
        affected = set()
        for node in sorted(depth, key=depth.get):
            if any(rel >= 2 or source in affected for source, rel, _ in incoming[node]):
                affected.add(node)
        truth = world.labels[phase]
        signature = {n: (world.ops[n], depth[n], len(incoming[n])) for n in depth}
        for node in depth:
            if depth[node] and node not in affected and classes[row, node] == truth[node]:
                donors[signature[node]].append((row, node, truth[node]))
        for source, rel, index in sorted(incoming[world.target]):
            if classes[row, source] == truth[source] and any(r >= 2 for _, r, _ in incoming[source]):
                candidates.append((row, source, rel, index, signature[source]))
                break

    cases = []
    for row, source, rel, index, signature in candidates:
        world = worlds[row]
        truth = world.labels[phase]
        tick = last[row * world.n + world.target]
        source_tick = last[row * world.n + source]
        if not source_tick < tick < world.query_times[phase]:
            raise ValueError("The last target update must see the final source state")
        matrix = matrices[rel]
        vector = states[source_tick][row * world.n + source]
        original = messages[tick][index]
        torch.testing.assert_close(vector @ matrix, original, atol=2e-6, rtol=1e-5)
        norm = original.norm()
        if norm < 1e-6:
            continue
        references = {}
        for donor_row, donor_node, label in donors[signature]:
            if donor_row == row:
                continue
            donor_world = worlds[donor_row]
            donor_tick = donor_world.query_times[phase] - 1
            donor = states[donor_tick][donor_row * donor_world.n + donor_node] @ matrix
            if donor.norm() < 1e-6:
                continue
            name = "same_class" if label == truth[source] else "different_class"
            rank = (float((donor.norm() - norm).abs()), donor_row, donor_node)
            if name not in references or rank < references[name][0]:
                references[name] = (rank, normalize(donor, norm), [donor_world.uid, donor_node, label])
        if set(references) != {"same_class", "different_class"}:
            continue
        same = references["same_class"][1]
        random = random_control(original, same, generator)
        torch.testing.assert_close(random.norm(), norm, atol=2e-6, rtol=1e-5)
        torch.testing.assert_close((random - original).norm(), (same - original).norm(), atol=2e-5, rtol=1e-5)
        interventions = {"original": original, "same_class": same, "random_direction": random,
                         "different_class": references["different_class"][1]}
        cases.append((row, tick, index, interventions, {
            "uid": world.uid, "phase": phase, "source": source, "target": world.target,
            "relation": rel, "source_class": truth[source], "tick": tick,
            "truth": truth[world.target], "baseline": int(classes[row, world.target]),
            "references": {name: value[2] for name, value in references.items()},
        }))
    return len(candidates), cases


def evaluate(model, worlds, phase, generator):
    inputs, _, _, _ = collate(worlds, phase)
    baseline = model(inputs)
    output, states, messages = forward(model, inputs, observe=True)
    if not torch.equal(baseline, output):
        raise ValueError("Recording changed logits")
    candidates, cases = select_cases(model, worlds, phase, inputs, output, states, messages, generator)
    unmodified = torch.ones_like(output[..., 0], dtype=torch.bool)
    for row, _, _, _, result in cases:
        unmodified[row, result["target"]] = False
    for name in CONDITIONS:
        edits = defaultdict(list)
        for _, tick, index, values, _ in cases:
            edits[tick].append((index, values[name]))
        changed, _, _ = forward(model, inputs, edits)
        if not torch.equal(output[unmodified], changed[unmodified]):
            raise ValueError("Changed logits outside the intervened targets")
        if name == "original" and not torch.equal(output, changed):
            raise ValueError("Original message control differed")
        for row, _, _, _, result in cases:
            result[name] = int(changed[row, result["target"]].argmax())
    return candidates, [result for _, _, _, _, result in cases]


def tally(rows):
    counts = Counter(total=len(rows), baseline_correct=sum(r["baseline"] == r["truth"] for r in rows))
    for name in CONDITIONS:
        for row in rows:
            before = row["baseline"] == row["truth"]
            after = row[name] == row["truth"]
            counts[name + "_repaired"] += int(after and not before)
            counts[name + "_spoiled"] += int(before and not after)
        counts[name + "_net"] = counts[name + "_repaired"] - counts[name + "_spoiled"]
    return dict(counts)


@torch.no_grad()
def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    torch.set_num_threads(1)
    torch.use_deterministic_algorithms(True)
    manifest_file = PARENT / "manifest.json"
    if digest(manifest_file) != PARENT_HASH:
        raise ValueError("Unexpected parent archive manifest")
    manifest = json.loads(manifest_file.read_text())["files"]
    paths = ["diagnostic/data.json.gz"] + [
        f"diagnostic/checkpoints/relation_all-{seed}-stage{stage}.pt"
        for seed in range(5) for stage in (3, 4)]
    for path in paths:
        if digest(PARENT / path) != manifest[path]:
            raise ValueError("Unexpected parent file: " + path)
    with gzip.open(PARENT / paths[0], "rt") as f:
        groups = {group: [EvidenceWorld(**data) for data in worlds]
                  for group, worlds in json.load(f).items()}
    rows = []
    candidates = 0
    generator = torch.Generator().manual_seed(20261123)
    for seed in range(5):
        for stage in (3, 4):
            model = model_from(PARENT / f"diagnostic/checkpoints/relation_all-{seed}-stage{stage}.pt", seed)
            before = {name: parameter.clone() for name, parameter in model.state_dict().items()}
            for group, worlds in groups.items():
                if group.startswith(f"{stage}/"):
                    for phase in range(3):
                        count, cases = evaluate(model, worlds, phase, generator)
                        candidates += count
                        rows.extend(dict(case, seed=seed, group=group) for case in cases)
            if any(not torch.equal(p, before[k]) for k, p in model.state_dict().items()):
                raise ValueError("Model parameters changed")
            print(f"verified seed={seed} stage={stage}", flush=True)
    with gzip.GzipFile(args.output / "cases.json.gz", "wb", mtime=0) as f:
        f.write(json.dumps(rows, separators=(",", ":")).encode())
    summary = {"parent_manifest": PARENT_HASH, "eligible_before_donor_match": candidates,
               "all": tally(rows), "by_seed": {seed: tally([r for r in rows if r["seed"] == seed])
                                              for seed in range(5)},
               "by_group": {group: tally([r for r in rows if r["group"] == group]) for group in groups},
               "torch": torch.__version__}
    write(args.output / "summary.json", summary)
    print(summary["all"], flush=True)


if __name__ == "__main__":
    main()
