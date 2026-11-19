"""Archive completed run, export score tables/diagnostics, and render figures.

Uses NumPy and matplotlib in an analysis environment; never trains models.
"""

import argparse
import csv
import gzip
import hashlib
import json
import os
from pathlib import Path
import shutil
import tarfile

os.environ.setdefault("MPLCONFIGDIR", "/private/tmp/trilobite-graph-e1-matplotlib")
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

KINDS = ("diffusion", "bag", "continuous", "lif")
SPLITS = ("iid", "novel", "long", "novel_long")
NAMES = ("Untyped diffusion", "Shallow relation bag", "Continuous graph", "LIF spiking graph")
ROOT = Path(__file__).resolve().parent


def query_path(world):
    # Diagnostic ground-truth path only; this is never model input/inference.
    incoming = {}
    for a, b, r in world["edges"]:
        incoming.setdefault(b, []).append((a, r))
    node = world["target"]
    path = []
    while node != world["source"]:
        entries = incoming[node]
        if len(entries) != 1:
            raise ValueError("Diagnostic expects generated single-path worlds")
        parent, relation = entries[0]
        path.append([parent, node, relation])
        node = parent
    return list(reversed(path))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--freeze-commit", required=True)
    args = parser.parse_args()
    if not args.run.is_absolute() or not args.output.is_absolute():
        parser.error("Paths must be absolute")
    rows = json.loads((args.run / "results.json").read_text())
    metadata = json.loads((args.run / "metadata.json").read_text())
    summary = json.loads((args.run / "summary.json").read_text())
    if [r["seed"] for r in rows] != metadata["config"]["seeds"]:
        raise ValueError("Run is not complete")
    if any(set(r["models"]) != set(KINDS) for r in rows):
        raise ValueError("Missing model results")
    for name, expected in metadata["source_sha256"].items():
        if hashlib.sha256((ROOT / name).read_bytes()).hexdigest() != expected:
            raise ValueError(f"Frozen experiment source drifted: {name}")
    args.output.mkdir(parents=True, exist_ok=False)
    for name in ("metadata.json", "summary.json", "worlds.json.gz", "verification.json"):
        shutil.copyfile(args.run / name, args.output / name)
    with gzip.open(args.output / "results.json.gz", "wb") as handle:
        handle.write((args.run / "results.json").read_bytes())
    with tarfile.open(args.output / "checkpoints.tar.gz", "w:gz") as handle:
        for checkpoint in sorted(args.run.glob("*.pt")):
            handle.add(checkpoint, arcname=checkpoint.name)
    with gzip.open(args.output / "confirmation.log.gz", "wb") as handle:
        handle.write((ROOT / "artifacts/confirmation.log").read_bytes())
    with gzip.open(args.output / "development.json.gz", "wt") as handle:
        json.dump({name: {filename: json.loads((ROOT / "artifacts/development" / name / filename).read_text())
                          for filename in ("metadata.json", "summary.json", "results.json")}
                   for name in ("pilot-01", "pilot-02")}, handle)
    with (args.output / "scores.csv").open("w", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["seed", "model", "split", "depth", "accuracy", "macro_f1", "count"])
        for row in rows:
            for kind, details in row["models"].items():
                for split, result in details["test"].items():
                    writer.writerow([row["seed"], kind, split, "all", result["accuracy"], result["macro_f1"], result["count"]])
                    for depth, group in result["by_depth"].items():
                        writer.writerow([row["seed"], kind, split, depth, group["accuracy"], group["macro_f1"], group["count"]])
    with gzip.open(args.output / "results.json.gz", "wt") as handle:
        json.dump(rows, handle)
    with tarfile.open(args.output / "checkpoints.tar.gz", "w:gz") as handle:
        for checkpoint in sorted(args.run.glob("*.pt")):
            handle.add(checkpoint, arcname=checkpoint.name)
    with gzip.open(args.output / "confirmation.log.gz", "wb") as handle:
        handle.write((ROOT / "artifacts/confirmation.log").read_bytes())
    development = {name: {f: json.loads((ROOT / "artifacts/development" / name / f).read_text())
                          for f in ("metadata.json", "results.json", "summary.json")}
                   for name in ("pilot-01", "pilot-02")}
    with gzip.open(args.output / "development.json.gz", "wt") as handle:
        json.dump(development, handle)
    with (args.output / "scores.csv").open("w", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(("seed", "model", "split", "depth", "count", "accuracy", "macro_f1"))
        for row in rows:
            for kind in KINDS:
                for split in SPLITS:
                    result = row["models"][kind]["test"][split]
                    for depth, score in [("all", result), *result["by_depth"].items()]:
                        writer.writerow((row["seed"], kind, split, depth, score["count"],
                                         score["accuracy"], score["macro_f1"]))
    colors = ("#9aa8b4", "#d29d4a", "#3e8a9b", "#715ab1")
    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 10})
    fig, axes = plt.subplots(1, 2, figsize=(12, 4.5), layout="constrained")
    x = np.arange(4)
    for i, kind in enumerate(KINDS):
        means = [summary["models"][kind][split]["mean_f1"] for split in SPLITS]
        stds = [summary["models"][kind][split]["std_f1"] for split in SPLITS]
        axes[0].bar(x + (i - 1.5) * .19, means, .18, yerr=stds,
                    color=colors[i], label=NAMES[i], capsize=2)
        curve = np.array([[epoch["dev_f1"] for epoch in row["models"][kind]["history"]] for row in rows])
        epochs = np.arange(1, curve.shape[1] + 1)
        axes[1].plot(epochs, curve.mean(axis=0), color=colors[i], label=NAMES[i])
        axes[1].fill_between(epochs, curve.mean(axis=0) - curve.std(axis=0),
                             curve.mean(axis=0) + curve.std(axis=0), color=colors[i], alpha=.12)
    axes[0].set_xticks(x, ["New worlds\n2–3 hops", "Held-out pairs\n2–3 hops",
                          "Long paths\n4–6 hops", "Pairs + length\n4–6 hops"])
    axes[0].set_title("Hidden tests (mean ± training-seed SD)")
    axes[1].set_title("Development-set learning curves")
    axes[1].set_xlabel("Training epoch")
    for ax in axes:
        ax.set_ylim(0, 1.05)
        ax.set_ylabel("Macro-F1")
        ax.spines[["top", "right"]].set_visible(False)
        ax.grid(axis="y", alpha=.15)
        ax.set_axisbelow(True)
    axes[1].legend(fontsize=8, loc="lower right")
    fig.suptitle("E1a: learned ordered relation composition · no LLM · 5 training seeds")
    fig.savefig(args.output / "results.png", dpi=180)
    plt.close(fig)
    with gzip.open(args.run / "worlds.json.gz", "rt") as handle:
        worlds = json.load(handle)
    sequences = {name: {tuple(edge[2] for edge in query_path(w)) for w in values}
                 for name, values in worlds.items()}
    coverage = {name: {
        "worlds": len(values), "unique_query_sequences": len(sequences[name]),
        "sequence_overlap_with_train": len(sequences[name] & sequences["train"]),
        "class_counts": [sum(w["label"] == i for w in values) for i in range(3)],
        "depth_counts": {str(d): sum(w["depth"] == d for w in values)
                         for d in sorted({w["depth"] for w in values})},
    } for name, values in worlds.items()}
    (args.output / "coverage.json").write_text(json.dumps(coverage, indent=2) + "\n")
    by_uid = {w["uid"]: w for split in SPLITS for w in worlds[split]}
    failures = []
    for row in rows:
        for kind in ("continuous", "lif"):
            for split in SPLITS:
                for failure in row["models"][kind]["failures"][split][:2]:
                    world = by_uid[failure["uid"]]
                    failures.append({"seed": row["seed"], "model": kind, "split": split,
                                     **failure, "oracle_path": query_path(world)})
    (args.output / "failure_examples.json").write_text(json.dumps(failures, indent=2) + "\n")
    gates = metadata["config"]["gates"]
    gate_results = {}
    for kind in ("continuous", "lif"):
        stats = summary["models"][kind]
        gate_results[kind] = {
            "iid": stats["iid"]["mean_f1"] >= gates["iid_macro_f1"],
            "all_ood": all(stats[s]["mean_f1"] >= gates["each_ood_macro_f1"] for s in SPLITS[1:]),
            "all_diffusion_margins": all(stats[s]["mean_f1"] - summary["models"]["diffusion"][s]["mean_f1"]
                                         >= gates["f1_margin_over_diffusion"] for s in SPLITS),
            "full_E1_acceptance": False,
        }
    (args.output / "gates.json").write_text(json.dumps(gate_results, indent=2) + "\n")
    files = {str(p.relative_to(args.output)): hashlib.sha256(p.read_bytes()).hexdigest()
             for p in sorted(args.output.iterdir()) if p.is_file()}
    manifest = {"freeze_commit": args.freeze_commit, "files_sha256": files,
                "scope": "E1a three-state single-path composition; not complete E1 or general cognition",
                "analysis_numpy": np.__version__, "analysis_matplotlib": matplotlib.__version__}
    (args.output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(json.dumps({"gates": gate_results, "archive": str(args.output)}))


if __name__ == "__main__":
    main()
