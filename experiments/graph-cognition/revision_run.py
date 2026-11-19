"""Frozen J2 factorial: training exposure versus explicit support-state guard."""

import argparse
from copy import deepcopy
from datetime import datetime, timezone
import gzip
import hashlib
import json
from pathlib import Path
import platform
import random
import subprocess
import time

import numpy as np
import torch
from torch import nn

import joint_worlds as worlds
from joint_run import score, predict, write
from revision_models import EvidenceGraph

ROOT = Path(__file__).resolve().parent
SOURCES = ("revision_models.py", "revision_run.py", "revision_evidence.py", "protocol-revision.json",
           "test_revision.py", "joint_evidence.py", "joint_models.py", "joint_worlds.py", "joint_run.py", "worlds.py")


def build(variant):
    return EvidenceGraph(guarded=variant.endswith("_guard"))


def revisions(values, seed):
    return [worlds.revise(w, seed + i) for i, w in enumerate(values)]


def late_worlds(values):
    """Delay all query-root observations; add unrelated events before the history."""
    result = []
    for i, w in enumerate(values):
        v = worlds.StreamGraph(**w.to_dict())
        other = next(node for node, _ in w.events if node != w.memory_node)
        v.events = [[other, j % 3] for j in range(12 if i % 2 else 24)] + v.events
        v.uid += ":late"
        assert worlds.oracle(v) == (v.memory_label, v.label)
        result.append(v)
    return result


def make_data(config, confirm):
    data = {"train": worlds.make_split(config["train_seed"], config["train_count"], [2, 3], [2, 4], False, "train"),
            "dev": worlds.make_split(config["dev_seed"], config["dev_count"], [2, 3], [2, 4], False, "dev")}
    if confirm:
        spec = (("iid", [2, 3], [2, 4], False), ("novel", [2, 3], [2, 4], True),
                ("delay", [2, 3], [12, 24], False), ("path", [4, 5, 6], [2, 4], False),
                ("combined", [4, 5, 6], [12, 24], True), ("late", [2, 3], [2, 4], False))
        for i, (name, depths, idles, novel) in enumerate(spec):
            values = worlds.make_split(config["test_seed"] + i, config["test_count"], depths, idles, novel, name)
            data[name] = late_worlds(values) if name == "late" else values
    return data


def paired_score(model, before_cache, after_cache, before, after, twice_cache=None, twice=None):
    result = score(model, before_cache, before)
    updated = score(model, after_cache, after)
    result["after_revision"] = updated
    before_ok = [p == [w.memory_label, w.label] for p, w in zip(result["predictions"], before)]
    after_ok = [p == [w.memory_label, w.label] for p, w in zip(updated["predictions"], after)]
    result["revision_four_correct"] = float(np.mean(np.array(before_ok) & after_ok))
    unknown = [i for i, w in enumerate(before) if w.memory_label == 0]
    known = [i for i, w in enumerate(before) if w.memory_label != 0]
    result["unknown_false_definite"] = float(np.mean([result["predictions"][i][1] != 0 for i in unknown]))
    result["first_fact_after_both"] = float(np.mean([after_ok[i] for i in unknown]))
    result["known_revision_four"] = float(np.mean([before_ok[i] and after_ok[i] for i in known]))
    if twice is not None:
        second = score(model, twice_cache, twice)
        second_ok = [p == [w.memory_label, w.label] for p, w in zip(second["predictions"], twice)]
        result["second_revision"] = second
        result["six_correct"] = float(np.mean(np.array(before_ok) & after_ok & second_ok))
    return result


def fit(variant, seed, config, cached, data, output):
    torch.manual_seed(seed)
    model = build(variant)
    rng = random.Random(seed)
    optimizer = torch.optim.Adam(model.parameters(), lr=config["learning_rate"], weight_decay=config["weight_decay"])
    best, state, history = -1.0, deepcopy(model.state_dict()), []
    start = time.perf_counter()
    for epoch in range(1, config["epochs"] + 1):
        model.train()
        order = list(range(len(cached["train"])))
        rng.shuffle(order)
        total = 0
        for i in order:
            # Equal number of optimizer steps. The revised curriculum replaces,
            # rather than adds, half the examples with appended-history examples.
            use_revision = variant.startswith("revised_") and (i // 4 + epoch) % 2 == 0
            stream, visible, labels = cached["train_after" if use_revision else "train"][i]
            snapshot = epoch <= config["warmup_epochs"] or i % config["snapshot_replay_modulus"] == epoch % config["snapshot_replay_modulus"]
            logits = model(visible if snapshot else stream)
            loss = nn.functional.cross_entropy(logits.reshape(-1, 4), labels.reshape(-1))
            optimizer.zero_grad()
            loss.backward()
            nn.utils.clip_grad_norm_(model.parameters(), 1)
            optimizer.step()
            total += float(loss.detach()) * len(labels)
        validation = paired_score(model, cached["dev"], cached["dev_after"], data["dev"], data["dev_after"])
        selection = min(validation["memory"]["macro_f1"], validation["reasoning"]["macro_f1"],
                        validation["after_revision"]["memory"]["accuracy"], validation["after_revision"]["reasoning"]["accuracy"])
        entry = {"epoch": epoch, "loss": total / len(data["train"]), "selection": selection,
                 "dev_four": validation["revision_four_correct"], "dev_first": validation["first_fact_after_both"]}
        history.append(entry)
        if selection > best:
            best, state = selection, deepcopy(model.state_dict())
        if epoch == 1 or epoch % 10 == 0 or epoch == config["epochs"]:
            print(json.dumps({"variant": variant, "seed": seed, **entry,
                              "elapsed": round(time.perf_counter() - start, 2)}), flush=True)
    model.load_state_dict(state)
    torch.save({"state": state, "variant": variant, "seed": seed, "config": config}, output / f"{variant}-{seed}.pt")
    return model, {"history": history, "best_selection": best, "seconds": time.perf_counter() - start,
                   "parameters": sum(p.numel() for p in model.parameters())}


def summarize(rows, config, groups):
    summary = {}
    for variant in config["variants"]:
        summary[variant] = {}
        for group in groups:
            stats = [r["models"][variant]["test"][group] for r in rows]
            result = {}
            for key in ("memory_f1", "reasoning_f1", "known_both_correct", "revision_four_correct",
                        "first_fact_after_both", "unknown_false_definite", "known_revision_four", "six_correct"):
                values = [v[key.split('_')[0]]["macro_f1"] if key.endswith("_f1") else v[key] for v in stats]
                result[key] = {"mean": float(np.mean(values)), "std": float(np.std(values, ddof=1)), "per_seed": values}
            summary[variant][group] = result
    return summary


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
    config = json.loads((ROOT / "protocol-revision.json").read_text())
    confirm = args.phase == "confirm"
    if not confirm:
        config["seeds"] = [0]
    data = make_data(config, confirm)
    groups = [k for k in data if k not in ("train", "dev")]
    for name in list(data):
        data[name + "_after"] = revisions(data[name], config["revision_seed"])
        if name in groups:
            data[name + "_twice"] = revisions(data[name + "_after"], config["revision_seed"] + 100000)
    metadata = {"phase": args.phase, "config": config, "created_utc": datetime.now(timezone.utc).isoformat(),
                "python": platform.python_version(), "torch": torch.__version__, "numpy": np.__version__,
                "git_head": subprocess.check_output(["rtk", "proxy", "git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
                "source_sha256": {n: hashlib.sha256((ROOT / n).read_bytes()).hexdigest() for n in SOURCES},
                "data_sha256": {k: worlds.fingerprint(v) for k, v in data.items()}}
    write(args.output / "metadata.json", metadata)
    with gzip.open(args.output / "data.json.gz", "wt") as f:
        json.dump({k: [w.to_dict() for w in v] for k, v in data.items()}, f)
    cached = {k: worlds.cache(v, config["batch_size"], config["snapshot_ticks"]) for k, v in data.items()}
    rows = []
    for seed in config["seeds"]:
        row = {"seed": seed, "models": {}}
        for variant in config["variants"]:
            model, details = fit(variant, seed, config, cached, data, args.output)
            details["test"] = {}
            if confirm:
                for g in groups:
                    details["test"][g] = paired_score(model, cached[g], cached[g + "_after"], data[g], data[g + "_after"],
                                                      cached[g + "_twice"], data[g + "_twice"])
                modes = ["no_messages", "reset_each_tick", "untyped"] + (["no_guard"] if variant.endswith("_guard") else [])
                details["interventions"] = {mode: score(model, cached["iid"], data["iid"], intervention=mode) for mode in modes}
                renamed = [worlds.renamed(w, 3000000 + i) for i, w in enumerate(data["iid"])]
                renamed_pred = predict(model, worlds.cache(renamed, config["batch_size"]))
                details["rename_disagreements"] = sum(a != b for a, b in zip(renamed_pred, details["test"]["iid"]["predictions"]))
            row["models"][variant] = details
            write(args.output / f"seed-{seed}-partial.json", row)
        rows.append(row)
        write(args.output / "results.json", rows)
    write(args.output / "summary.json", summarize(rows, config, groups) if confirm else {})
    print(json.dumps({"complete": True, "phase": args.phase}), flush=True)


if __name__ == "__main__":
    main()
