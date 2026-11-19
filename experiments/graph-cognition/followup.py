"""Frozen follow-up: 2x2 activation/voltage controls and streaming memory."""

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

from followup_models import ControlledGraph, FACTORS, GRUMemory, MemoryGraph
from run import batches, metrics
import temporal_worlds as temporal
import worlds as relational

ROOT = Path(__file__).resolve().parent
SOURCES = ("followup.py", "followup_models.py", "temporal_worlds.py", "protocol-followup.json",
           "models.py", "run.py", "worlds.py")


def save(path, value):
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n")


def predictions(model, cached, intervention="none"):
    model.eval()
    result = []
    with torch.no_grad():
        for inputs, _ in cached:
            logits, _ = model(inputs, intervention)
            result.extend(logits.argmax(dim=1).tolist())
    return result


def score(model, cached, examples, temporal_task=False, intervention="none"):
    pred = predictions(model, cached, intervention)
    result = metrics([e.label for e in examples], pred)
    result["predictions"] = pred
    if temporal_task:
        result["by_gap"] = {str(gap): metrics([e.label for e in examples if e.gap == gap],
                                             [p for e, p in zip(examples, pred) if e.gap == gap])
                            for gap in sorted({e.gap for e in examples})}
        corrected = []
        for i, e in enumerate(examples):
            values = [v for entity, v in e.events if entity == e.query]
            if len(values) > 1 and values[-1] != values[-2]:
                corrected.append(i)
        result["corrections"] = {"count": len(corrected), "accuracy":
            sum(pred[i] == examples[i].label for i in corrected) / max(1, len(corrected))}
    else:
        result["by_depth"] = {str(depth): metrics([e.label for e in examples if e.depth == depth],
                                                [p for e, p in zip(examples, pred) if e.depth == depth])
                              for depth in sorted({e.depth for e in examples})}
    result["failures"] = [{"uid": e.uid, "expected": e.label, "actual": p}
                          for e, p in zip(examples, pred) if e.label != p][:8]
    return result


def build(task, variant, config):
    if task == "e1b":
        return ControlledGraph(variant, config["width"], config["e1b"]["ticks"])
    return GRUMemory() if variant == "gru" else MemoryGraph(variant, config["width"])


def fit(model, seed, config, cached_train, cached_dev, dev_examples, name, output):
    optimizer = torch.optim.Adam(model.parameters(), lr=config["learning_rate"], weight_decay=1e-5)
    rng = random.Random(seed)
    best = -1.0
    state = deepcopy(model.state_dict())
    history = []
    start = time.perf_counter()
    for epoch in range(1, config["epochs"] + 1):
        model.train()
        order = list(range(len(cached_train)))
        rng.shuffle(order)
        total = count = 0
        for i in order:
            inputs, labels = cached_train[i]
            optimizer.zero_grad()
            logits, _ = model(inputs)
            loss = nn.functional.cross_entropy(logits, labels)
            loss.backward()
            nn.utils.clip_grad_norm_(model.parameters(), 1)
            optimizer.step()
            total += float(loss.detach()) * len(labels)
            count += len(labels)
        pred = predictions(model, cached_dev)
        f1 = metrics([e.label for e in dev_examples], pred)["macro_f1"]
        history.append({"epoch": epoch, "loss": total / count, "dev_f1": f1})
        if f1 > best:
            best = f1
            state = deepcopy(model.state_dict())
        if epoch == 1 or epoch % 5 == 0 or epoch == config["epochs"]:
            print(json.dumps({"model": name, "epoch": epoch, "dev_f1": f1,
                              "elapsed": round(time.perf_counter() - start, 2)}), flush=True)
    model.load_state_dict(state)
    torch.save({"state": state, "model": name, "config": config}, output / (name + ".pt"))
    return {"history": history, "best_dev_f1": best, "seconds": time.perf_counter() - start,
            "parameters": sum(p.numel() for p in model.parameters())}


def make_data(config, confirm):
    a, b = config["e1b"], config["e2a"]
    data = {"e1b": {
        "train": relational.make_split(a["train_seed"], a["train_count"], [2, 3], False, "train"),
        "dev": relational.make_split(a["dev_seed"], a["dev_count"], [2, 3], False, "dev")},
        "e2a": {
        "train": temporal.make_episodes(b["train_seed"], b["train_count"], b["train_gaps"], 4, "train"),
        "dev": temporal.make_episodes(b["dev_seed"], b["dev_count"], b["train_gaps"], 4, "dev")}}
    if confirm:
        for i, (name, depths, novel) in enumerate((("iid", [2, 3], False), ("novel", [2, 3], True),
                                                  ("long", [4, 5, 6], False), ("novel_long", [4, 5, 6], True))):
            data["e1b"][name] = relational.make_split(a["test_seed"] + i, a["test_count"], depths, novel, name)
        for i, (name, gaps, n) in enumerate((("seen_noise", b["train_gaps"], 4),
                                            ("long_noise", b["test_long_gaps"], 4),
                                            ("long_silence", b["test_long_gaps"], 4),
                                            ("new_entities", b["test_long_gaps"], 8))):
            episodes = temporal.make_episodes(b["test_seed"] + i, b["test_count"], gaps, n, name)
            if name == "long_silence":
                # Silence is explicit (-1,-1); collator handles this marker.
                for e in episodes:
                    e.events[-e.gap:] = [[-1, -1] for _ in range(e.gap)]
            data["e2a"][name] = episodes
    return data


def aggregate(rows):
    result = {}
    for variant in rows[0]["models"]:
        result[variant] = {}
        for split in rows[0]["models"][variant]["test"]:
            values = [r["models"][variant]["test"][split]["macro_f1"] for r in rows]
            result[variant][split] = {"mean_f1": float(np.mean(values)),
                                      "std_f1": float(np.std(values, ddof=1)), "per_seed": values}
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--phase", choices=("development", "confirm"), required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if not args.output.is_absolute():
        parser.error("--output must be absolute")
    args.output.mkdir(parents=True, exist_ok=False)
    torch.set_num_threads(1)
    torch.use_deterministic_algorithms(True)
    config = json.loads((ROOT / "protocol-followup.json").read_text())
    confirm = args.phase == "confirm"
    if not confirm:
        config.update(seeds=[0], epochs=8)
        for task in ("e1b", "e2a"):
            config[task].update(train_count=600, dev_count=120, epochs=8)
    data = make_data(config, confirm)
    metadata = {"phase": args.phase, "created_utc": datetime.now(timezone.utc).isoformat(),
                "python": platform.python_version(), "torch": torch.__version__, "numpy": np.__version__,
                "platform": platform.platform(), "threads": 1, "config": config,
                "source_sha256": {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in SOURCES},
                "data_sha256": {task: {name: (temporal if task == "e2a" else relational).fingerprint(examples)
                                       for name, examples in splits.items()} for task, splits in data.items()}}
    save(args.output / "metadata.json", metadata)
    with gzip.open(args.output / "data.json.gz", "wt") as handle:
        json.dump({task: {name: [e.to_dict() for e in examples] for name, examples in splits.items()}
                   for task, splits in data.items()}, handle)
    all_rows = {}
    for task, splits in data.items():
        is_temporal = task == "e2a"
        cacher = temporal.cache if is_temporal else batches
        cached = {name: cacher(examples, config["batch_size"]) for name, examples in splits.items()}
        variants = list(FACTORS) + (["gru"] if is_temporal else [])
        rows = []
        for seed in config["seeds"]:
            row = {"seed": seed, "models": {}}
            for variant in variants:
                torch.manual_seed(seed)
                model = build(task, variant, config)
                name = f"{task}-{variant}-{seed}"
                before = score(model, cached["dev"], splits["dev"], is_temporal)
                training_config = {**config, "epochs": config[task]["epochs"]}
                detail = fit(model, seed, training_config, cached["train"], cached["dev"], splits["dev"], name, args.output)
                detail["initial_dev_f1"] = before["macro_f1"]
                detail["test"] = {}
                if confirm:
                    for split, examples in splits.items():
                        if split not in ("train", "dev"):
                            detail["test"][split] = score(model, cached[split], examples, is_temporal)
                    if is_temporal:
                        detail["interventions"] = {
                            mode: score(model, cached["long_noise"], splits["long_noise"], True, mode)
                            for mode in (("reset_at_query", "reset_each_tick") if variant == "gru" else
                                         ("reset_at_query", "reset_each_tick", "zero_membrane", "no_recurrent"))}
                        known = [e for e in splits["long_noise"] if e.label]
                        changed = [temporal.changed_last(e) for e in known]
                        original_pred = predictions(model, cacher(known, config["batch_size"]))
                        changed_pred = predictions(model, cacher(changed, config["batch_size"]))
                        detail["counterfactual"] = {
                            "count": len(known), "both_correct": sum(p == e.label and q == f.label
                            for e, f, p, q in zip(known, changed, original_pred, changed_pred)) / len(known),
                            "changed_predictions": sum(p != q for p, q in zip(original_pred, changed_pred)) / len(known),
                            "predictions_original": original_pred, "predictions_changed": changed_pred}
                        renamed = [temporal.renamed(e, 180000 + i) for i, e in enumerate(splits["long_noise"])]
                        rename_pred = predictions(model, cacher(renamed, config["batch_size"]))
                        detail["rename_disagreements"] = sum(p != q for p, q in zip(
                            rename_pred, detail["test"]["long_noise"]["predictions"]))
                row["models"][variant] = detail
                save(args.output / f"{task}-{seed}-partial.json", row)
            rows.append(row)
            all_rows[task] = rows
            save(args.output / "results.json", all_rows)
    summary = {"phase": args.phase, "tasks": {task: aggregate(rows) for task, rows in all_rows.items()}}
    if confirm:
        summary["memory_storage_controls"] = {}
        for split, examples in data["e2a"].items():
            if split in ("train", "dev"):
                continue
            summary["memory_storage_controls"][split] = {"register": metrics([e.label for e in examples],
                [temporal.exact_register(e) for e in examples])}
            for cap in (4, 8, 32):
                summary["memory_storage_controls"][split][f"log_{cap}"] = metrics([e.label for e in examples],
                    [temporal.bounded_log(e, cap) for e in examples])
    save(args.output / "summary.json", summary)
    print(json.dumps({"phase": args.phase, "complete": True}), flush=True)


if __name__ == "__main__":
    main()
