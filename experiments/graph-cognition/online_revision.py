"""Equal-budget handling of notified rule changes in online graph inference."""

import argparse
from copy import deepcopy
import json
from pathlib import Path
from statistics import mean

import torch
import torch.nn.functional as F

import diagnostic_worlds as tasks
import retention_worlds as rules
from continual_models import ContinualCircuit
from evidence_worlds import collate
from online_feedback import (
    BLOCK, EXAMPLES, FEEDBACK_LAG, GROUPS, ROOT, WARM_HASH, WARM_START, as_worlds,
    audit_journal, config, digest, evaluate, inputs_key, model_digest, prepare_era,
    read_gzip, save_gzip, signature, verified_archive, write,
)
from retention_run import BASE, load_base

PARENT = ROOT / "artifacts/online-feedback-v1"
PARENT_HASH = "35d42a59e0d268dcd256b9d9ab316555730e4fde11e0aafb936cf7dfd2c223d9"
RULES = ((0, 3, 3, 2), (0, 2, 1, 1))
MODES = ("carry", "reset_optimizer", "new_branch")
B_KEYS = ("new_relations.1", "new_bias.1")
EARLY = (8, 16, 24, 32)
CHECKPOINTS = (0, *EARLY, 48, 72, 96)


def prepare(output):
    _, tables = config()
    verified_archive(PARENT, PARENT_HASH, ["inputs/data.json.gz", "inputs/metadata.json"])
    verified_archive(WARM_START, WARM_HASH, ["inputs/data.json.gz"])
    parent = read_gzip(PARENT / "inputs/data.json.gz")
    warm = read_gzip(WARM_START / "inputs/data.json.gz")
    historical = [rows for block in parent for rows in (block["feedback"], *block["holdout"].values())]
    historical.extend(rows for key in ("training", "controls", "evaluation") for rows in warm[key].values())
    seen = {inputs_key(w) for rows in historical for w in as_worlds(rows)}
    data, counts = [], []
    for era, table in enumerate(RULES):
        prior = tables
        tables = {**prior, 3: table}
        feedback = tasks.split(9784301 + era, EXAMPLES, [2, 3], [3], tables,
                               f"revision/{era}/feedback", contrast=prior, pattern="old_B")
        groups = {"feedback": feedback}
        for i, name in enumerate(GROUPS):
            predicates = [2, 3] if name == "AB" else [3, 2]
            groups[name] = tasks.split(9784401 + 2 * era + i, 64, [4], predicates, tables,
                                       f"revision/{era}/{name}", contrast={**prior, 2: prior[0]}, pattern="A_B")
        coverage = {}
        for name, worlds in groups.items():
            changed, withdrawals = 0, 0
            for world in worlds:
                key = inputs_key(world)
                if key in seen or signature(world) != ({3} if name == "feedback" else {2, 3}):
                    raise ValueError("Overlapping graph or invalid held-out relation")
                seen.add(key)
                for phase, tick in enumerate(world.query_times):
                    expected = world.labels[phase]
                    if expected != rules.reference(world, tick, tables) or expected != rules.oracle(world, tick, tables):
                        raise ValueError("Rule solvers disagree")
                    changed += expected[world.target] != rules.reference(world, tick, prior)[world.target]
                withdrawals += world.labels[0][world.target] != world.labels[1][world.target]
            if name != "feedback" and (withdrawals < 10 or changed < 48):
                raise ValueError(f"Low coverage for {name}: {changed}, {withdrawals}")
            coverage[name] = {"changed_rule_queries": changed, "changed_withdrawals": withdrawals}
        data.append({"previous_b": prior[3], "feedback": [w.to_dict() for w in feedback],
                     "holdout": {key: [w.to_dict() for w in groups[key]] for key in GROUPS}})
        counts.append(coverage)
    output.mkdir(parents=True)
    save_gzip(output / "data.json.gz", data)
    sources = {*json.loads((PARENT / "inputs/metadata.json").read_text())["sources"],
               "online_revision.py", "deep_message_trace.py", "diagnostic_run.py"}
    write(output / "metadata.json", {
        "data_sha256": digest(output / "data.json.gz"), "sources": {name: digest(ROOT / name) for name in sorted(sources)},
        "rules": RULES, "coverage": counts, "torch": torch.__version__,
        "early_gain_pp": 3, "early_positive_seeds": 4, "allowed_final_drop_pp": 2,
        "withdraw_mean": .80, "withdraw_min": .70,
    })
    print(json.dumps(counts), flush=True)


def learn_era(model, optimizer, prepared, era, journal):
    examples, labels, held = prepared
    snapshots = {0: evaluate(model, held)}
    receipts = {}
    version = era * EXAMPLES
    for tick in range(len(examples) + FEEDBACK_LAG):
        if tick < len(examples):
            uid, phase, _, inputs, target = examples[tick]
            with torch.no_grad():
                value = int(model(inputs)[0, target].argmax())
            journal.write(json.dumps({"kind": "prediction", "era": era, "tick": tick, "uid": uid,
                                      "phase": phase, "value": value, "version": version}) + "\n")
            journal.flush()
        i = tick - FEEDBACK_LAG
        if i < 0:
            continue
        journal.write(json.dumps({"kind": "feedback", "era": era, "tick": tick,
                                  "uid": examples[i][0], "value": labels[i]}) + "\n")
        receipts[examples[i][0]] = labels[i]
        received = i + 1
        if received % BLOCK == 0:
            for index in range(received - BLOCK, received):
                uid, _, _, observed, position = examples[index]
                optimizer.zero_grad(set_to_none=True)
                F.cross_entropy(model(observed)[:, position], torch.tensor([labels[index]])).backward()
                torch.nn.utils.clip_grad_norm_(optimizer.param_groups[0]["params"], 1, error_if_nonfinite=True)
                optimizer.step()
                version += 1
                journal.write(json.dumps({"kind": "update", "era": era, "tick": tick, "uid": uid,
                                          "version": version}) + "\n")
        if received in CHECKPOINTS:
            snapshots[received] = evaluate(model, held)
    for uid, *_ in examples[:8]:
        journal.write(json.dumps({"kind": "recall", "era": era, "uid": uid,
                                  "value": receipts[uid], "version": version}) + "\n")
    if version != (era + 1) * EXAMPLES:
        raise ValueError("Unequal optimization budget")
    return snapshots


def run(inputs, output, order, seed):
    cfg, tables = config()
    meta = json.loads((inputs / "metadata.json").read_text())
    if digest(inputs / "data.json.gz") != meta["data_sha256"] or any(
            digest(ROOT / name) != expected for name, expected in meta["sources"].items()):
        raise ValueError("Frozen input or source changed")
    prior = f"workers/{order}-{seed}/composition.pt"
    verified_archive(WARM_START, WARM_HASH, [prior])
    initial = torch.load(WARM_START / prior, weights_only=True)
    prepared = [prepare_era(raw, cfg, tables) for raw in read_gzip(inputs / "data.json.gz")]
    model = ContinualCircuit(load_base(cfg, seed), seed)
    model.load_state_dict(initial)
    model.configure("modular", 3)
    params = [p for p in model.parameters() if p.requires_grad]
    if sum(p.numel() for p in params) != 258:
        raise ValueError("Expected only B to learn")
    ol = read_gzip(WARM_START / "inputs/data.json.gz")["evaluation"]
    j7 = as_worlds(read_gzip(BASE / "data.json.gz")["combined"][:48])
    protected = [collate(j7, 2)[0], *(collate(as_worlds(ol[g]), p)[0]
                 for g in ("A2", "C") for p in range(3))]
    with torch.no_grad():
        old_logits = [model(x) for x in protected]
    optimizer = torch.optim.Adam(params, lr=.003)
    output.mkdir(parents=True)
    common = output / "before-revision.jsonl"
    with common.open("x") as stream:
        before = learn_era(model, optimizer, prepared[0], 0, stream)
    version_one = model.clone_state()
    optim_one = deepcopy(optimizer.state_dict())
    first_hash = model_digest(model)
    torch.save(version_one, output / "version-one.pt")
    receipt = common.read_bytes()
    results = {}
    for mode in MODES:
        model.load_state_dict(version_one)
        optimizer = torch.optim.Adam(params, lr=.003)
        if mode == "carry":
            optimizer.load_state_dict(deepcopy(optim_one))
        if mode == "new_branch":
            with torch.no_grad():
                for key in B_KEYS:
                    model.state_dict()[key].copy_(initial[key])
        checkpoint = model_digest(model)
        path = output / f"{mode}.jsonl"
        path.write_bytes(receipt)
        with path.open("a") as stream:
            after = learn_era(model, optimizer, prepared[1], 1, stream)
        with torch.no_grad():
            if any(not torch.equal(v, model(x)) for v, x in zip(old_logits, protected, strict=True)):
                raise ValueError("Old relations changed")
        final_hash = model_digest(model)
        torch.save(model.clone_state(), output / f"{mode}.pt")
        right, totals = audit_journal(path, "delayed", prepared)
        results[mode] = {"after": after, "start": checkpoint, "end": final_hash, "stream_correct": right,
                         "counts": totals}
        print(f"{order}/{seed}/{mode} complete", flush=True)
    model.load_state_dict(torch.load(output / "version-one.pt", weights_only=True))
    if (model_digest(model) != first_hash or
            evaluate(model, prepared[0][2]) != before[96]):
        raise ValueError("Old rule version could not be restored")
    save_gzip(output / "results.json.gz", {"order": order, "seed": seed, "before": before,
                                          "first": first_hash, "modes": results})


def summarize(workers, output):
    cfg, _ = config()
    rows_by_order, gates = {}, {}
    for order in cfg["orders"]:
        rows = [read_gzip(workers / f"{order}-{seed}" / "results.json.gz") for seed in cfg["seeds"]]
        rows_by_order[order], gates[order] = rows, {}
        for arm in MODES:
            def measure(mode, t, metric, groups=GROUPS):
                return [mean(r["modes"][mode]["after"][str(t)][g][metric] for g in groups) for r in rows]

            early = [measure(arm, t, "six_correct") for t in EARLY]
            reference = [measure("carry", t, "six_correct") for t in EARLY]
            early_deltas = [mean(a[i] - b[i] for a, b in zip(early, reference, strict=True))
                            for i in range(len(rows))]
            final_deltas = [a - b for a, b in zip(measure(arm, 96, "six_correct"),
                                                 measure("carry", 96, "six_correct"), strict=True)]
            withdraw = measure(arm, 96, "withdraw_changed_accuracy", ("BA",))
            gates[order][arm] = {
                "early_six_deltas": early_deltas, "final_six_deltas": final_deltas, "BA_withdraw": withdraw,
                "early_pass": mean(early_deltas) >= .03 and sum(d > 0 for d in early_deltas) >= 4,
                "final_hold": min(final_deltas) >= -.02,
                "BA_withdraw_pass": mean(withdraw) >= .80 and min(withdraw) >= .70,
            }
    write(output, {"orders": rows_by_order, "gates": gates})


def main():
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("prepare").add_argument("--output", required=True, type=Path)
    worker = commands.add_parser("run")
    worker.add_argument("--output", required=True, type=Path)
    worker.add_argument("--inputs", required=True, type=Path)
    worker.add_argument("--order", required=True, choices=("B_first", "B_last"))
    worker.add_argument("--seed", required=True, type=int, choices=range(5))
    aggregate = commands.add_parser("summarize")
    aggregate.add_argument("--output", required=True, type=Path)
    aggregate.add_argument("--workers", required=True, type=Path)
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
