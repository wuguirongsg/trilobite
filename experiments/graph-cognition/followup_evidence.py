"""Replay frozen follow-up outputs, score the prior timing probe, archive/plot."""

import argparse
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import tarfile

import numpy as np
import torch

from followup import build, predictions, score
from followup_models import FACTORS
from memory_stress import make_stress
from run import batches
import temporal_worlds as temporal
import worlds as relational

ROOT = Path(__file__).resolve().parent
PRIMARY_FREEZE = "7fe91fe32c3220bb60ab60b1c0d37ff2846e4886"
STRESS_FREEZE = "07d6c7a9ffdc0516951ac7f24fcbb782d3868701"


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")


def paired_interval(values):
    x = np.array(values)
    half = 2.776 * x.std(ddof=1) / np.sqrt(len(x))
    return {"per_seed": values, "mean": float(x.mean()),
            "seed_t95": [float(x.mean() - half), float(x.mean() + half)],
            "scope": "five training seeds; fixed test worlds; t-normality approximation"}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if not args.run.is_absolute() or not args.output.is_absolute():
        parser.error("Paths must be absolute")
    torch.set_num_threads(1)
    torch.use_deterministic_algorithms(True)
    metadata = json.loads((args.run / "metadata.json").read_text())
    rows = json.loads((args.run / "results.json").read_text())
    summary = json.loads((args.run / "summary.json").read_text())
    for name, expected in metadata["source_sha256"].items():
        if hashlib.sha256((ROOT / name).read_bytes()).hexdigest() != expected:
            raise ValueError(f"Frozen source changed: {name}")
    with gzip.open(args.run / "data.json.gz", "rt") as handle:
        raw_data = json.load(handle)
    data, cached = {}, {}
    for task, splits in raw_data.items():
        module = temporal if task == "e2a" else relational
        cls = temporal.Episode if task == "e2a" else relational.World
        cacher = temporal.cache if task == "e2a" else batches
        data[task] = {split: [cls(**e) for e in examples] for split, examples in splits.items()}
        cached[task] = {}
        for split, examples in data[task].items():
            if module.fingerprint(examples) != metadata["data_sha256"][task][split]:
                raise ValueError(f"Dataset hash mismatch: {task}/{split}")
            if any(module.oracle(e) != e.label for e in examples):
                raise ValueError(f"Oracle mismatch: {task}/{split}")
            if split not in ("train", "dev"):
                cached[task][split] = cacher(examples, metadata["config"]["batch_size"])
    args.output.mkdir(parents=True, exist_ok=False)
    checks, stress = [], []
    before, after = make_stress()
    before_cache = temporal.cache(before, metadata["config"]["batch_size"])
    after_cache = temporal.cache(after, metadata["config"]["batch_size"])
    for task, results in rows.items():
        expected_variants = set(FACTORS) | ({"gru"} if task == "e2a" else set())
        if [r["seed"] for r in results] != metadata["config"]["seeds"]:
            raise ValueError("Incomplete seeds")
        for row in results:
            if set(row["models"]) != expected_variants:
                raise ValueError("Incomplete factorial cells")
            for variant, result in row["models"].items():
                name = f"{task}-{variant}-{row['seed']}"
                checkpoint = torch.load(args.run / (name + ".pt"), weights_only=True)
                if checkpoint["model"] != name:
                    raise ValueError("Checkpoint identity mismatch")
                model = build(task, variant, metadata["config"])
                model.load_state_dict(checkpoint["state"])
                for split, expected in result["test"].items():
                    actual = predictions(model, cached[task][split])
                    if actual != expected["predictions"]:
                        raise ValueError(f"Replay mismatch: {name}/{split}")
                    checks.append({"model": name, "split": split, "count": len(actual), "matches": True})
                if task == "e2a":
                    examples = data[task]["long_noise"]
                    for mode, expected in result["interventions"].items():
                        actual = predictions(model, cached[task]["long_noise"], mode)
                        if actual != expected["predictions"]:
                            raise ValueError(f"Intervention replay mismatch: {name}/{mode}")
                        checks.append({"model": name, "split": mode, "count": len(actual), "matches": True})
                    known = [e for e in examples if e.label]
                    changed = [temporal.changed_last(e) for e in known]
                    for family, cases in (("original", known), ("changed", changed)):
                        actual = predictions(model, temporal.cache(cases, metadata["config"]["batch_size"]))
                        if actual != result["counterfactual"]["predictions_" + family]:
                            raise ValueError(f"Counterfactual replay mismatch: {name}/{family}")
                        checks.append({"model": name, "split": "counterfactual_" + family,
                                       "count": len(actual), "matches": True})
                    a = score(model, before_cache, before, True)
                    b = score(model, after_cache, after, True)
                    changed_ids = [i for i, (x, y) in enumerate(zip(before, after)) if x.label != y.label]
                    stress.append({"seed": row["seed"], "variant": variant, "before": a, "after": b,
                        "genuine_changes": len(changed_ids), "changed_both_correct": sum(
                            a["predictions"][i] == before[i].label and b["predictions"][i] == after[i].label
                            for i in changed_ids) / len(changed_ids)})
    effects = {}
    comparisons = {
        "voltage_with_spikes": ("spike_mem", "spike_no_mem"),
        "voltage_with_smooth": ("smooth_mem", "smooth_no_mem"),
        "binary_with_voltage": ("spike_mem", "smooth_mem"),
        "binary_without_voltage": ("spike_no_mem", "smooth_no_mem"),
    }
    for split in ("iid", "novel", "long", "novel_long"):
        effects[split] = {}
        for comparison, (a, b) in comparisons.items():
            values = [r["models"][a]["test"][split]["macro_f1"] -
                      r["models"][b]["test"][split]["macro_f1"] for r in rows["e1b"]]
            effect = paired_interval(values)
            low, high = effect["seed_t95"]
            margin = metadata["config"]["decisions"]["e1b_equivalence_margin"]
            effect["equivalent_within_margin"] = low >= -margin and high <= margin
            effects[split][comparison] = effect
    write(args.output / "factor_effects.json", effects)
    write(args.output / "verification.json", {"source_hashes_match": True, "data_hashes_match": True,
        "all_oracle_labels_match": True, "prediction_count": sum(x["count"] for x in checks), "checks": checks})
    write(args.output / "stress_results.json", stress)
    parent_archive = ROOT / "artifacts/e1a-v1/checkpoints.tar.gz"
    baseline_reproduction = []
    if parent_archive.exists():
        with tarfile.open(parent_archive, "r:gz") as parent:
            for seed in metadata["config"]["seeds"]:
                old = torch.load(io.BytesIO(parent.extractfile(f"lif-{seed}.pt").read()), weights_only=True)["state"]
                new = torch.load(args.run / f"e1b-spike_mem-{seed}.pt", weights_only=True)["state"]
                identical = set(old) == set(new) and all(torch.equal(old[k], new[k]) for k in old)
                baseline_reproduction.append({"seed": seed, "same_best_checkpoint_as_E1a": identical})
    write(args.output / "baseline_reproduction.json", baseline_reproduction)
    with gzip.open(args.output / "stress_data.json.gz", "wt") as handle:
        json.dump({"before": [e.to_dict() for e in before], "after": [e.to_dict() for e in after]}, handle)
    write(args.output / "stress_metadata.json", {"freeze_commit": STRESS_FREEZE,
        "specified_protocol": json.loads((ROOT / "memory-stress-protocol.json").read_text()),
        "before_sha256": temporal.fingerprint(before), "after_sha256": temporal.fingerprint(after),
        "source_sha256": hashlib.sha256((ROOT / "memory_stress.py").read_bytes()).hexdigest()})
    for name in ("summary.json", "metadata.json", "data.json.gz"):
        shutil.copyfile(args.run / name, args.output / name)
    for name in ("followup-preregistration.json", "followup-source-verification.json"):
        shutil.copyfile(ROOT / "artifacts" / name, args.output / name)
    with gzip.open(args.output / "results.json.gz", "wb") as handle:
        handle.write((args.run / "results.json").read_bytes())
    with tarfile.open(args.output / "checkpoints.tar.gz", "w:gz") as handle:
        for p in sorted(args.run.glob("*.pt")):
            handle.add(p, arcname=p.name)
    for name in ("followup-confirmation.log", "followup-development.log"):
        with gzip.open(args.output / (name + ".gz"), "wb") as handle:
            handle.write((ROOT / "artifacts" / name).read_bytes())
    gates = {}
    for variant in [*FACTORS, "gru"]:
        conditions = []
        for row in rows["e2a"]:
            conditions.append(row["models"][variant])
        gates[variant] = {
            "each_group_f1": all(summary["tasks"]["e2a"][variant][s]["mean_f1"] >= .8
                                 for s in summary["tasks"]["e2a"][variant]),
            "correction_accuracy": all(np.mean([r["test"][s]["corrections"]["accuracy"] for r in conditions]) >= .8
                                       for s in summary["tasks"]["e2a"][variant]),
            "counterfactual_both": float(np.mean([r["counterfactual"]["both_correct"] for r in conditions])),
            "full_E2_acceptance": False,
        }
    write(args.output / "memory_gates.json", gates)
    os.environ.setdefault("MPLCONFIGDIR", "/private/tmp/trilobite-graph-e1-matplotlib")
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, axes = plt.subplots(1, 2, figsize=(13, 4.8), layout="constrained")
    colors = ["#308293", "#7cb7b2", "#7054aa", "#b18bc6", "#cc8f36"]
    for ax, task in zip(axes, ("e1b", "e2a")):
        variants = list(summary["tasks"][task])
        splits = list(summary["tasks"][task][variants[0]])
        x = np.arange(len(splits))
        width = .8 / len(variants)
        for i, variant in enumerate(variants):
            vals = [summary["tasks"][task][variant][s]["mean_f1"] for s in splits]
            std = [summary["tasks"][task][variant][s]["std_f1"] for s in splits]
            ax.bar(x + (i - (len(variants) - 1) / 2) * width, vals, width * .94,
                   yerr=std, capsize=2, color=colors[i], label=variant)
        ax.set_xticks(x, [s.replace("_", "\n") for s in splits])
        ax.set_ylim(0, 1.06)
        ax.set_ylabel("Macro-F1 (mean ± seed SD)")
        ax.spines[["top", "right"]].set_visible(False)
        ax.grid(axis="y", alpha=.15)
        ax.set_axisbelow(True)
        ax.set_title("E1b: controlled relation computation" if task == "e1b" else "E2a: streamed current-state memory")
    handles, labels = axes[1].get_legend_handles_labels()
    readable = {"smooth_mem": "Smooth + voltage", "smooth_no_mem": "Smooth, voltage=0",
                "spike_mem": "Spikes + voltage", "spike_no_mem": "Spikes, voltage=0", "gru": "GRU"}
    fig.legend(handles, [readable[label] for label in labels], fontsize=9, ncol=5,
               loc="lower center", bbox_to_anchor=(.5, -.07))
    fig.savefig(args.output / "results.png", dpi=180, bbox_inches="tight")
    plt.close(fig)
    files = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in args.output.iterdir() if p.is_file()}
    write(args.output / "manifest.json", {"primary_freeze": PRIMARY_FREEZE, "stress_freeze": STRESS_FREEZE,
                                         "files_sha256": files})
    print(json.dumps({"verified_predictions": sum(x["count"] for x in checks), "checks": len(checks),
                      "checkpoints": len(list(args.run.glob('*.pt'))), "archive": str(args.output)}), flush=True)


if __name__ == "__main__":
    main()
