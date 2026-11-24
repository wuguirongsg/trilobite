"""Prequential comparison of feedback memory, immediate updates and delayed updates."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
from statistics import mean, median
from time import perf_counter_ns

import torch
import torch.nn.functional as F

import diagnostic_worlds as tasks
import retention_worlds as rules
from continual_models import ContinualCircuit
from deep_message_trace import verified_archive
from diagnostic_run import ROOT, digest, write
from evidence_run import score
from evidence_worlds import cache, collate
from r_allocation import inputs_key, read_gzip, save_gzip
from r_consistency_composition import SOURCES, as_worlds, config, signature
from r_trace_supervision import WARM_HASH, WARM_START
from retention_run import BASE, load_base

MODES = ("memory", "immediate", "delayed")
RULE_B = ((0, 2, 3, 1), (0, 3, 2, 1))
EXAMPLES = 96
FEEDBACK_LAG = 2
BLOCK = 8
CHECKPOINTS = (0, 4, 8, 12, 16, 20, 24, 28, 32, 48, 72, 96)
EARLY = CHECKPOINTS[1:9]
GROUPS = ("AB", "BA")


def query_key(world, phase):
    """Fingerprint only the evidence available when making a prediction."""
    values = [world.ops, sorted(world.edges), world.events[:world.query_times[phase]], world.target]
    return sha256(json.dumps(values, separators=(",", ":")).encode()).hexdigest()


def prepare(output):
    _, old = config()
    verified_archive(WARM_START, WARM_HASH, ["inputs/data.json.gz"])
    previous = read_gzip(WARM_START / "inputs/data.json.gz")
    seen = {inputs_key(w) for section in ("training", "controls", "evaluation")
            for values in previous[section].values() for w in as_worlds(values)}
    documents, coverage = [], []
    previous_rules = old
    rule_versions = [{**old, 3: table} for table in RULE_B]
    for era, tables in enumerate(rule_versions):
        inspected = [0, 0]
        train = tasks.split(9684301 + era, EXAMPLES, [2, 3], [3], tables,
                            f"online/era{era}/feed", contrast=previous_rules, pattern="old_B")
        holdout = {}
        contrasts = {**previous_rules, 2: previous_rules[0]}
        for i, group in enumerate(GROUPS):
            relation_order = [2, 3] if group == "AB" else [3, 2]
            holdout[group] = tasks.split(9684401 + i + 2 * era, 64, [4], relation_order, tables,
                                         f"online/era{era}/{group}", contrast=contrasts, pattern="A_B")
        counts = {}
        for group, values in {"feedback": train, **holdout}.items():
            changed = [0, 0, 0]
            withdraw = 0
            for world in values:
                fingerprint = inputs_key(world)
                if fingerprint in seen:
                    raise ValueError("Input was previously used")
                seen.add(fingerprint)
                if signature(world) != ({3} if group == "feedback" else {2, 3}):
                    raise ValueError("Unexpected relations in graph")
                for phase, tick in enumerate(world.query_times):
                    truth = world.labels[phase]
                    if truth != rules.oracle(world, tick, tables) or truth != rules.reference(world, tick, tables):
                        raise ValueError("Rule solvers disagree")
                    changed[phase] += truth[world.target] != rules.reference(world, tick, previous_rules)[world.target]
                withdraw += world.labels[0][world.target] != world.labels[1][world.target]
            if group != "feedback" and (changed[0] < 12 or withdraw < 10):
                raise ValueError(f"Insufficient {group} witnesses: {changed}, {withdraw}")
            counts[group] = {"rule_changed": changed, "withdraw_changed": withdraw}
        for i, world in enumerate(train):
            phase = i % 3
            inspected[world.labels[phase][world.target]
                      != rules.reference(world, world.query_times[phase], previous_rules)[world.target]] += 1
        if min(inspected) < 16:
            raise ValueError(f"Unbalanced feedback about the rule change: {inspected}")
        coverage.append({"groups": counts, "feedback_rule_changed": inspected[1]})
        documents.append({"feedback": [w.to_dict() for w in train],
                          "holdout": {group: [w.to_dict() for w in rows] for group, rows in holdout.items()},
                          "previous_b": previous_rules[3]})
        previous_rules = tables
    output.mkdir(parents=True)
    save_gzip(output / "data.json.gz", documents)
    write(output / "metadata.json", {
        "data_sha256": digest(output / "data.json.gz"), "checkpoint_manifest": WARM_HASH,
        "sources": {name: digest(ROOT / name) for name in (*SOURCES, "r_trace_supervision.py", "online_feedback.py")},
        "rules_b": RULE_B, "feedback_lag_queries": FEEDBACK_LAG, "delayed_block": BLOCK,
        "checkpoints": CHECKPOINTS, "torch": torch.__version__, "coverage": coverage,
        "gates": {"early_vs_delayed_pp": 2, "final_vs_memory_pp": 3, "positive_seeds_per_order": 4,
                  "withdraw_mean": .8, "withdraw_min": .7, "old_regression_limit_pp": 5},
    })
    print(json.dumps(coverage), flush=True)


def prepare_era(raw, config_values, tables):
    train = as_worlds(raw["feedback"])
    examples = []
    for i, world in enumerate(train):
        phase = i % 3
        inputs, _, _, target = collate([world], phase)
        examples.append((world.uid, phase, query_key(world, phase), inputs, int(target[0])))
    held = {}
    for name, rows in raw["holdout"].items():
        worlds = as_worlds(rows)
        prior = {**tables, 3: tuple(raw["previous_b"])}
        changed = [(i, p) for i, w in enumerate(worlds) for p in range(3)
                   if w.labels[p][w.target] != rules.reference(w, w.query_times[p], prior)[w.target]]
        held[name] = (worlds, cache(worlds, config_values["eval_batch_size"]), changed)
    seen = {row[2] for row in examples}
    if len(seen) != len(examples) or any(query_key(w, p) in seen
            for worlds, _, _ in held.values() for w in worlds for p in range(3)):
        raise ValueError("Query identity overlaps feedback")
    labels = [w.labels[i % 3][w.target] for i, w in enumerate(train)]
    return examples, labels, held


def evaluate(model, held):
    metrics = {}
    for name, (worlds, cached, changed) in held.items():
        row = score(model, cached, worlds)
        out = {k: row[k] for k in ("six_correct", "withdraw_changed_accuracy", "restore_accuracy")}
        out["accuracy"] = row["target"]["accuracy"]
        out["changed_rule_accuracy"] = mean(row["predictions"][i][p][worlds[i].target]
                                             == worlds[i].labels[p][worlds[i].target] for i, p in changed)
        metrics[name] = out
    return metrics


def model_digest(model):
    content = b"".join(t.detach().numpy().tobytes() for t in model.state_dict().values())
    return sha256(content).hexdigest()


def simulate(model, mode, prepared, journal):
    # Only B's matrix and two attention biases may learn. Its optimizer persists through revision.
    model.configure("modular", 3)
    params = [p for p in model.parameters() if p.requires_grad]
    if sum(p.numel() for p in params) != 258:
        raise ValueError("Expected exactly one trainable relation slot")
    optimizer = torch.optim.Adam(params, lr=.003)
    protected = {key: tensor.detach().clone() for key, tensor in model.state_dict().items()
                 if key not in {"new_relations.1", "new_bias.1"}}
    ledger = {}
    all_metrics, prediction_times, update_times = [], [], []
    version = 0

    def record(kind, **event):
        journal.write(json.dumps({"kind": kind, **event}, separators=(",", ":")) + "\n")

    for era, (examples, labels, held) in enumerate(prepared):
        pending = []
        probes = {0: evaluate(model, held)}
        for tick in range(len(examples) + FEEDBACK_LAG):
            if tick < len(examples):
                uid, phase, key, inputs, target = examples[tick]
                start = perf_counter_ns()
                with torch.no_grad():
                    prediction = ledger.get(key)
                    if prediction is None:
                        prediction = int(model(inputs)[0, target].argmax())
                prediction_times.append(perf_counter_ns() - start)
                record("prediction", era=era, tick=tick, uid=uid, phase=phase, value=prediction, version=version)
                journal.flush()
            i = tick - FEEDBACK_LAG
            if i < 0:
                continue
            uid, _, key, inputs, target = examples[i]
            if key in ledger:
                raise ValueError("Duplicate feedback receipt")
            truth = labels[i]
            record("feedback", era=era, tick=tick, uid=uid, value=truth)
            ledger[key] = truth
            if mode != "memory":
                pending.append((uid, inputs, target, torch.tensor([truth])))
                if mode == "immediate" or len(pending) == BLOCK:
                    for example_uid, observed, position, label in pending:
                        start = perf_counter_ns()
                        model.zero_grad(set_to_none=True)
                        F.cross_entropy(model(observed)[:, position], label).backward()
                        torch.nn.utils.clip_grad_norm_(params, 1, error_if_nonfinite=True)
                        optimizer.step()
                        update_times.append(perf_counter_ns() - start)
                        version += 1
                        record("update", era=era, tick=tick, uid=example_uid, version=version)
                    pending.clear()
            received = i + 1
            if received in CHECKPOINTS:
                probes[received] = evaluate(model, held)
        if pending or list(probes) != list(CHECKPOINTS):
            raise ValueError("Feedback stream did not drain")
        # Exact-repeat controls deliberately share observations in all three arms.
        for uid, _, key, _, _ in examples[:8]:
            record("recall", era=era, uid=uid, value=ledger[key], version=version)
        all_metrics.append(probes)
    if any(not torch.equal(v, model.state_dict()[key]) for key, v in protected.items()):
        raise ValueError("Non-B weights changed")
    return {"probes": all_metrics, "weights": model_digest(model), "updates": version}, {
        "prediction_median_ms": median(prediction_times) / 1e6,
        "update_median_ms": median(update_times) / 1e6 if update_times else None,
    }


def run(inputs, output, order, seed):
    cfg, tables = config()
    protocol = json.loads((inputs / "metadata.json").read_text())
    if digest(inputs / "data.json.gz") != protocol["data_sha256"] or any(
            digest(ROOT / name) != expected for name, expected in protocol["sources"].items()):
        raise ValueError("Frozen inputs or sources changed")
    checkpoint = f"workers/{order}-{seed}/composition.pt"
    verified_archive(WARM_START, WARM_HASH, [checkpoint])
    state = torch.load(WARM_START / checkpoint, weights_only=True)
    prepared = [prepare_era(raw, cfg, tables) for raw in read_gzip(inputs / "data.json.gz")]
    all_keys = [entry[2] for examples, _, _ in prepared for entry in examples]
    key_set = set(all_keys)
    if len(key_set) != len(all_keys) or any(query_key(w, p) in key_set
            for _, _, held in prepared for worlds, _, _ in held.values() for w in worlds for p in range(3)):
        raise ValueError("A held-out prefix appeared anywhere in the feedback stream")
    old = as_worlds(read_gzip(BASE / "data.json.gz")["combined"][:48])
    prior_training = read_gzip(WARM_START / "inputs/data.json.gz")["evaluation"]
    old_inputs = [collate(old, 2)[0]]
    for group in ("A2", "C"):
        old_inputs.extend(collate(as_worlds(prior_training[group]), p)[0] for p in range(3))
    model = ContinualCircuit(load_base(cfg, seed), seed)
    model.load_state_dict(state)
    with torch.no_grad():
        reference = [model(x) for x in old_inputs]
    output.mkdir(parents=True)
    outcomes, timings = {}, {}
    for mode in MODES:
        model.load_state_dict(state)
        with (output / f"{mode}.jsonl").open("x") as stream:
            outcomes[mode], timings[mode] = simulate(model, mode, prepared, stream)
        with torch.no_grad():
            if any(not torch.equal(v, model(x)) for x, v in zip(old_inputs, reference, strict=True)):
                raise ValueError("Predictions on old relations changed")
        if mode != "memory":
            torch.save(model.clone_state(), output / f"{mode}.pt")
        print(f"{order}/{seed}/{mode} done", flush=True)
    if outcomes["delayed"]["weights"] != outcomes["immediate"]["weights"]:
        raise ValueError("Equal ordered updates must converge to identical final weights")
    save_gzip(output / "results.json.gz", {"order": order, "seed": seed, "outcomes": outcomes})
    write(output / "timing.json", timings)


def audit_journal(path, mode, prepared):
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    by_kind = {kind: [r for r in rows if r["kind"] == kind] for kind in ("prediction", "feedback", "update", "recall")}
    if sum(map(len, by_kind.values())) != len(rows):
        raise ValueError("Unexpected journal entry")
    cursor, version = 0, 0

    def expect(kind, **fields):
        nonlocal cursor
        row = rows[cursor]
        cursor += 1
        if row["kind"] != kind or any(row[k] != v for k, v in fields.items()):
            raise ValueError(f"Bad {kind} receipt in {path}: {row}")
        return row["value"] if "value" in row else None

    right = []
    for era, (examples, labels, _) in enumerate(prepared):
        answers = []
        for tick in range(EXAMPLES + FEEDBACK_LAG):
            if tick < EXAMPLES:
                answers.append(expect("prediction", era=era, tick=tick, uid=examples[tick][0],
                                      phase=examples[tick][1], version=version))
            i = tick - FEEDBACK_LAG
            if i < 0:
                continue
            expect("feedback", era=era, tick=tick, uid=examples[i][0], value=labels[i])
            block = 1 if mode == "immediate" else BLOCK
            if mode != "memory" and (i + 1) % block == 0:
                for j in range(i + 1 - block, i + 1):
                    version += 1
                    expect("update", era=era, tick=tick, uid=examples[j][0], version=version)
        for i in range(8):
            expect("recall", era=era, uid=examples[i][0], value=labels[i], version=version)
        right.append(sum(a == b for a, b in zip(answers, labels, strict=True)))
    if cursor != len(rows):
        raise ValueError("Trailing receipts")
    return right, {key: len(value) for key, value in by_kind.items()}


def summarize(inputs, workers, output):
    cfg, tables = config()
    prepared = [prepare_era(raw, cfg, tables) for raw in read_gzip(inputs / "data.json.gz")]
    paired, counts = {}, {kind: 0 for kind in ("prediction", "feedback", "update", "recall")}
    for order in cfg["orders"]:
        samples = []
        for seed in cfg["seeds"]:
            root = workers / f"{order}-{seed}"
            results = read_gzip(root / "results.json.gz")
            if (results["order"], results["seed"]) != (order, seed):
                raise ValueError("Run identity differs")
            modes = results["outcomes"]
            for era in range(2):
                if modes["immediate"]["probes"][era]["96"] != modes["delayed"]["probes"][era]["96"]:
                    raise ValueError("Equal budgets differ after last feedback")
            if modes["memory"]["weights"] == modes["immediate"]["weights"]:
                raise ValueError("No fitted update")
            for mode in MODES:
                right, total = audit_journal(root / f"{mode}.jsonl", mode, prepared)
                modes[mode]["sequential_correct"] = right
                for key, number in total.items():
                    counts[key] += number
            samples.append(modes)
        paired[order] = samples
    gates = {}
    for order, samples in paired.items():
        gates[order] = []
        for era in range(2):
            whole = [mean(v["six_correct"] for v in row["immediate"]["probes"][era]["96"].values())
                     - mean(v["six_correct"] for v in row["memory"]["probes"][era]["96"].values())
                     for row in samples]
            early = [mean(row["immediate"]["probes"][era][str(t)][g]["six_correct"]
                          - row["delayed"]["probes"][era][str(t)][g]["six_correct"]
                          for t in EARLY for g in GROUPS) for row in samples]
            withdrawal = {g: [row["immediate"]["probes"][era]["96"][g]["withdraw_changed_accuracy"]
                              for row in samples] for g in GROUPS}
            gates[order].append({
                "early_gain_over_delayed": early, "final_gain_over_memory": whole,
                "early_pass": mean(early) >= .02 and sum(v > 0 for v in early) >= 4,
                "final_pass": mean(whole) >= .03 and sum(v > 0 for v in whole) >= 4,
                "withdraw_pass_by_group": {g: mean(values) >= .80 and min(values) >= .70
                                           for g, values in withdrawal.items()},
            })
    output.parent.mkdir(parents=True, exist_ok=True)
    write(output, {"receipts": counts, "orders": paired, "gates": gates})


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("prepare").add_argument("--output", type=Path, required=True)
    for action in ("run", "summarize"):
        command = sub.add_parser(action)
        command.add_argument("--inputs", type=Path, required=True)
        command.add_argument("--output", type=Path, required=True)
        if action == "run":
            command.add_argument("--order", choices=("B_first", "B_last"), required=True)
            command.add_argument("--seed", type=int, choices=range(5), required=True)
        else:
            command.add_argument("--workers", type=Path, required=True)
    args = parser.parse_args()
    torch.set_num_threads(1)
    torch.use_deterministic_algorithms(True)
    if args.action == "prepare":
        prepare(args.output)
    elif args.action == "run":
        run(args.inputs, args.output, args.order, args.seed)
    else:
        summarize(args.inputs, args.workers, args.output)


if __name__ == "__main__":
    main()
