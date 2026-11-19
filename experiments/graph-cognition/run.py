"""Local E1 pilot. Development never generates or evaluates hidden test worlds."""

import argparse
from copy import deepcopy
from datetime import datetime, timezone
import gzip
import hashlib
import json
from pathlib import Path
import platform
import random
import resource
import time

import numpy as np
import torch
from torch import nn

from models import Diffusion, GraphNetwork, RelationBag, collate
from worlds import fingerprint, make_split, oracle, renamed, World

ROOT = Path(__file__).resolve().parent


def metrics(labels, predictions):
    confusion = np.zeros((3, 3), dtype=int)
    for expected, actual in zip(labels, predictions):
        confusion[expected, actual] += 1
    f1, recall = [], []
    for i in range(3):
        tp = confusion[i, i]
        denominator = confusion[i].sum() + confusion[:, i].sum()
        f1.append(float(2 * tp / denominator) if denominator else 0.0)
        recall.append(float(tp / max(1, confusion[i].sum())))
    return {"accuracy": float(np.trace(confusion) / len(labels)),
            "macro_f1": float(np.mean(f1)), "recall": recall,
            "confusion": confusion.tolist(), "count": len(labels)}


def batches(worlds, size):
    return [(collate(worlds[i:i + size]), torch.tensor([w.label for w in worlds[i:i + size]]))
            for i in range(0, len(worlds), size)]


def evaluate(model, cached, worlds, intervention="none"):
    model.eval()
    predictions = []
    activity = 0.0
    start = time.perf_counter()
    with torch.no_grad():
        for inputs, _ in cached:
            logits, extra = model(inputs, intervention)
            predictions += logits.argmax(dim=1).tolist()
            activity += extra.get("activity_sum", 0)
    seconds = time.perf_counter() - start
    labels = [w.label for w in worlds]
    result = metrics(labels, predictions)
    result.update(seconds=seconds, worlds_per_second=len(worlds) / seconds,
                  activity_sum=activity, predictions=predictions,
                  by_depth={str(d): metrics([w.label for w in worlds if w.depth == d],
                                            [p for w, p in zip(worlds, predictions) if w.depth == d])
                            for d in sorted({w.depth for w in worlds})})
    return result


def train(kind, seed, config, training, dev, cached_dev, output):
    torch.manual_seed(seed)
    rng = random.Random(seed)
    if kind == "diffusion":
        model = Diffusion(config["ticks"])
    elif kind == "bag":
        model = RelationBag()
    else:
        model = GraphNetwork(kind, config["width"], config["ticks"])
    optimizer = torch.optim.Adam(model.parameters(), lr=config["learning_rate"], weight_decay=1e-5)
    best_score = -1.0
    history = []
    best_state = deepcopy(model.state_dict())
    start = time.perf_counter()
    # Cache complete batches, reshuffle batch order each epoch. Training worlds
    # and the grouping are fixed across models/seeds for matched information.
    cached_train = batches(training, config["batch_size"])
    for epoch in range(1, config["epochs"] + 1):
        model.train()
        indices = list(range(len(cached_train)))
        rng.shuffle(indices)
        loss_sum = 0.0
        correct = 0
        for i in indices:
            inputs, labels = cached_train[i]
            optimizer.zero_grad()
            logits, _ = model(inputs)
            loss = nn.functional.cross_entropy(logits, labels)
            loss.backward()
            nn.utils.clip_grad_norm_(model.parameters(), 1)
            optimizer.step()
            loss_sum += float(loss.detach()) * len(labels)
            correct += int((logits.detach().argmax(dim=1) == labels).sum())
        validation = evaluate(model, cached_dev, dev)
        row = {"epoch": epoch, "loss": loss_sum / len(training),
               "train_accuracy": correct / len(training), "dev_f1": validation["macro_f1"]}
        history.append(row)
        if validation["macro_f1"] > best_score:
            best_score = validation["macro_f1"]
            best_state = deepcopy(model.state_dict())
        if epoch == 1 or epoch % 5 == 0 or epoch == config["epochs"]:
            print(json.dumps({"kind": kind, "seed": seed, **row,
                              "elapsed": round(time.perf_counter() - start, 2)}), flush=True)
    model.load_state_dict(best_state)
    torch.save({"state": best_state, "kind": kind, "seed": seed, "config": config},
               output / f"{kind}-{seed}.pt")
    return model, {"history": history, "best_dev_f1": best_score,
                   "seconds": time.perf_counter() - start,
                   "parameters": sum(p.numel() for p in model.parameters())}


def save_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")


def paired_accuracy_ci(rows, kind_a, kind_b, split):
    # Average training seeds first; resample independent worlds as units.
    labels = np.array(rows[0]["test_labels"][split])
    a = np.array([r["models"][kind_a]["test"][split]["predictions"] for r in rows])
    b = np.array([r["models"][kind_b]["test"][split]["predictions"] for r in rows])
    differences = ((a == labels).astype(float) - (b == labels).astype(float)).mean(axis=0)
    rng = np.random.default_rng(98271)
    samples = differences[rng.integers(0, len(labels), size=(2000, len(labels)))].mean(axis=1)
    return {"difference": float(differences.mean()),
            "world_bootstrap_95_ci": np.quantile(samples, [0.025, 0.975]).tolist(),
            "scope": "world uncertainty conditional on these five trained seeds"}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--phase", choices=("development", "confirm"), default="development")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if not args.output.is_absolute():
        parser.error("--output must be absolute")
    args.output.mkdir(parents=True, exist_ok=False)
    torch.set_num_threads(1)
    torch.use_deterministic_algorithms(True)
    config = json.loads((ROOT / "protocol.json").read_text())
    if args.phase == "development":
        config.update(train_count=1200, dev_count=300, epochs=8, seeds=[0])
    training = make_split(config["train_seed"], config["train_count"], [2, 3], False, "train")
    dev = make_split(config["dev_seed"], config["dev_count"], [2, 3], False, "dev")
    data = {"train": training, "dev": dev}
    if args.phase == "confirm":
        specifications = (("iid", [2, 3], False), ("novel", [2, 3], True),
                          ("long", [4, 5, 6], False), ("novel_long", [4, 5, 6], True))
        for i, (name, depths, novel) in enumerate(specifications):
            data[name] = make_split(config["test_seed"] + i, config["test_count"], depths, novel, name)
    metadata = {"phase": args.phase, "created_utc": datetime.now(timezone.utc).isoformat(),
                "python": platform.python_version(), "torch": torch.__version__,
                "platform": platform.platform(), "threads": 1, "device": "cpu", "config": config,
                "data_sha256": {name: fingerprint(worlds) for name, worlds in data.items()},
                "source_sha256": {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest()
                                  for name in ("run.py", "worlds.py", "models.py", "protocol.json")}}
    save_json(args.output / "metadata.json", metadata)
    with gzip.open(args.output / "worlds.json.gz", "wt") as handle:
        json.dump({name: [w.to_dict() for w in worlds] for name, worlds in data.items()}, handle)
    cache = {name: batches(worlds, config["batch_size"]) for name, worlds in data.items() if name != "train"}
    rows = []
    for seed in config["seeds"]:
        row = {"seed": seed, "models": {}, "test_labels": {
            name: [w.label for w in worlds] for name, worlds in data.items() if name not in ("train", "dev")}}
        for kind in ("diffusion", "bag", "continuous", "lif"):
            model, details = train(kind, seed, config, training, dev, cache["dev"], args.output)
            details["dev"] = evaluate(model, cache["dev"], dev)
            if args.phase == "confirm":
                details["test"] = {name: evaluate(model, cache[name], worlds)
                                   for name, worlds in data.items() if name not in ("train", "dev")}
                if kind in ("continuous", "lif"):
                    details["interventions"] = {mode: evaluate(model, cache["iid"], data["iid"], mode)
                                                for mode in ("no_messages", "one_tick", "no_relation", "no_membrane")}
                    renamed_worlds = [renamed(w, 700000 + i) for i, w in enumerate(data["iid"])]
                    renamed_result = evaluate(model, batches(renamed_worlds, config["batch_size"]), renamed_worlds)
                    details["rename_disagreements"] = sum(
                        p != q for p, q in zip(renamed_result["predictions"], details["test"]["iid"]["predictions"]))
                    # World intervention: changing one path relation; scorer
                    # recomputes truth. This is distinct from internal ablation.
                    changed = []
                    irrelevant = []
                    for w in data["iid"]:
                        other = World(**w.to_dict())
                        for i, (a, b, r) in enumerate(other.edges):
                            if b == w.target:
                                for offset in range(1, 6):
                                    other.edges[i] = [a, b, (r + offset) % 6]
                                    other.label = oracle(other)
                                    if other.label != w.label:
                                        break
                                break
                        if other.label == w.label:
                            raise AssertionError("Counterfactual did not change answer")
                        changed.append(other)
                        # Reverse reachability is evaluation-only. Change an
                        # irrelevant edge, then independently verify same truth.
                        ancestors = {w.target}
                        while True:
                            more = {a for a, b, _ in w.edges if b in ancestors}
                            if more <= ancestors:
                                break
                            ancestors |= more
                        untouched = World(**w.to_dict())
                        for i, (a, b, r) in enumerate(untouched.edges):
                            if b not in ancestors:
                                untouched.edges[i] = [a, b, (r + 1) % 6]
                                break
                        if oracle(untouched) != w.label:
                            raise AssertionError("Irrelevant intervention changed truth")
                        irrelevant.append(untouched)
                    details["changed_world"] = evaluate(model, batches(changed, config["batch_size"]), changed)
                    irrelevant_result = evaluate(model, batches(irrelevant, config["batch_size"]), irrelevant)
                    details["irrelevant_disagreements"] = sum(
                        p != q for p, q in zip(irrelevant_result["predictions"], details["test"]["iid"]["predictions"]))
                details["failures"] = {name: [
                    {"uid": w.uid, "depth": w.depth, "expected": w.label, "actual": p}
                    for w, p in zip(data[name], result["predictions"]) if w.label != p][:8]
                    for name, result in details["test"].items()}
            row["models"][kind] = details
            save_json(args.output / f"seed-{seed}-partial.json", row)
        rows.append(row)
        save_json(args.output / "results.json", rows)
    summary = {"phase": args.phase, "seeds": config["seeds"], "models": {}}
    for kind in ("diffusion", "bag", "continuous", "lif"):
        summary["models"][kind] = {"best_dev_f1": [r["models"][kind]["best_dev_f1"] for r in rows]}
        if args.phase == "confirm":
            for split in ("iid", "novel", "long", "novel_long"):
                values = [r["models"][kind]["test"][split]["macro_f1"] for r in rows]
                summary["models"][kind][split] = {"mean_f1": float(np.mean(values)),
                                                 "std_f1": float(np.std(values, ddof=1)), "f1_per_seed": values}
    if args.phase == "confirm":
        summary["paired_accuracy"] = {split: {
            "lif_minus_diffusion": paired_accuracy_ci(rows, "lif", "diffusion", split),
            "lif_minus_bag": paired_accuracy_ci(rows, "lif", "bag", split),
            "lif_minus_continuous": paired_accuracy_ci(rows, "lif", "continuous", split)}
            for split in ("iid", "novel", "long", "novel_long")}
        summary["peak_process_rss_bytes"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * (
            1 if platform.system() == "Darwin" else 1024)
    save_json(args.output / "summary.json", summary)
    print(json.dumps(summary), flush=True)


if __name__ == "__main__":
    main()
