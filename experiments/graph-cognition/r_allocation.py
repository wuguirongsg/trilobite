"""Fixed-budget R comparison across two learning orders."""

import argparse
import gzip
import json
from pathlib import Path
import subprocess
from unittest.mock import patch

import torch

import diagnostic_worlds
import evidence_worlds as worlds
import retention_run as previous
import retention_worlds as tasks
from b_message_supervision import inputs_key
from continual_evaluate import stats, summarize
from continual_memory import stream
from continual_models import ContinualCircuit
from deep_message_trace import verified_archive
from evidence_run import score, write
from message_intervention import PARENT, PARENT_HASH
from retention_memory import FeedbackMemory
from retention_train import anchors, optimizer_for, train_chunk

ROOT = previous.ROOT
BASE = previous.BASE
MODES = ("equal", "focused")
PREDICATES = {"A": 2, "B": 3, "C": 4, "A2": 2}
SOURCES = (*previous.SOURCES, "protocol-r-allocation.json", "r_allocation.py",
           "b_message_supervision.py", "diagnostic_worlds.py", "deep_message_trace.py",
           "message_intervention.py", "diagnostic_run.py")
PARENT_RETENTION = ROOT / "artifacts/retention-v1"
RETENTION_HASH = "a6af099e5d8b490cc03f2f6c64d1d54d961f1a3050b3fe7ab6d8f818799fe08c"


def config():
    inherited = json.loads((ROOT / "protocol-retention.json").read_text())
    allocation = json.loads((ROOT / "protocol-r-allocation.json").read_text())
    return {**inherited, **allocation, "modes": MODES}


def digest(path):
    return previous.digest(path)


def save_gzip(path, value):
    with gzip.GzipFile(path, mode="wb", mtime=0) as stream:
        stream.write(json.dumps(value, separators=(",", ":")).encode())


def read_gzip(path):
    with gzip.open(path, "rt") as stream:
        return json.load(stream)


def make_data(cfg):
    old = {int(key): tuple(value) for key, value in cfg["rule_family"].items()}
    revised = {**old, 2: tuple(cfg["revision_A"])}
    earlier, earlier_revised = tasks.rules(cfg["rule_seed"])
    earlier_maps = set(earlier.values()) | set(earlier_revised.values()) | set(tasks.RULE_POOL)
    changed_maps = {old[key] for key in (2, 3, 4)} | {revised[2]}
    if len(changed_maps) != 4 or earlier_maps & changed_maps:
        raise ValueError("Expected a new family of four distinct maps")
    result = {}
    for index, (task, predicate) in enumerate(PREDICATES.items()):
        final = task == "A2"
        result["train/" + task] = tasks.split(
            cfg["train_seed"] + index, cfg["train_count"], [2, 3], [predicate],
            revised if final else old, "r/train/" + task, contrast=old if final else None,
        )
        if final:
            continue
        for name, depths in (("test", [2, 3]), ("long", [4])):
            key = name + "/" + task
            result[key] = tasks.split(
                cfg[name + "_seed"] + index, cfg[name + "_count"], depths, [predicate],
                old, "r/" + key, secondary_tables=revised if task == "A" else None,
            )
    for name in ("test", "long"):
        result[name + "/A2"] = [tasks.relabel(w, revised) for w in result[name + "/A"]]
    for index, pair in enumerate(("AB", "BC", "CA")):
        result["cross/" + pair] = tasks.split(
            cfg["cross_seed"] + index, cfg["cross_count"], [2, 3],
            [PREDICATES[c] for c in pair], old, "r/cross/" + pair,
            secondary_tables=revised if "A" in pair else None,
        )
        result["corrected_cross/" + pair] = [tasks.relabel(w, revised) for w in result["cross/" + pair]]
    result["deep_cross/AB"] = diagnostic_worlds.split(
        cfg["deep_cross_seed"], cfg["deep_cross_count"], [4], [2, 3], old, "r/deep/AB",
        secondary_tables=revised, pattern="A_B",
    )
    result["corrected_deep/AB"] = [tasks.relabel(w, revised) for w in result["deep_cross/AB"]]
    return result, old, revised


def audited_data(cfg):
    result, old, revised = make_data(cfg)
    archived = read_gzip(PARENT_RETENTION / "data.json.gz")
    historical_keys = {inputs_key(worlds.EvidenceWorld(**w)) for values in archived.values() for w in values}
    historical_keys.update(inputs_key(worlds.EvidenceWorld(**w))
                           for values in read_gzip(PARENT / "diagnostic/data.json.gz").values() for w in values)
    seen = set()
    flags, coverage = {}, {}
    for key, values in result.items():
        part, task = key.split("/")
        corrected = task == "A2" or part.startswith("corrected")
        tables = revised if corrected else old
        paired = corrected and part != "train"
        masks = []
        for world in values:
            fingerprint = inputs_key(world)
            if not paired:
                if fingerprint in historical_keys or fingerprint in seen:
                    raise ValueError(f"Duplicate graph inputs: {key}")
                seen.add(fingerprint)
            for phase, tick in enumerate(world.query_times):
                if (tasks.reference(world, tick, tables) != world.labels[phase] or
                        tasks.oracle(world, tick, tables) != world.labels[phase]):
                    raise ValueError(f"Truth mismatch: {key}")
            if part == "train":
                if len({r for _, _, r in world.edges if r >= 2}) != 1:
                    raise ValueError("A training graph contains multiple new relations")
                continue
            mask = []
            active = sorted({r for _, _, r in world.edges if r >= 2})
            for phase, tick in enumerate(world.query_times):
                truth = world.labels[phase][world.target]
                changed = [tasks.oracle(world, tick, {**tables, r: tables[0]})[world.target] != truth
                           for r in active]
                mask.append((any(changed), all(changed)))
            masks.append(mask)
        if part == "train":
            continue
        flags[key] = masks
        count = sum(w[0][1] for w in masks)
        minimum = (cfg["deep_joint_sensitive_min"] if "deep" in part else
                   cfg["diagnostic_worlds_min"]["cross" if "cross" in part else part])
        if count < minimum:
            raise ValueError(f"{key} initial joint-sensitive coverage {count} below {minimum}")
        coverage[key] = {"worlds": len(values), "joint_sensitive_initial": count, "minimum": minimum}
    for part in ("test", "long", "cross", "deep_cross"):
        originals = (("A", "A2"),) if part in ("test", "long") else (
            ((pair, pair) for pair in ("AB", "BC", "CA")) if part == "cross" else (("AB", "AB"),)
        )
        revised_part = {"test": "test", "long": "long", "cross": "corrected_cross",
                        "deep_cross": "corrected_deep"}[part]
        for a, b in originals:
            left = result[part + "/" + a]
            right = result[revised_part + "/" + b]
            if [inputs_key(w) for w in left] != [inputs_key(w) for w in right]:
                raise ValueError("Revision input pair differs")
            if part in ("test", "long"):
                changed = sum(any(x[u.target] != y[v.target] for x, y in zip(u.labels, v.labels, strict=True))
                              for u, v in zip(left, right, strict=True))
                if changed < cfg["learning_gates"]["correction_worlds_min"]:
                    raise ValueError(f"{part}: insufficient inputs affected by revision")
    return result, flags, coverage


def prepare(output):
    cfg = config()
    verified_archive(PARENT_RETENTION, RETENTION_HASH, ["data.json.gz"])
    verified_archive(PARENT, PARENT_HASH, ["diagnostic/data.json.gz"])
    meta = {
        "git_head": subprocess.check_output(["rtk", "proxy", "git", "rev-parse", "HEAD"], text=True, cwd=ROOT).strip(),
        "source_sha256": {name: digest(ROOT / name) for name in SOURCES},
        "base_sha256": {name: digest(BASE / name) for name in
                        ["data.json.gz", "metadata.json", "gates.json", *[
                            f"softmax_mixed-{seed}.pt" for seed in cfg["seeds"]]]},
        "config": cfg, "torch_version": torch.__version__,
    }
    previous.validate_sources(meta)
    data, flags, coverage = audited_data(cfg)
    output.mkdir(parents=True, exist_ok=False)
    save_gzip(output / "data.json.gz", {key: [v.to_dict() for v in values] for key, values in data.items()})
    save_gzip(output / "sensitivity.json.gz", flags)
    write(output / "coverage.json", coverage)
    meta["dataset_sha256"] = {name: digest(output / name) for name in
                              ("data.json.gz", "sensitivity.json.gz", "coverage.json")}
    write(output / "metadata.json", meta)
    print(json.dumps(coverage), flush=True)


def assess(model, data, cached, flags, stage):
    parts = ["test", "long"]
    if stage == 3:
        parts.extend(("cross", "deep_cross"))
    if stage == 4:
        parts.extend(("corrected_cross", "corrected_deep"))
    values = {}
    for group in data:
        if group.split("/")[0] not in parts:
            continue
        entry = score(model, cached[group], data[group])
        any_true, joint_true = [], []
        for world, predicted, row in zip(data[group], entry["predictions"], flags[group], strict=True):
            for phase, (any_changed, all_changed) in enumerate(row):
                right = predicted[phase][world.target] == world.labels[phase][world.target]
                if any_changed:
                    any_true.append(right)
                if all_changed:
                    joint_true.append(right)
        entry.update(sensitive_accuracy=sum(any_true) / len(any_true),
                     joint_sensitive_accuracy=sum(joint_true) / len(joint_true),
                     sensitive_queries=len(any_true), joint_sensitive_queries=len(joint_true))
        values[group] = entry
    return {"new": values, "old": {}}


def save_checkpoint(path, model):
    torch.save(model.clone_state(), path)


def train_trajectory(order, mode, seed, cfg, data, cached, flags, old, old_cached, directory):
    torch.manual_seed(seed)
    model = ContinualCircuit(previous.load_base(cfg, seed), seed)
    memory = FeedbackMemory(cfg["memory_quota"], cfg["memory_bytes"], cfg["memory_seed"] + seed)
    for item in anchors(old["train_mixed"], cfg["anchor_seed"]):
        memory.add(item)
    receipts = {}
    path_for = lambda stage: directory / f"{mode}-stage{stage}.pt"
    save_checkpoint(path_for(0), model)
    checkpoints = {"0": assess(model, data, cached, flags, 0)}
    for stage, task in enumerate(order, 1):
        family, version = ("A", 2) if task == "A2" else (task, 1)
        predicate = PREDICATES[task]
        invalidated = memory.invalidate(family, version) if version == 2 else 0
        if version == 2 and (invalidated != cfg["memory_quota"] or memory.buckets[family]):
            raise ValueError("Prior A labels were not fully invalidated")
        optimizer = optimizer_for(model, "relation_all", cfg, predicate)
        before = {name: p.clone() for name, p in model.state_dict().items()}
        active_names = {name for name, p in model.named_parameters() if p.requires_grad}
        if active_names != {f"new_relations.{predicate-2}", f"new_bias.{predicate-2}"}:
            raise ValueError("Unexpected trainable parameters")
        orderset = stream(data["train/" + task], family, version,
                          cfg["order_seed"] + list(PREDICATES).index(task))
        chunk_config = {**cfg, "steps_per_feedback_batch": cfg["steps_per_batch"][mode][task]}
        traces = []
        for offset in range(0, len(orderset), cfg["batch_size"]):
            batch = orderset[offset:offset + cfg["batch_size"]]
            rng = cfg["memory_seed"] + 1000000 + seed * 10000 + stage * 1000 + offset
            memory.sample_rng.seed(rng)
            samples = []

            def sample(count, prior_sample=memory.sample):
                values = prior_sample(count)
                samples.append([[v["family"], v["version"], v["origin_uid"], v["phase"]] for v in values])
                return values

            with patch.object(memory, "sample", sample):
                trace = train_chunk(model, optimizer, "relation_all", batch, memory, chunk_config)
            trace["samples"] = samples
            traces.append(trace)
        if any(not torch.equal(value, before[name]) for name, value in model.state_dict().items()
               if name not in active_names):
            raise ValueError("Inactive parameters changed")
        receipts[task] = {"traces": traces, "feedback": len(orderset), "invalidated": invalidated,
                          "steps": sum(len(trace["loss"]) for trace in traces)}
        save_checkpoint(path_for(stage), model)
        checkpoints[str(stage)] = assess(model, data, cached, flags, stage)
        print(f"seed={seed} mode={mode} stage={task} steps={receipts[task]['steps']}", flush=True)
    final_old = previous.final_old(model, old_cached, old)
    if sum(v["steps"] for v in receipts.values()) != 576 or sum(v["feedback"] for v in receipts.values()) != 2304:
        raise ValueError("Incorrect total training budget")
    verify = ContinualCircuit(previous.load_base(cfg, seed), seed)
    for stage in range(5):
        verify.load_state_dict(torch.load(path_for(stage), weights_only=True))
        if assess(verify, data, cached, flags, stage) != checkpoints[str(stage)]:
            raise ValueError("Stage checkpoint replay differed")
    if previous.final_old(verify, old_cached, old) != final_old:
        raise ValueError("J7 checkpoint replay differed")
    return {"checkpoints": checkpoints, "receipts": receipts, "final_old": final_old,
            "checkpoint_replay": True}


def check_matched(a, b, order, cfg):
    for task in order:
        traces_a = a["receipts"][task]["traces"]
        traces_b = b["receipts"][task]["traces"]
        for x, y in zip(traces_a, traces_b, strict=True):
            for key in ("uids", "phases", "truth", "memory_count", "memory_bytes"):
                if x[key] != y[key]:
                    raise ValueError(f"Exposure or memory changed: {key}")
            shortest = min(len(x["samples"]), len(y["samples"]))
            if x["samples"][:shortest] != y["samples"][:shortest]:
                raise ValueError("Shared replay prefix differs")
            for samples in (x["samples"], y["samples"]):
                if any(len(s) != cfg["batch_size"] for s in samples):
                    raise ValueError("Replay exposure count differs")
                if task == "A2" and any(row[0] == "A" and row[1] != 2 for s in samples for row in s):
                    raise ValueError("Obsolete A label in replay")


def run(prepared, out, name, seed):
    meta = json.loads((prepared / "metadata.json").read_text())
    previous.validate_sources(meta)
    cfg = config()
    if json.loads(json.dumps(cfg)) != meta["config"]:
        raise ValueError("Protocol changed after preparation")
    if any(digest(prepared / n) != v for n, v in meta["dataset_sha256"].items()):
        raise ValueError("Prepared inputs changed")
    order = cfg["orders"][name]
    data = {g: [worlds.EvidenceWorld(**row) for row in seq]
            for g, seq in read_gzip(prepared / "data.json.gz").items()}
    flags = read_gzip(prepared / "sensitivity.json.gz")
    old = previous.load_old(True)
    cached = {g: worlds.cache(data[g], cfg["eval_batch_size"]) for g in flags}
    old_cached = {g: worlds.cache(v, cfg["eval_batch_size"]) for g, v in old.items()
                  if not g.startswith("train_")}
    out.mkdir(parents=True, exist_ok=False)
    modes = {m: train_trajectory(order, m, seed, cfg, data, cached, flags, old, old_cached, out)
             for m in MODES}
    check_matched(modes["equal"], modes["focused"], order, cfg)
    for group in (*previous.j7.GROUPS, *previous.j7.PAIRS):
        report = "test" if group in previous.j7.GROUPS else "pair_predictions"
        if modes["equal"]["final_old"][report][group] != modes["focused"]["final_old"][report][group]:
            raise ValueError("No-new-relation predictions changed across allocations")
    save_gzip(out / "results.json.gz", {"seed": seed, "order": name, "models": modes})
    print(f"complete {name} seed={seed}", flush=True)


def gates(summary, order, cfg):
    limits = cfg["learning_gates"]
    old = previous.j7.gates(summary["old_full"], {**cfg, "variants": MODES})
    result = {}
    for mode, data in summary["models"].items():
        checkpoints = data["checkpoints"]
        stages = {task: str(index) for index, task in enumerate(order, 1)}

        def lookup(stage, group):
            return checkpoints[stage]["new"][group]

        def good(stage, group, cross=False):
            entry = lookup(stage, group)
            sensitive = entry["joint_sensitive_accuracy" if cross else "sensitive_accuracy"]
            return (entry["target_f1"]["mean"] >= limits["target_f1"] and
                    entry["six_correct"]["mean"] >= limits["six_correct"] and
                    min(entry[k]["min"] for k in ("target_f1", "six_correct")) >= limits["seed_floor"] and
                    sensitive["mean"] >= limits["cross_sensitive" if cross else "sensitive"] and
                    sensitive["min"] >= limits["seed_floor"])

        checks = {}
        governing = set()
        for task, stage in stages.items():
            for part in ("test", "long"):
                group = f"{part}/{task}"
                checks[f"acquire/{group}"] = good(stage, group)
                governing.add((stage, group))
                if task != "A":
                    checks[f"final/{group}"] = good("4", group)
                    governing.add(("4", group))
                start = lookup(stage, group)["six_correct"]["per_seed"]
                for end in range(int(stage) + 1, 4 if task == "A" else 5):
                    finish = lookup(str(end), group)["six_correct"]["per_seed"]
                    checks[f"retention/{group}/stage{end}"] = all(
                        a - b <= limits["forgetting_max"] + 1e-12
                        for a, b in zip(start, finish, strict=True)
                    )
            if task != "A2":
                group = f"test/{task}"
                begin = lookup("0", group)["sensitive_accuracy"]["per_seed"]
                acquired = lookup(stage, group)["sensitive_accuracy"]["per_seed"]
                delta = [after - before for before, after in zip(begin, acquired, strict=True)]
                checks[f"gain/{task}"] = (sum(delta) / len(delta) >= limits["gain"] and
                                         sum(v > 0 for v in delta) >= limits["positive_seeds"])
        for stage, part, deep in (("3", "cross", "deep_cross"),
                                  ("4", "corrected_cross", "corrected_deep")):
            for group in (f"{part}/AB", f"{part}/BC", f"{part}/CA", f"{deep}/AB"):
                checks[f"composition/{group}"] = good(stage, group, True)
                governing.add((stage, group))
        for stage, group in sorted(governing):
            for metric in ("withdraw_changed_accuracy", "restore_accuracy"):
                value = lookup(stage, group)[metric]
                checks[f"{metric}/{stage}/{group}"] = (
                    value is not None and value["mean"] >= cfg["basic_gates"]["mean_" + metric] and
                    value["min"] >= limits["seed_floor"]
                )
        for part, item in data["correction"].items():
            checks[f"correction/{part}"] = (
                item["changed_worlds"] >= limits["correction_worlds_min"] and item["after"] is not None and
                item["after"]["mean"] >= limits["correction_accuracy"] and
                item["after"]["min"] >= limits["seed_floor"] and item["gain"]["mean"] >= limits["gain"] and
                sum(v > 0 for v in item["gain"]["per_seed"]) >= limits["positive_seeds"]
            )
        checks["J7_regression"] = old[mode]["passes"]
        result[mode] = {"passes": all(checks.values()), "checks": checks,
                        "failures": [name for name, passed in checks.items() if not passed]}
    return result


def summarize_run(prepared, workers, output):
    cfg = config()
    data = {g: [worlds.EvidenceWorld(**r) for r in values]
            for g, values in read_gzip(prepared / "data.json.gz").items()}
    suites, checks, benefit = {}, {}, {}
    for order, stages in cfg["orders"].items():
        rows = [read_gzip(workers / f"{order}-{seed}" / "results.json.gz") for seed in cfg["seeds"]]
        if [r["seed"] for r in rows] != cfg["seeds"] or any(r["order"] != order for r in rows):
            raise ValueError("Trajectory identity mismatch")
        for row in rows:
            check_matched(row["models"]["equal"], row["models"]["focused"], stages, cfg)
            if not all(detail["checkpoint_replay"] for detail in row["models"].values()):
                raise ValueError("Replay verification missing")
        summary = summarize(rows, data, cfg)
        suites[order] = summary
        checks[order] = gates(summary, stages, cfg)

        def deep(stage, group, mode):
            return summary["models"][mode]["checkpoints"][stage]["new"][group]["six_correct"]["per_seed"]

        pooled = {mode: [(a + b) / 2 for a, b in zip(deep("3", "deep_cross/AB", mode),
                                                   deep("4", "corrected_deep/AB", mode), strict=True)]
                  for mode in MODES}
        gain = stats([a - b for a, b in zip(pooled["focused"], pooled["equal"], strict=True)])
        positive = sum(v > 0 for v in gain["per_seed"])
        benefit[order] = {**gain, "positive_seeds": positive, "passes":
                          gain["mean"] >= cfg["focused_gain"] and positive >= cfg["focused_positive_seeds"]}
    overall = {mode: all(checks[order][mode]["passes"] for order in cfg["orders"]) for mode in MODES}
    verdict = {"r_pass": overall, "eligible_for_e": any(overall.values()),
               "focused_gain": benefit,
               "focused_advantage_validated": overall["focused"] and all(v["passes"] for v in benefit.values()),
               "detailed_gates": checks}
    output.mkdir(parents=True, exist_ok=False)
    write(output / "summary.json", suites)
    write(output / "verdict.json", verdict)
    print(json.dumps({k: v for k, v in verdict.items() if k != "detailed_gates"}), flush=True)


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="action", required=True)
    setup = sub.add_parser("prepare")
    setup.add_argument("--output", type=Path, required=True)
    work = sub.add_parser("run")
    work.add_argument("--prepared", type=Path, required=True)
    work.add_argument("--output", type=Path, required=True)
    work.add_argument("--order", choices=tuple(config()["orders"]), required=True)
    work.add_argument("--seed", type=int, choices=config()["seeds"], required=True)
    summary = sub.add_parser("summarize")
    summary.add_argument("--prepared", type=Path, required=True)
    summary.add_argument("--workers", type=Path, required=True)
    summary.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    torch.set_num_threads(1)
    torch.use_deterministic_algorithms(True)
    if args.action == "prepare":
        prepare(args.output)
    elif args.action == "run":
        run(args.prepared, args.output, args.order, args.seed)
    else:
        summarize_run(args.prepared, args.workers, args.output)


if __name__ == "__main__":
    main()
