"""End-to-end joint memory/relation learning, frozen before hidden tests."""

import argparse
from copy import deepcopy
from datetime import datetime, timezone
import gzip
import hashlib
import json
from pathlib import Path
import platform
import random
import time

import numpy as np
import torch
from torch import nn

from joint_models import UnifiedGraph
import joint_worlds as worlds

ROOT = Path(__file__).resolve().parent
SOURCES = ("joint_models.py", "joint_worlds.py", "joint_run.py", "protocol-joint.json", "worlds.py")


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")


def metrics(labels, predictions):
    confusion = np.zeros((4, 4), dtype=int)
    for a, b in zip(labels, predictions):
        confusion[a, b] += 1
    f1 = []
    for k in range(4):
        denominator = confusion[k].sum() + confusion[:, k].sum()
        f1.append(2 * confusion[k, k] / denominator if denominator else 0)
    return {"macro_f1": float(np.mean(f1)), "accuracy": float(np.trace(confusion) / len(labels)),
            "confusion": confusion.tolist(), "count": len(labels)}


def predict(model, cache, snapshot=False, intervention="none"):
    model.eval()
    predictions = []
    with torch.no_grad():
        for stream, visible, _ in cache:
            logits = model(visible if snapshot else stream, intervention)
            predictions.extend(logits.argmax(dim=2).tolist())
    return predictions


def score(model, cache, examples, snapshot=False, intervention="none"):
    pred = predict(model, cache, snapshot, intervention)
    result = {"memory": metrics([w.memory_label for w in examples], [p[0] for p in pred]),
              "reasoning": metrics([w.label for w in examples], [p[1] for p in pred]),
              "predictions": pred}
    correct = [p == [w.memory_label, w.label] for p, w in zip(pred, examples)]
    result["both_correct"] = sum(correct) / len(correct)
    known = [i for i, w in enumerate(examples) if w.memory_label]
    result["known_both_correct"] = sum(correct[i] for i in known) / len(known)
    result["by_depth"] = {str(d): {
        "reasoning": metrics([w.label for w in examples if w.depth == d],
                             [p[1] for p, w in zip(pred, examples) if w.depth == d])}
        for d in sorted({w.depth for w in examples})}
    result["failures"] = [{"uid": w.uid, "expected": [w.memory_label, w.label], "actual": p}
                          for w, p, ok in zip(examples, pred, correct) if not ok][:8]
    return result


def build(variant):
    return UnifiedGraph(voltage=variant == "joint_voltage")


def fit(variant, seed, config, cached_train, cached_dev, dev, output):
    torch.manual_seed(seed)
    model = build(variant)
    initial_relations = model.relations.detach().clone()
    rng = random.Random(seed)
    optimizer = torch.optim.Adam(model.parameters(), lr=config["learning_rate"], weight_decay=1e-5)
    history = []
    best = -1.0
    checkpoint = deepcopy(model.state_dict())
    start = time.perf_counter()
    for epoch in range(1, config["epochs"] + 1):
        model.train()
        order = list(range(len(cached_train)))
        rng.shuffle(order)
        total = count = 0
        for i in order:
            stream, visible, labels = cached_train[i]
            snapshot = (variant == "register_snapshot" or epoch <= config["warmup_epochs"] or
                        i % config["snapshot_replay_modulus"] == epoch % config["snapshot_replay_modulus"])
            inputs = visible if snapshot else stream
            optimizer.zero_grad()
            logits = model(inputs)
            loss = (nn.functional.cross_entropy(logits[:, 0], labels[:, 0]) if variant == "memory_only" else
                    nn.functional.cross_entropy(logits.reshape(-1, 4), labels.reshape(-1)))
            loss.backward()
            nn.utils.clip_grad_norm_(model.parameters(), 1)
            optimizer.step()
            total += float(loss.detach()) * len(labels)
            count += len(labels)
        validation = score(model, cached_dev, dev, variant == "register_snapshot")
        selection = (validation["memory"]["macro_f1"] if variant == "memory_only" else
                     min(validation["memory"]["macro_f1"], validation["reasoning"]["macro_f1"]))
        entry = {"epoch": epoch, "loss": total / count, "dev_memory_f1": validation["memory"]["macro_f1"],
                 "dev_reasoning_f1": validation["reasoning"]["macro_f1"], "selection": selection}
        history.append(entry)
        if selection > best:
            best = selection
            checkpoint = deepcopy(model.state_dict())
        if epoch == 1 or epoch % 5 == 0 or epoch == config["epochs"]:
            print(json.dumps({"variant": variant, "seed": seed, **entry,
                              "elapsed": round(time.perf_counter() - start, 2)}), flush=True)
    model.load_state_dict(checkpoint)
    torch.save({"state": checkpoint, "variant": variant, "seed": seed, "config": config},
               output / f"{variant}-{seed}.pt")
    return model, {"history": history, "best_dev_selection": best,
                   "relation_delta_l2": float((model.relations.detach() - initial_relations).norm()),
                   "seconds": time.perf_counter() - start, "parameters": sum(p.numel() for p in model.parameters())}


def make_data(config, confirm):
    data = {"train": worlds.make_split(config["train_seed"], config["train_count"], [2, 3], [2, 4], False, "train"),
            "dev": worlds.make_split(config["dev_seed"], config["dev_count"], [2, 3], [2, 4], False, "dev")}
    if confirm:
        spec = (("iid", [2, 3], [2, 4], False), ("novel", [2, 3], [2, 4], True),
                ("delay", [2, 3], [12, 24], False), ("path", [4, 5, 6], [2, 4], False),
                ("combined", [4, 5, 6], [12, 24], True))
        for i, (name, depths, idles, novel) in enumerate(spec):
            data[name] = worlds.make_split(config["test_seed"] + i, config["test_count"], depths, idles, novel, name)
    return data


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--phase", choices=("development", "confirm"), required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--development-full-budget", action="store_true")
    args = parser.parse_args()
    if not args.output.is_absolute():
        parser.error("--output must be absolute")
    args.output.mkdir(parents=True, exist_ok=False)
    torch.set_num_threads(1)
    torch.use_deterministic_algorithms(True)
    config = json.loads((ROOT / "protocol-joint.json").read_text())
    if args.phase == "confirm" and args.development_full_budget:
        parser.error("--development-full-budget is only for development")
    if args.phase == "development":
        config.update(seeds=[0])
        if not args.development_full_budget:
            config.update(train_count=512, dev_count=128, epochs=12, warmup_epochs=2)
    confirm = args.phase == "confirm"
    data = make_data(config, confirm)
    metadata = {"phase": args.phase, "created_utc": datetime.now(timezone.utc).isoformat(),
                "python": platform.python_version(), "torch": torch.__version__, "numpy": np.__version__,
                "config": config, "source_sha256": {n: hashlib.sha256((ROOT / n).read_bytes()).hexdigest() for n in SOURCES},
                "data_sha256": {name: worlds.fingerprint(values) for name, values in data.items()}}
    write(args.output / "metadata.json", metadata)
    with gzip.open(args.output / "data.json.gz", "wt") as handle:
        json.dump({name: [w.to_dict() for w in values] for name, values in data.items()}, handle)
    cached = {name: worlds.cache(values, config["batch_size"], config["snapshot_ticks"]) for name, values in data.items()}
    revised = {name: [worlds.revise(w, 1910000 + i) for i, w in enumerate(values)]
               for name, values in data.items() if name not in ("train", "dev")}
    revised_cache = {name: worlds.cache(values, config["batch_size"], config["snapshot_ticks"]) for name, values in revised.items()}
    rows = []
    for seed in config["seeds"]:
        row = {"seed": seed, "models": {}}
        for variant in config["variants"]:
            model, details = fit(variant, seed, config, cached["train"], cached["dev"], data["dev"], args.output)
            details["test"] = {}
            if confirm:
                for name, values in data.items():
                    if name in ("train", "dev"):
                        continue
                    snapshot = variant == "register_snapshot"
                    result = score(model, cached[name], values, snapshot)
                    after = score(model, revised_cache[name], revised[name], snapshot)
                    result["after_revision"] = after
                    four = [p == [w.memory_label, w.label] and q == [v.memory_label, v.label]
                            for p, q, w, v in zip(result["predictions"], after["predictions"], values, revised[name])]
                    result["revision_four_correct"] = sum(four) / len(four)
                    details["test"][name] = result
                details["interventions"] = {mode: score(model, cached["iid"], data["iid"],
                    variant == "register_snapshot", mode) for mode in ("no_messages", "reset_each_tick", "untyped")}
                renamed = [worlds.renamed(w, 2000000 + i) for i, w in enumerate(data["iid"])]
                renamed_pred = predict(model, worlds.cache(renamed, config["batch_size"]), variant == "register_snapshot")
                details["rename_disagreements"] = sum(a != b for a, b in zip(renamed_pred,
                    details["test"]["iid"]["predictions"]))
            row["models"][variant] = details
            write(args.output / f"seed-{seed}-partial.json", row)
        rows.append(row)
        write(args.output / "results.json", rows)
    summary = {}
    if confirm:
        for variant in config["variants"]:
            summary[variant] = {}
            for name in revised:
                stats = [row["models"][variant]["test"][name] for row in rows]
                summary[variant][name] = {}
                for metric in ("memory_f1", "reasoning_f1", "known_both_correct", "revision_four_correct"):
                    values = [d[metric.split('_')[0]]["macro_f1"] if metric.endswith('_f1') else d[metric] for d in stats]
                    summary[variant][name][metric] = {"mean": float(np.mean(values)),
                        "std": float(np.std(values, ddof=1)), "per_seed": values}
    write(args.output / "summary.json", summary)
    print(json.dumps({"complete": True, "phase": args.phase}), flush=True)


if __name__ == "__main__":
    main()
