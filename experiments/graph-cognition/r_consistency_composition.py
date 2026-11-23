"""Hold out both AB orders while testing history consistency and composition practice."""

import argparse
from dataclasses import replace
from itertools import product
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
from diagnostic_run import ROOT, digest, write
from evidence_run import score
from evidence_worlds import EvidenceWorld, cache, collate
from r_allocation import inputs_key, read_gzip, save_gzip
from r_retraction_trace import PARENT, PARENT_HASH, cold_world
from retention_run import BASE, load_base

DIAGNOSTICS = ROOT / "artifacts/r-retraction-v1"
DIAGNOSTICS_HASH = "5c1ce0047a49ba1b37b9084c9d484559514c2802375a7096984801f3dd9c0546"
MODES = {"query": (False, False), "consistency": (True, False),
         "composition": (False, True), "both": (True, True)}
STEPS = 48
TRAINING = ("AC", "CA", "BC", "CB")
HIDDEN = ("AB", "BA")
SINGLES = ("A2", "B", "C")
SOURCES = ("r_consistency_composition.py", "r_retraction_trace.py", "attention_models.py",
           "evidence_worlds.py", "evidence_run.py", "retention_worlds.py", "diagnostic_worlds.py",
           "r_allocation.py", "retention_run.py", "continual_models.py")


def config():
    cfg = json.loads((PARENT / "inputs/metadata.json").read_text())["config"]
    tables = {int(key): tuple(value) for key, value in cfg["rule_family"].items()}
    tables[2] = tuple(cfg["revision_A"])
    return cfg, tables


def neutralize(world, keep, tables):
    edges = [[src, dst, relation if relation < 2 or relation == keep else 0]
             for src, dst, relation in world.edges]
    return rules.relabel(replace(world, edges=edges), tables)


def signature(world):
    return {rel for _, _, rel in world.edges if rel >= 2}


def as_worlds(raw):
    return [EvidenceWorld(**row) for row in raw]


def prepare(output):
    _, tables = config()
    verified_archive(PARENT, PARENT_HASH, ["inputs/metadata.json", "inputs/data.json.gz"])
    verified_archive(DIAGNOSTICS, DIAGNOSTICS_HASH, ["worlds.json.gz"])
    historical = read_gzip(PARENT / "inputs/data.json.gz")
    previously_seen = {inputs_key(EvidenceWorld(**w)) for batch in historical.values() for w in batch}
    previously_seen.update(inputs_key(EvidenceWorld(**w)) for stage in
                           read_gzip(DIAGNOSTICS / "worlds.json.gz").values() for batch in stage.values()
                           for w in batch)
    training = {name: as_worlds(historical["train/" + name][:48]) for name in SINGLES}
    controls = {}
    slot = {"A": 2, "B": 3, "C": 4}
    for i, name in enumerate(TRAINING):
        relations = [slot[c] for c in name]
        examples = tasks.split(9554101 + i, 48, [4], relations, tables, "mix/" + name, pattern="A_B")
        training[name] = examples
        controls[name] = [neutralize(w, relations[j % 2], tables) for j, w in enumerate(examples)]
        for mixed, control in zip(examples, controls[name], strict=True):
            if signature(mixed) != set(relations) or len(signature(control)) != 1:
                raise ValueError("Invalid paired training relations")
            if (mixed.events, mixed.ops, mixed.query_times, mixed.target) != (
                control.events, control.ops, control.query_times, control.target
            ):
                raise ValueError("Counterfactual training views drifted")
    for values in (*training.values(), *controls.values()):
        for w in values:
            if {2, 3} <= signature(w):
                raise ValueError("AB co-occurrence entered training")
            previously_seen.add(inputs_key(w))

    evaluation, masks, coverage = {}, {}, {}
    for i, (name, relations, pattern, size) in enumerate((
        ("AB", [2, 3], "A_B", 96), ("BA", [3, 2], "A_B", 96),
        ("A2", [2], "old_A", 64), ("B", [3], "old_B", 64), ("C", [4], None, 64),
    )):
        if pattern is None:
            batch = rules.split(9554201 + i, size, [4], relations, tables, "eval/" + name)
        else:
            batch = tasks.split(9554201 + i, size, [4], relations, tables, "eval/" + name, pattern=pattern)
        evaluation[name], masks[name] = batch, []
        for w in batch:
            key = inputs_key(w)
            if key in previously_seen:
                raise ValueError("Evaluation input overlaps previous inputs")
            previously_seen.add(key)
            masks[name].append([
                all(rules.oracle(w, tick, {**tables, edge: tables[0]})[w.target] != w.labels[p][w.target]
                    for edge in relations)
                for p, tick in enumerate(w.query_times)
            ])
        changed = sum(w.labels[0][w.target] != w.labels[1][w.target] for w in batch)
        joint_initial = sum(mask[0] for mask in masks[name])
        if name in HIDDEN and (changed < 16 or joint_initial < 24):
            raise ValueError(f"Inadequate independent diagnostic coverage in {name}: {changed}, {joint_initial}")
        coverage[name] = {"graphs": len(batch), "changed_withdrawals": changed, "joint_initial": joint_initial}
    for section in (training, controls, evaluation):
        for batch in section.values():
            for w in batch:
                for phase, tick in enumerate(w.query_times):
                    if w.labels[phase] != rules.oracle(w, tick, tables) or w.labels[phase] != rules.reference(w, tick, tables):
                        raise ValueError("Rule solvers disagreed")
                    # This also verifies equal truth of the source-only reconstruction.
                    cold_world(w, phase, tables)
    output.mkdir(parents=True, exist_ok=False)
    payload = {k: {g: [w.to_dict() for w in seq] for g, seq in v.items()}
               for k, v in (("training", training), ("controls", controls), ("evaluation", evaluation))}
    save_gzip(output / "data.json.gz", {**payload, "joint_masks": masks})
    write(output / "metadata.json", {"data_sha256": digest(output / "data.json.gz"),
               "sources": {name: digest(ROOT / name) for name in SOURCES},
               "torch": torch.__version__, "coverage": coverage})
    print(json.dumps(coverage), flush=True)


def pair_batch(warm, phase, tables):
    cold = [cold_world(w, phase, tables) for w in warm]
    current = [replace(w, query_times=[w.query_times[phase]] * 3, labels=[w.labels[phase]] * 3) for w in warm]
    inputs, labels, _, targets = collate(current + cold, 0)
    y = labels[torch.arange(len(labels)), targets]
    if not torch.equal(*y.chunk(2)):
        raise ValueError("Equivalent histories disagree on training truth")
    return inputs, y, targets


def paired_schedule(trained, controls, tables, seed):
    rng = Random(9554311 + seed)
    visits, batches = [], {False: [], True: []}
    for step in range(STEPS):
        phase = step % 3
        choices = {name: rng.sample(range(len(trained[name])), 4 if name in SINGLES else 3)
                   for name in (*SINGLES, *TRAINING)}
        visits.append({"phase": phase, "uids": [trained[g][i].uid for g, ids in choices.items() for i in ids]})
        for mixed in (False, True):
            batch = [(trained if mixed or group in SINGLES else controls)[group][i]
                     for group, ids in choices.items() for i in ids]
            batches[mixed].append(pair_batch(batch, phase, tables))
        warm, _, _ = batches[True][-1]
        control, _, _ = batches[False][-1]
        for key in ("events", "lengths", "src", "dst", "ops"):
            if not torch.equal(warm[key], control[key]):
                raise ValueError("Geometric or temporal training matching failed")
    return batches, visits


def fit(model, batches, consistency, lr):
    core = {name: value.clone() for name, value in model.core.state_dict().items()}
    model.configure("replay", 2)
    for p in model.core.parameters():
        p.requires_grad_(False)
    parameters = [p for p in model.parameters() if p.requires_grad]
    if sum(p.numel() for p in parameters) != 774:
        raise ValueError("Expected only the three relation slots to train")
    optimizer = torch.optim.Adam(parameters, lr=lr)
    history = []
    for inputs, labels, selected in batches:
        model.zero_grad(set_to_none=True)
        logits = model(inputs)[torch.arange(len(labels)), selected]
        ce = F.cross_entropy(logits, labels)
        warm, cold = logits.softmax(-1).chunk(2)
        discrepancy = (warm - cold).square().sum(-1).mean()
        loss = ce + int(consistency) * discrepancy
        loss.backward()
        torch.nn.utils.clip_grad_norm_(parameters, 1, error_if_nonfinite=True)
        optimizer.step()
        history.append([float(ce.detach()), float(discrepancy.detach())])
    if any(not torch.equal(value, core[name]) for name, value in model.core.state_dict().items()):
        raise ValueError("Frozen J7 state changed")
    return history


def make_eval(values, cfg, tables):
    cold = []
    for phase in (1, 2):
        variants = [cold_world(w, phase, tables) for w in values]
        cold.append([collate(variants[i:i + cfg["eval_batch_size"]], 0)[0]
                     for i in range(0, len(variants), cfg["eval_batch_size"])])
    return cache(values, cfg["eval_batch_size"]), cold


@torch.no_grad()
def evaluate(model, values, cached, masks):
    ordinary, alternate = cached
    summary = score(model, ordinary, values)
    comparison = []
    for inputs_list in alternate:
        classification = []
        for inputs in inputs_list:
            classification.extend(model(inputs).argmax(-1).tolist())
        comparison.append(classification)
    targets = [[seq[p][w.target] for p in range(3)] for w, seq in zip(values, summary["predictions"], strict=True)]
    cases = [[p[i][w.target] for p in comparison] for i, w in enumerate(values)]
    sensitive = sum(sum(m) for m in masks)
    summary.update(
        joint_sensitive_accuracy=sum(mask[p] and out[p] == w.labels[p][w.target]
                                     for w, mask, out in zip(values, masks, targets, strict=True)
                                     for p in range(3)) / sensitive,
        history_cold_disagreement=mean(a[p] != b[p-1] for a,b in zip(targets,cases,strict=True) for p in (1,2)),
        cold_target=cases,
    )
    return summary


def run(inputs, output, order, seed):
    cfg, tables = config()
    metadata = json.loads((inputs / "metadata.json").read_text())
    if digest(inputs / "data.json.gz") != metadata["data_sha256"] or any(
        digest(ROOT / name) != hash_value for name, hash_value in metadata["sources"].items()
    ):
        raise ValueError("Prepared protocol or data changed")
    start = f"workers/{order}-{seed}/equal-stage4.pt"
    verified_archive(PARENT, PARENT_HASH, [start])
    starting_state = torch.load(PARENT / start, weights_only=True)
    all_data = read_gzip(inputs / "data.json.gz")
    sections = {k: {g: as_worlds(v) for g,v in all_data[k].items()}
                for k in ("training", "controls", "evaluation")}
    batches, visits = paired_schedule(sections["training"], sections["controls"], tables, seed)
    evaluations = sections["evaluation"]
    cached = {g: make_eval(w, cfg, tables) for g,w in evaluations.items()}
    old = read_gzip(BASE / "data.json.gz")
    j7 = collate(as_worlds(old["combined"][:48]), 2)[0]

    def reset():
        model = ContinualCircuit(load_base(cfg, seed), seed)
        model.load_state_dict(starting_state)
        return model

    output.mkdir(parents=True, exist_ok=False)
    runs = {}
    frozen = reset()
    with torch.no_grad():
        reference = frozen(j7)
    datasets = {**MODES, "frozen": (False, False)}
    for mode, (history, mixed) in datasets.items():
        model = reset()
        curve = None if mode == "frozen" else fit(model, batches[mixed], history, cfg["learning_rate"])
        with torch.no_grad():
            if not torch.equal(model(j7), reference):
                raise ValueError("J7 logits changed outside learned relation set")
        results = {name: evaluate(model, w, cached[name], all_data["joint_masks"][name])
                   for name, w in evaluations.items()}
        path = output / (mode + ".pt")
        torch.save(model.clone_state(), path)
        replay = reset()
        replay.load_state_dict(torch.load(path, weights_only=True))
        if any(evaluate(replay,w,cached[name],all_data["joint_masks"][name]) != results[name]
               for name,w in evaluations.items()):
            raise ValueError("Serialized model did not replay")
        runs[mode] = {"results": results, "curve": curve}
        print(f"{order}/{seed}/{mode} replayed", flush=True)
    save_gzip(output / "results.json.gz", {"order": order, "seed": seed, "visits": visits, "models": runs})


def summarize_runs(inputs, root, output):
    cfg, _ = config()
    metadata = json.loads((inputs / "metadata.json").read_text())
    distributions, effects, gates = {}, {}, {}
    fields = {
        "six": lambda e: e["six_correct"],
        "target_f1": lambda e: e["target"]["f1"],
        "joint": lambda e: e["joint_sensitive_accuracy"],
        "withdraw": lambda e: e["withdraw_changed_accuracy"],
        "restore": lambda e: e["restore_accuracy"],
        "disagreement": lambda e: e["history_cold_disagreement"],
    }
    for order in cfg["orders"]:
        rows = [read_gzip(root / f"{order}-{seed}" / "results.json.gz") for seed in cfg["seeds"]]
        if any(row["order"] != order or row["seed"] != seed
               for row, seed in zip(rows, cfg["seeds"], strict=True)):
            raise ValueError("Run identity differs")
        other_order = next(name for name in cfg["orders"] if name != order)
        for row in rows:
            paired = read_gzip(root / f"{other_order}-{row['seed']}" / "results.json.gz")
            if paired["visits"] != row["visits"] or len(row["visits"]) != STEPS:
                raise ValueError("Paired schedule or step count diverged")
            for mode in MODES:
                if len(row["models"][mode]["curve"]) != STEPS:
                    raise ValueError("Unequal optimization steps")
        modes = (*MODES, "frozen")
        order_values = {}
        for mode in modes:
            order_values[mode] = {}
            for group in (*HIDDEN, *SINGLES):
                values = [r["models"][mode]["results"][group] for r in rows]
                order_values[mode][group] = {}
                for name, select in fields.items():
                    scores = [select(e) for e in values]
                    order_values[mode][group][name] = {"per_seed": scores, "mean": mean(scores), "min": min(scores)}
        distributions[order] = order_values

        def difference(first, second):
            differences = [mean(order_values[first][g]["six"]["per_seed"][i] -
                                order_values[second][g]["six"]["per_seed"][i] for g in HIDDEN)
                           for i in range(len(rows))]
            return {"mean": mean(differences), "improved_seeds": sum(d > 0 for d in differences),
                    "per_seed": differences}

        effects[order] = {"consistency_without_composition": difference("consistency", "query"),
                          "consistency_with_composition": difference("both", "composition"),
                          "composition_without_consistency": difference("composition", "query"),
                          "composition_with_consistency": difference("both", "consistency"),
                          **{mode + "_vs_query": difference(mode, "query") for mode in MODES if mode != "query"}}

        gates[order] = {}
        for mode, groups in order_values.items():
            checks = {}
            for group in HIDDEN:
                metrics = groups[group]
                for key, limit in (("six", .70), ("target_f1", .80), ("joint", .75),
                                   ("withdraw", .80), ("restore", .80)):
                    checks[f"{group}/{key}"] = metrics[key]["mean"] >= limit and metrics[key]["min"] >= .70
            for group in SINGLES:
                start = order_values["frozen"][group]["six"]["per_seed"]
                scores = groups[group]["six"]["per_seed"]
                checks[group + "/retained"] = all(a - b <= .05 + 1e-12
                                                   for a,b in zip(start,scores,strict=True))
            gates[order][mode] = {"passes": all(checks.values()), "checks": checks}
    verdict = {
        "diagnostic_gate_passes": {m: all(case[m]["passes"] for case in gates.values()) for m in MODES},
        "gain_against_query": {
            m: all(values[m + "_vs_query"]["mean"] >= .03 and
                   values[m + "_vs_query"]["improved_seeds"] >= 4 for values in effects.values())
            for m in MODES if m != "query"
        },
        "gates": gates,
    }
    output.mkdir(parents=True, exist_ok=False)
    write(output / "result.json", {"coverage": metadata["coverage"], "scores": distributions,
                                  "effects": effects, "verdict": verdict})
    print(json.dumps({k: v for k, v in verdict.items() if k != "gates"}), flush=True)


def main():
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="action", required=True)
    prepare_command = commands.add_parser("prepare")
    prepare_command.add_argument("--output", type=Path, required=True)
    run_command = commands.add_parser("run")
    run_command.add_argument("--inputs", type=Path, required=True)
    run_command.add_argument("--output", type=Path, required=True)
    run_command.add_argument("--order", choices=("B_first", "B_last"), required=True)
    run_command.add_argument("--seed", type=int, choices=range(5), required=True)
    summarize_command = commands.add_parser("summarize")
    summarize_command.add_argument("--inputs", type=Path, required=True)
    summarize_command.add_argument("--workers", type=Path, required=True)
    summarize_command.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    torch.set_num_threads(1)
    torch.use_deterministic_algorithms(True)
    if args.action == "prepare":
        prepare(args.output)
    elif args.action == "run":
        run(args.inputs, args.output, args.order, args.seed)
    else:
        summarize_runs(args.inputs, args.workers, args.output)


if __name__ == "__main__":
    main()
