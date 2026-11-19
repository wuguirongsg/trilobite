"""Independent reference, checkpoint replay and archive for the joint probe."""

import argparse
import gzip
import hashlib
import json
import os
from pathlib import Path
import shutil
import tarfile

import numpy as np
import torch

from joint_run import build, predict
import joint_worlds as worlds
from worlds import PERMUTATIONS

ROOT = Path(__file__).resolve().parent
FREEZE = "1cbf3cff9c5f49b5823e45f19836e99a0ad95ef2"


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")


def reference(world):
    """Reverse query path + register, independent of forward product-graph BFS."""
    incoming = {}
    for a, b, r in world.edges:
        incoming.setdefault(b, []).append((a, r))
    node = world.target_node
    sequence, seen = [], set()
    while node in incoming:
        if node in seen or len(incoming[node]) != 1:
            raise ValueError("Reference expects a unique acyclic query path")
        seen.add(node)
        node, relation = incoming[node][0]
        sequence.append(relation)
    if node != world.memory_node:
        raise ValueError("Memory question and relation question are not coupled")
    facts = {}
    for a, value in world.events:
        facts[a] = value
    memory = facts.get(node, -1) + 1
    if not memory:
        return memory, 0
    state = memory - 1
    for relation in reversed(sequence):
        state = PERMUTATIONS[relation][state]
    return memory, state + 1


def diagnose(examples, revised, result):
    groups = {}
    for name, indices in (("initial_unknown", [i for i, w in enumerate(examples) if not w.memory_label]),
                          ("initial_known", [i for i, w in enumerate(examples) if w.memory_label])):
        before, after = result["predictions"], result["after_revision"]["predictions"]
        groups[name] = {"count": len(indices),
            "target_accuracy": sum(before[i][1] == examples[i].label for i in indices) / len(indices),
            "four_correct": sum(before[i] == [examples[i].memory_label, examples[i].label] and
                                after[i] == [revised[i].memory_label, revised[i].label] for i in indices) / len(indices),
            "after_memory_correct_target_wrong": sum(after[i][0] == revised[i].memory_label and
                after[i][1] != revised[i].label for i in indices) / len(indices),
            "after_memory_correct_old_conclusion": sum(after[i][0] == revised[i].memory_label and
                after[i][1] == examples[i].label for i in indices) / len(indices)}
    return groups


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if not args.run.is_absolute() or not args.output.is_absolute():
        parser.error("Paths must be absolute")
    metadata = json.loads((args.run / "metadata.json").read_text())
    rows = json.loads((args.run / "results.json").read_text())
    summary = json.loads((args.run / "summary.json").read_text())
    config = metadata["config"]
    for name, digest in metadata["source_sha256"].items():
        if hashlib.sha256((ROOT / name).read_bytes()).hexdigest() != digest:
            raise ValueError(f"Frozen source mismatch: {name}")
    if [r["seed"] for r in rows] != config["seeds"]:
        raise ValueError("Incomplete seeds")
    with gzip.open(args.run / "data.json.gz", "rt") as handle:
        data = {name: [worlds.StreamGraph(**w) for w in values] for name, values in json.load(handle).items()}
    for name, examples in data.items():
        if worlds.fingerprint(examples) != metadata["data_sha256"][name]:
            raise ValueError(f"Dataset hash mismatch: {name}")
        for w in examples:
            if reference(w) != worlds.oracle(w) or reference(w) != (w.memory_label, w.label):
                raise ValueError(f"Independent reference/oracle mismatch: {w.uid}")
    revised = {name: [worlds.revise(w, 1910000 + i) for i, w in enumerate(examples)]
               for name, examples in data.items() if name not in ("train", "dev")}
    for name, examples in revised.items():
        for w, old in zip(examples, data[name]):
            if reference(w) != (w.memory_label, w.label) or old.events != w.events[:len(old.events)]:
                raise ValueError("Revised truth/prefix mismatch")
    cache = {name: worlds.cache(examples, config["batch_size"], config["snapshot_ticks"])
             for name, examples in data.items() if name not in ("train", "dev")}
    revision_cache = {name: worlds.cache(examples, config["batch_size"], config["snapshot_ticks"])
                      for name, examples in revised.items()}
    torch.set_num_threads(1)
    torch.use_deterministic_algorithms(True)
    checks, diagnostics = [], []
    for row in rows:
        if set(row["models"]) != set(config["variants"]):
            raise ValueError("Missing model condition")
        for variant, details in row["models"].items():
            checkpoint = torch.load(args.run / f"{variant}-{row['seed']}.pt", weights_only=True)
            if checkpoint["variant"] != variant or checkpoint["seed"] != row["seed"]:
                raise ValueError("Wrong checkpoint identity")
            model = build(variant)
            model.load_state_dict(checkpoint["state"])
            snapshot = variant == "register_snapshot"
            for name, result in details["test"].items():
                for family, cached, expected in (("before", cache[name], result["predictions"]),
                    ("after", revision_cache[name], result["after_revision"]["predictions"])):
                    actual = predict(model, cached, snapshot)
                    if actual != expected:
                        raise ValueError(f"Replay mismatch: {variant}/{row['seed']}/{name}/{family}")
                    checks.append({"seed": row["seed"], "variant": variant, "group": name,
                                   "family": family, "answer_count": 2 * len(actual), "matches": True})
                diagnostics.append({"seed": row["seed"], "variant": variant, "group": name,
                                    **diagnose(data[name], revised[name], result)})
            for mode, result in details["interventions"].items():
                actual = predict(model, cache["iid"], snapshot, mode)
                if actual != result["predictions"]:
                    raise ValueError("Intervention replay mismatch")
                checks.append({"seed": row["seed"], "variant": variant, "group": "iid", "family": mode,
                               "answer_count": 2 * len(actual), "matches": True})
    args.output.mkdir(parents=True, exist_ok=False)
    for name in ("metadata.json", "summary.json", "data.json.gz"):
        shutil.copyfile(args.run / name, args.output / name)
    with gzip.open(args.output / "results.json.gz", "wb") as handle:
        handle.write((args.run / "results.json").read_bytes())
    with gzip.open(args.output / "revised_data.json.gz", "wt") as handle:
        json.dump({name: [w.to_dict() for w in values] for name, values in revised.items()}, handle)
    with tarfile.open(args.output / "checkpoints.tar.gz", "w:gz") as handle:
        for p in sorted(args.run.glob("*.pt")):
            handle.add(p, arcname=p.name)
    for name in ("joint-development.log", "joint-development-full.log", "joint-confirmation.log"):
        with gzip.open(args.output / (name + ".gz"), "wb") as handle:
            handle.write((ROOT / "artifacts" / name).read_bytes())
    shutil.copyfile(ROOT / "artifacts/joint-preregistration.json", args.output / "preregistration.json")
    write(args.output / "verification.json", {"freeze_commit": FREEZE, "checks": checks,
        "answer_predictions": sum(c["answer_count"] for c in checks), "source_and_data_hashes_match": True,
        "independent_reverse_path_reference_matches": True, "same_prefix_before_revision": True})
    write(args.output / "unknown_diagnostics.json", diagnostics)
    gates = {}
    for variant, groups in summary.items():
        gates[variant] = {
            "each_task_each_group_f1": all(d[k]["mean"] >= config["gates"]["each_task_each_group_f1"]
                                           for d in groups.values() for k in ("memory_f1", "reasoning_f1")),
            "known_joint": all(d["known_both_correct"]["mean"] >= config["gates"]["known_joint_accuracy"] for d in groups.values()),
            "revision_four": all(d["revision_four_correct"]["mean"] >= config["gates"]["revision_four_correct"] for d in groups.values()),
            "internal_neural_memory": variant != "register_snapshot",
        }
        gates[variant]["passes_J1_gate"] = all(gates[variant].values())
    write(args.output / "gates.json", gates)
    os.environ.setdefault("MPLCONFIGDIR", "/private/tmp/trilobite-graph-e1-matplotlib")
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, axes = plt.subplots(1, 3, figsize=(15, 4.8), layout="constrained")
    groups = ["iid", "novel", "delay", "path", "combined"]
    colors = ["#347e91", "#7756aa", "#9ba5ad", "#d69b3a"]
    for i, variant in enumerate(config["variants"]):
        for ax, metric in zip(axes, ("memory_f1", "reasoning_f1", "revision_four_correct")):
            mean = [summary[variant][s][metric]["mean"] for s in groups]
            std = [summary[variant][s][metric]["std"] for s in groups]
            ax.bar(np.arange(5) + (i - 1.5) * .18, mean, .17, yerr=std, color=colors[i],
                   capsize=2, label=variant)
            ax.set_xticks(np.arange(5), groups, rotation=20)
            ax.set_ylim(0, 1.1)
            ax.spines[["top", "right"]].set_visible(False)
            ax.grid(axis="y", alpha=.15)
            ax.set_axisbelow(True)
    axes[0].set_title("Memory readout (same checkpoint)")
    axes[1].set_title("Relation readout (same checkpoint)")
    axes[2].set_title("Before + revised: all 4 answers correct")
    axes[0].set_ylabel("Mean ± training-seed SD")
    handles, labels = axes[2].get_legend_handles_labels()
    fig.legend(handles, labels, loc="lower center", bbox_to_anchor=(.5, -.07), ncol=4)
    fig.savefig(args.output / "results.png", dpi=180, bbox_inches="tight")
    plt.close(fig)
    files = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in args.output.iterdir() if p.is_file()}
    write(args.output / "manifest.json", {"freeze_commit": FREEZE, "files_sha256": files})
    print(json.dumps({"checkpoints": len(list(args.run.glob('*.pt'))), "replay_checks": len(checks),
        "answer_predictions": sum(c["answer_count"] for c in checks), "archive": str(args.output)}), flush=True)


if __name__ == "__main__":
    main()
