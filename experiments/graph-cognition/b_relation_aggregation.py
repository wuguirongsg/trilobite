"""Factorial intervention on B's value and target aggregation with frozen weights."""

import argparse
from collections import defaultdict
import gzip
import json
import math
from pathlib import Path
from unittest.mock import patch

import torch

from deep_message_trace import PRIOR, PRIOR_HASH, baseline_key, reachable, verified_archive
from diagnostic_run import model_from, node_depths, write
import diagnostic_worlds as tasks
from evidence_worlds import EvidenceWorld, collate
from message_intervention import PARENT, PARENT_HASH, forward, last_updates, normalize, random_control

RULE_SEED = 7310001
DEVELOPMENT_SEED = 9423107
CONDITIONS = ("original", "value", "random_value", "uniform", "value_and_uniform", "key_and_value")


def apply_edits(model, inputs, edits, condition):
    """Change only the receiver's final aggregation, using the actual model code."""
    aggregate = model.core.aggregate
    tick = 0

    def changed(messages, *args):
        nonlocal tick
        cases = edits.get(tick, [])
        tick += 1
        if not cases:
            return aggregate(messages, *args)

        modified = messages
        if condition != "uniform":
            name = ("random" if condition == "random_value" else
                    "original" if condition == "original" else "value")
            edges = [case["edge_index"] for case in cases]
            modified = messages.clone()
            modified[edges] = torch.stack([case[name] for case in cases])

        if condition in ("uniform", "value_and_uniform"):
            ordinary = aggregate(messages, *args)
            unweighted = aggregate(modified, *args[:-1], uniform=True)
            targets = [case["global_target"] for case in cases]
            ordinary[targets] = unweighted[targets]
            return ordinary
        if condition in ("value", "random_value"):
            hook = model.core.key.register_forward_pre_hook(lambda _module, _inputs: (messages,))
            try:
                return aggregate(modified, *args)
            finally:
                hook.remove()
        return aggregate(modified, *args)

    with patch.object(model.core, "aggregate", changed):
        return model(inputs)


def b_weights(model, inputs, states, messages, tick, target, edge_index):
    """Inspect both original attention heads at the intervention point."""
    core = model.core
    hidden = states[tick - 1]
    incoming = inputs["dst"] == target
    query = core.query(torch.cat((hidden[target], inputs["ops"][target]))).reshape(2, 8)
    keys = core.key(messages[tick][incoming]).reshape(-1, 2, 8)
    bias = torch.cat((core.relation_bias, torch.stack(list(model.new_bias))))
    relation = inputs["rel"][incoming]
    logits = (query * keys).sum(dim=2) / math.sqrt(8) + bias[relation]
    local_index = int(incoming[:edge_index].sum())
    return logits.softmax(0)[local_index].tolist()


def select_cases(model, worlds, phase, inputs, output, states, messages, tables, rng):
    predictions = output.argmax(-1)
    last = last_updates(inputs)
    donor_bank = defaultdict(list)
    possible = []
    offset = 0
    for row, world in enumerate(worlds):
        depth = node_depths(world)
        outgoing = defaultdict(list)
        fan_in = defaultdict(int)
        novel = {}
        for index, (source, target, relation) in enumerate(world.edges, offset):
            outgoing[source].append((source, target, relation, index))
            fan_in[target] += 1
            if relation >= 2:
                novel[relation] = (source, target, index)
        offset += len(world.edges)
        affected = set().union(*(reachable(target, outgoing) for _, target, _ in novel.values()))
        truth = world.labels[phase]
        signature = {n: (depth[n], world.ops[n], fan_in[n]) for n in depth}
        for node in depth:
            if node not in affected and depth[node] and predictions[row, node] == truth[node]:
                state = states[world.query_times[phase] - 1][row * world.n + node]
                donor_bank[(*signature[node], truth[node])].append((row, node, state))

        source, target, index = novel[3]
        if target == world.target and predictions[row, source] == truth[source]:
            possible.append((row, source, target, index, signature[source], fan_in[target]))

    edits = defaultdict(list)
    refs = []
    for row, source, target, index, signature, degree in possible:
        world = worlds[row]
        truth = world.labels[phase]
        global_target = row * world.n + target
        tick = last[global_target]
        source_tick = last[row * world.n + source]
        if not source_tick < tick < world.query_times[phase]:
            raise ValueError("B must carry the final source update at the target update")
        original = messages[tick][index]
        torch.testing.assert_close(
            states[source_tick][row * world.n + source] @ model.new_relations[1],
            original, atol=2e-6, rtol=1e-5,
        )
        norm = original.norm()
        if norm < 1e-6:
            continue
        transformed = tables[3][truth[source]]
        donors = []
        for donor_row, node, state in donor_bank[(*signature, transformed)]:
            if row != donor_row:
                message = state @ model.core.relations[0]
                if message.norm() >= 1e-6:
                    donors.append((float((message.norm() - norm).abs()), donor_row, node, message))
        if not donors:
            continue

        _, donor_row, node, message = min(donors, key=lambda donor: donor[:3])
        value = normalize(message, norm)
        random_value = random_control(original, value, rng)
        torch.testing.assert_close(value.norm(), norm, atol=2e-6, rtol=1e-5)
        torch.testing.assert_close(random_value.norm(), norm, atol=2e-6, rtol=1e-5)
        torch.testing.assert_close((random_value - original).norm(), (value - original).norm(),
                                   atol=2e-5, rtol=1e-5)
        edits[tick].append({"global_target": global_target, "edge_index": index,
                            "original": original, "value": value, "random": random_value})
        alternate = {**tables, 3: tables[0]}
        reference = tasks.reference(world, world.query_times[phase], alternate)
        refs.append((row, target, {
            "uid": world.uid, "phase": phase, "source": source, "target": target, "tick": tick,
            "source_class": truth[source], "b_transformed_class": transformed,
            "b_sensitive": reference[target] != truth[target], "incoming_degree": degree,
            "b_attention": b_weights(model, inputs, states, messages, tick, global_target, index),
            "donor": [worlds[donor_row].uid, node],
            "baseline": int(predictions[row, target]), "truth": truth[target],
        }))
    return len(possible), edits, refs


def evaluate(model, worlds, phase, tables, rng):
    inputs, _, _, _ = collate(worlds, phase)
    baseline = model(inputs)
    traced, states, messages = forward(model, inputs, observe=True)
    if not torch.equal(traced, baseline):
        raise ValueError("Observing affected the original logits")
    count, edits, refs = select_cases(model, worlds, phase, inputs, baseline, states, messages, tables, rng)
    unchanged = torch.ones_like(baseline[..., 0], dtype=torch.bool)
    for row, target, _ in refs:
        if any(src == target for src, _, _ in worlds[row].edges):
            raise ValueError("Expected terminal target with no outgoing edges")
        unchanged[row, target] = False
    for condition in CONDITIONS:
        output = apply_edits(model, inputs, edits, condition)
        if not torch.equal(output[unchanged], baseline[unchanged]):
            raise ValueError("Intervention changed unrelated logits")
        if condition == "original" and not torch.equal(output, baseline):
            raise ValueError("Original-value replacement did not reproduce logits")
        for row, target, record in refs:
            record[condition] = int(output[row, target].argmax())
    return count, [record for _, _, record in refs]


def tally(rows):
    result = {"matched": len(rows), "baseline_errors": sum(r["baseline"] != r["truth"] for r in rows)}
    for method in CONDITIONS:
        repaired = sum(r["baseline"] != r["truth"] and r[method] == r["truth"] for r in rows)
        spoiled = sum(r["baseline"] == r["truth"] and r[method] != r["truth"] for r in rows)
        result[method] = {"repaired": repaired, "spoiled": spoiled, "net": repaired - spoiled}
    return result


@torch.no_grad()
def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    output = parser.parse_args().output
    output.mkdir(parents=True, exist_ok=False)
    torch.set_num_threads(1)
    torch.use_deterministic_algorithms(True)

    model_files = {(seed, stage): f"diagnostic/checkpoints/relation_all-{seed}-stage{stage}.pt"
                   for seed in range(5) for stage in (3, 4)}
    data_file = "diagnostic/data.json.gz"
    prediction_file = "diagnostic/predictions.json.gz"
    verified_archive(PARENT, PARENT_HASH, [data_file, prediction_file, *model_files.values()])
    verified_archive(PRIOR, PRIOR_HASH, ["cases.json.gz"])
    with gzip.open(PARENT / data_file, "rt") as stream:
        archives = json.load(stream)
    with gzip.open(PARENT / prediction_file, "rt") as stream:
        original = {(r["seed"], r["group"]): r["predictions"] for r in json.load(stream)}
    with gzip.open(PRIOR / "cases.json.gz", "rt") as stream:
        stubborn = {baseline_key(r) for r in json.load(stream)
                    if r["group"].endswith("/A_B/depth4") and r["baseline"] != r["truth"]}

    old_tables, revised = tasks.rules(RULE_SEED)
    tables = {3: old_tables, 4: revised}
    fresh = tasks.split(DEVELOPMENT_SEED, 48, [4], [2, 3], old_tables, "b-aggregation-dev",
                        secondary_tables=revised, pattern="A_B")
    groups = {}
    for stage in (3, 4):
        group = f"{stage}/A_B/depth4"
        groups[stage] = {"archive": [EvidenceWorld(**w) for w in archives[group]],
                         "fresh": [tasks.relabel(w, tables[stage]) for w in fresh]}
        for worlds in groups[stage].values():
            for world in worlds:
                for phase, tick in enumerate(world.query_times):
                    if tasks.reference(world, tick, tables[stage]) != world.labels[phase]:
                        raise ValueError("Two rule solvers disagree")

    rng = torch.Generator().manual_seed(9423151)
    cases = []
    eligible = defaultdict(int)
    for (seed, stage), name in model_files.items():
        model = model_from(PARENT / name, seed)
        state = {key: value.clone() for key, value in model.state_dict().items()}
        group = f"{stage}/A_B/depth4"
        for cohort, worlds in groups[stage].items():
            world_rows = {world.uid: row for row, world in enumerate(worlds)}
            for phase in range(3):
                count, records = evaluate(model, worlds, phase, tables[stage], rng)
                eligible[cohort] += count
                for r in records:
                    if cohort == "archive" and r["baseline"] != original[seed, group][phase][
                        world_rows[r["uid"]]][r["target"]]:
                        raise ValueError("Archived baseline did not match")
                    r.update(seed=seed, group=group, cohort=cohort)
                    cases.append(r)
        if any(not torch.equal(value, state[key]) for key, value in model.state_dict().items()):
            raise ValueError("Frozen weights changed")
        print(f"seed={seed}, stage={stage} verified", flush=True)

    if len({baseline_key(r) for r in cases}) != len(cases) or not cases:
        raise ValueError("Invalid matched query count")
    subset = [r for r in cases if baseline_key(r) in stubborn]
    summary = {
        "eligible": dict(eligible), "prior_errors": len(stubborn), "prior_error_subset": tally(subset),
        "cohorts": {name: tally([r for r in cases if r["cohort"] == name]) for name in eligible},
        "b_sensitive": {name: tally([r for r in cases if r["cohort"] == name and r["b_sensitive"]])
                        for name in eligible},
        "by_seed": {name: {seed: tally([r for r in cases if r["cohort"] == name and r["seed"] == seed])
                           for seed in range(5)} for name in eligible},
        "torch": torch.__version__,
    }
    for name, data in (("cases", cases), ("fresh-worlds", [w.to_dict() for w in fresh])):
        with gzip.GzipFile(output / f"{name}.json.gz", "wb", mtime=0) as stream:
            stream.write(json.dumps(data, separators=(",", ":")).encode())
    write(output / "summary.json", summary)


if __name__ == "__main__":
    main()
