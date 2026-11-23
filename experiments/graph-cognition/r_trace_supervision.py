"""Compare training on changed proof nodes with depth-matched supervision."""

import argparse
from collections import Counter
import json
from pathlib import Path
from random import Random
from statistics import mean

import torch
import torch.nn.functional as F

import diagnostic_worlds as tasks
import retention_worlds as rules
from continual_models import ContinualCircuit
from deep_message_trace import verified_archive
from diagnostic_run import ROOT, digest, node_depths, write
from evidence_worlds import ancestors, collate
from r_allocation import inputs_key, read_gzip, save_gzip
from r_consistency_composition import (
    DIAGNOSTICS, DIAGNOSTICS_HASH, HIDDEN, SINGLES, SOURCES, STEPS, TRAINING,
    as_worlds, config, evaluate, make_eval, pair_batch, signature,
)
from r_retraction_trace import PARENT, PARENT_HASH, cold_world
from retention_run import BASE, load_base

WARM_START = ROOT / "artifacts/r-consistency-composition-v1"
WARM_HASH = "47ac0a20cba37150e48ea1fa2634827d8c5f68c0c27331d2c670af2e57d60cb8"
MODES = ("query", "event_weight", "matched_ancestors", "change_trace")


def proof_nodes(world):
    relevant = ancestors(world)
    prior, withdrawn = world.labels[:2]
    source_states = [{node: state for node, state in world.events[:tick] if node >= 0}
                     for tick in world.query_times[:2]]
    reached = {s for s in world.sources if source_states[0][s] != source_states[1][s]}
    while True:
        downstream = reached | {dst for src, dst, _ in world.edges if src in reached and dst in relevant}
        if downstream == reached:
            break
        reached = downstream
    internal = sorted(relevant - {world.target, *world.sources})
    changed = [node for node in internal if prior[node] != withdrawn[node]]
    if not set(changed) <= reached:
        raise ValueError("Changed oracle labels outside the affected evidence paths")
    return internal, changed


def prepare(output):
    _, tables = config()
    verified_archive(WARM_START, WARM_HASH, ["inputs/data.json.gz"])
    verified_archive(PARENT, PARENT_HASH, ["inputs/metadata.json", "inputs/data.json.gz"])
    verified_archive(DIAGNOSTICS, DIAGNOSTICS_HASH, ["worlds.json.gz"])
    previous = read_gzip(WARM_START / "inputs/data.json.gz")
    historical = [*read_gzip(PARENT / "inputs/data.json.gz").values()]
    for stage in read_gzip(DIAGNOSTICS / "worlds.json.gz").values():
        historical.extend(stage.values())
    for section in ("training", "controls", "evaluation"):
        historical.extend(previous[section].values())
    seen = {inputs_key(world) for batch in historical for world in as_worlds(batch)}
    for batch in previous["training"].values():
        if any({2, 3} <= signature(w) for w in as_worlds(batch)):
            raise ValueError("AB co-occurrence entered training")

    evaluation, masks, coverage = {}, {}, {}
    groups = (
        ("AB", [2, 3], "A_B", 96), ("BA", [3, 2], "A_B", 96),
        ("A2", [2], "old_A", 64), ("B", [3], "old_B", 64), ("C", [4], None, 64),
    )
    for i, (name, relations, pattern, size) in enumerate(groups):
        if pattern:
            worlds = tasks.split(9565201 + i, size, [4], relations, tables, "trace/" + name, pattern=pattern)
        else:
            worlds = rules.split(9565201 + i, size, [4], relations, tables, "trace/" + name)
        masks[name] = []
        for world in worlds:
            key = inputs_key(world)
            if key in seen:
                raise ValueError("Evaluation input overlaps a previous input")
            seen.add(key)
            row = []
            for phase, tick in enumerate(world.query_times):
                truth = world.labels[phase]
                if truth != rules.oracle(world, tick, tables) or truth != rules.reference(world, tick, tables):
                    raise ValueError("Rule solvers disagree")
                cold_world(world, phase, tables)
                row.append(all(rules.oracle(world, tick, {**tables, rel: tables[0]})[world.target]
                               != truth[world.target] for rel in relations))
            masks[name].append(row)
        changed = sum(w.labels[0][w.target] != w.labels[1][w.target] for w in worlds)
        joint = sum(row[0] for row in masks[name])
        if name in HIDDEN and (changed < 16 or joint < 24):
            raise ValueError(f"Inadequate coverage in {name}: {changed}, {joint}")
        coverage[name] = {"graphs": len(worlds), "changed_withdrawals": changed, "joint_initial": joint}
        evaluation[name] = [w.to_dict() for w in worlds]

    output.mkdir(parents=True, exist_ok=False)
    data = output / "data.json.gz"
    save_gzip(data, {"training": previous["training"], "evaluation": evaluation, "joint_masks": masks})
    sources = (*SOURCES, "r_trace_supervision.py", "diagnostic_run.py", "deep_message_trace.py")
    write(output / "metadata.json", {
        "data_sha256": digest(data), "sources": {name: digest(ROOT / name) for name in sources},
        "torch": torch.__version__, "coverage": coverage, "steps": STEPS, "warm_start": WARM_HASH,
        "primary_gate": {"BA_withdraw_mean": .80, "BA_withdraw_min": .70,
                         "mean_gain_vs_query": .03, "positive_seeds": 4},
    })
    print(json.dumps(coverage), flush=True)


def schedule(training, tables, seed):
    rng = Random(9565311 + seed)
    matching = Random(9565359 + seed)
    batches, visits = [], []
    for step in range(STEPS):
        phase = step % 3
        worlds = [w for group in (*SINGLES, *TRAINING)
                  for w in rng.sample(training[group], 4 if group in SINGLES else 3)]
        inputs, labels, target = pair_batch(worlds, phase, tables)
        event_weights = torch.tensor([
            2.0 if phase == 1 and w.labels[0][w.target] != w.labels[1][w.target] else 1.0
            for w in worlds
        ] * 2)
        selected = {mode: [[], [], []] for mode in MODES[2:]}
        overlap = 0
        if phase == 1:
            for i, world in enumerate(worlds):
                internal, changed = proof_nodes(world)
                depths = node_depths(world)
                control = []
                for depth, count in sorted(Counter(depths[n] for n in changed).items()):
                    control.extend(matching.sample([n for n in internal if depths[n] == depth], count))
                overlap += len(set(control).intersection(changed))
                for mode, nodes in zip(MODES[2:], (control, changed), strict=True):
                    rows, positions, truth = selected[mode]
                    for row in (i, i + len(worlds)):
                        rows.extend([row] * len(nodes))
                        positions.extend(nodes)
                        truth.extend(world.labels[phase][node] for node in nodes)
        count = len(selected["change_trace"][0])
        if count != len(selected["matched_ancestors"][0]):
            raise ValueError("Intermediate supervision budgets differ")
        aux = {mode: tuple(torch.tensor(v, dtype=torch.long) for v in data) for mode, data in selected.items()}
        batches.append((inputs, labels, target, event_weights, aux))
        visits.append({"phase": phase, "uids": [w.uid for w in worlds], "aux_labels": count,
                       "overlap_labels": 2 * overlap, "weighted_queries": int((event_weights > 1).sum())})
    if sum(v["overlap_labels"] for v in visits) >= sum(v["aux_labels"] for v in visits):
        raise ValueError("Ordinary and changed-node supervision do not differ")
    return batches, visits


def fit(model, batches, mode, lr):
    core = {name: value.clone() for name, value in model.core.state_dict().items()}
    model.configure("replay", 2)
    for parameter in model.core.parameters():
        parameter.requires_grad_(False)
    parameters = [p for p in model.parameters() if p.requires_grad]
    if sum(p.numel() for p in parameters) != 774:
        raise ValueError("Expected only the three new relation slots to train")
    optimizer = torch.optim.Adam(parameters, lr=lr)
    history = []
    for inputs, labels, target, weights, aux in batches:
        model.zero_grad(set_to_none=True)
        logits = model(inputs)
        scores = F.cross_entropy(logits[torch.arange(len(labels)), target], labels, reduction="none")
        loss = scores.mean() if mode == "query" else (scores * weights).sum() / weights.sum()
        auxiliary = None
        if mode in aux:
            rows, nodes, truth = aux[mode]
            if len(truth):
                auxiliary = F.cross_entropy(logits[rows, nodes], truth)
                loss = loss + .5 * auxiliary
        loss.backward()
        torch.nn.utils.clip_grad_norm_(parameters, 1, error_if_nonfinite=True)
        optimizer.step()
        history.append({"loss": float(loss.detach()), "aux": None if auxiliary is None else float(auxiliary.detach())})
    if any(not torch.equal(value, core[name]) for name, value in model.core.state_dict().items()):
        raise ValueError("Frozen J7 state changed")
    return history


def run(inputs, output, order, seed):
    cfg, tables = config()
    metadata = json.loads((inputs / "metadata.json").read_text())
    if digest(inputs / "data.json.gz") != metadata["data_sha256"] or any(
        digest(ROOT / file) != expected for file, expected in metadata["sources"].items()
    ):
        raise ValueError("Prepared protocol or data changed")
    start = f"workers/{order}-{seed}/composition.pt"
    verified_archive(WARM_START, WARM_HASH, [start])
    initial = torch.load(WARM_START / start, weights_only=True)
    data = read_gzip(inputs / "data.json.gz")
    training = {group: as_worlds(rows) for group, rows in data["training"].items()}
    evaluations = {group: as_worlds(rows) for group, rows in data["evaluation"].items()}
    batches, visits = schedule(training, tables, seed)
    cached = {group: make_eval(worlds, cfg, tables) for group, worlds in evaluations.items()}
    j7 = collate(as_worlds(read_gzip(BASE / "data.json.gz")["combined"][:48]), 2)[0]

    def reset():
        model = ContinualCircuit(load_base(cfg, seed), seed)
        model.load_state_dict(initial)
        return model

    def score_model(model):
        return {group: evaluate(model, worlds, cached[group], data["joint_masks"][group])
                for group, worlds in evaluations.items()}

    output.mkdir(parents=True, exist_ok=False)
    with torch.no_grad():
        reference = reset()(j7)
    results = {}
    for mode in (*MODES, "frozen"):
        model = reset()
        history = None if mode == "frozen" else fit(model, batches, mode, cfg["learning_rate"])
        with torch.no_grad():
            if not torch.equal(reference, model(j7)):
                raise ValueError("J7 logits changed on graphs without new relations")
        metrics = score_model(model)
        path = output / (mode + ".pt")
        torch.save(model.clone_state(), path)
        replay = reset()
        replay.load_state_dict(torch.load(path, weights_only=True))
        if score_model(replay) != metrics:
            raise ValueError("Serialized model did not replay")
        results[mode] = {"metrics": metrics, "curve": history}
        print(f"{order}/{seed}/{mode} replayed", flush=True)
    save_gzip(output / "results.json.gz", {"order": order, "seed": seed, "visits": visits, "results": results})


def summarize(workers, output):
    cfg, _ = config()
    summary = {}
    fields = {"six": "six_correct", "withdraw": "withdraw_changed_accuracy",
              "restore": "restore_accuracy", "joint": "joint_sensitive_accuracy"}
    schedules = {}
    for order in cfg["orders"]:
        rows = [read_gzip(workers / f"{order}-{seed}" / "results.json.gz") for seed in cfg["seeds"]]
        for row, seed in zip(rows, cfg["seeds"], strict=True):
            if (row["order"], row["seed"]) != (order, seed):
                raise ValueError("Run identity differs")
            visits = row["visits"]
            if len(visits) != STEPS or visits != schedules.setdefault(seed, visits):
                raise ValueError("Paired schedule differs")
            for mode in MODES:
                if len(row["results"][mode]["curve"]) != STEPS:
                    raise ValueError("Unequal optimization budgets")
        metrics = {}
        for mode in (*MODES, "frozen"):
            metrics[mode] = {}
            for group in (*HIDDEN, *SINGLES):
                values = [r["results"][mode]["metrics"][group] for r in rows]
                scores = {key: [v[field] for v in values] for key, field in fields.items()}
                scores["f1"] = [v["target"]["f1"] for v in values]
                metrics[mode][group] = {key: {"per_seed": seq, "mean": mean(seq), "min": min(seq)}
                                        for key, seq in scores.items()}
        trace = metrics["change_trace"]["BA"]["withdraw"]
        effects = {}
        for baseline in ("query", "event_weight", "matched_ancestors"):
            other = metrics[baseline]["BA"]["withdraw"]["per_seed"]
            gain = [a - b for a, b in zip(trace["per_seed"], other, strict=True)]
            effects[baseline] = {"per_seed": gain, "mean": mean(gain), "positive": sum(v > 0 for v in gain)}
        query = effects["query"]
        summary[order] = {
            "metrics": metrics, "trace_BA_withdraw_deltas": effects,
            "primary_gate_passes": trace["mean"] >= .80 and trace["min"] >= .70
            and query["mean"] >= .03 and query["positive"] >= 4,
        }
    counts = {key: sum(v[key] for schedule in schedules.values() for v in schedule)
              for key in ("aux_labels", "overlap_labels", "weighted_queries")}
    write(output, {"orders": summary, "one_order_training_label_counts": counts})


def main():
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="action", required=True)
    prep = commands.add_parser("prepare")
    prep.add_argument("--output", type=Path, required=True)
    worker = commands.add_parser("run")
    worker.add_argument("--inputs", type=Path, required=True)
    worker.add_argument("--output", type=Path, required=True)
    worker.add_argument("--order", choices=("B_first", "B_last"), required=True)
    worker.add_argument("--seed", type=int, choices=range(5), required=True)
    aggregate = commands.add_parser("summarize")
    aggregate.add_argument("--workers", type=Path, required=True)
    aggregate.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    torch.set_num_threads(1)
    torch.use_deterministic_algorithms(True)
    if args.action == "prepare":
        prepare(args.output)
    elif args.action == "run":
        run(args.inputs, args.output, args.order, args.seed)
    else:
        summarize(args.workers, args.output)


if __name__ == "__main__":
    main()
