"""Locate the residual errors after cold replay of the latest evidence."""

import argparse
from collections import Counter
from itertools import product
import json
from pathlib import Path

import torch

from b_relation_aggregation import evaluate as intervene_terminal_b
from continual_models import ContinualCircuit
from deep_message_trace import verified_archive
from diagnostic_run import ROOT, node_depths, write
from evidence_worlds import EvidenceWorld, ancestors, collate
from r_allocation import read_gzip, save_gzip
from r_retraction_trace import PARENT, PARENT_HASH, cold_world
from retention_run import load_base

DIAGNOSTIC = ROOT / "artifacts/r-retraction-v1"
DIAGNOSTIC_HASH = "5c1ce0047a49ba1b37b9084c9d484559514c2802375a7096984801f3dd9c0546"
COHORTS = ("archived_AB", "fresh_AB", "fresh_BA")


def describe(world, classes):
    labels = world.labels[1]
    target = world.target
    parents = {source for source, dest, _ in world.edges if dest == target}
    relevant_errors = {node for node in ancestors(world) if classes[node] != labels[node]}
    depths = node_depths(world)
    return {
        "target": classes[target], "expected": labels[target],
        "first_wrong_depth": min(depths[node] for node in relevant_errors),
        "wrong_parent_count": len(relevant_errors & parents),
        "wrong_upstream_count": len(relevant_errors - {target}),
        "terminal_relations": [rel for _, dest, rel in world.edges if dest == target and rel >= 2],
    }


@torch.no_grad()
def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    torch.set_num_threads(1)
    torch.use_deterministic_algorithms(True)
    cfg = json.loads((PARENT / "inputs/metadata.json").read_text())["config"]
    cohorts = ((list(cfg["orders"]), cfg["seeds"], cfg["modes"]))
    checkpoints = {(a, b, c): f"workers/{a}-{b}/{c}-stage4.pt" for a, b, c in product(*cohorts)}
    verified_archive(PARENT, PARENT_HASH, ["inputs/metadata.json", *checkpoints.values()])
    verified_archive(DIAGNOSTIC, DIAGNOSTIC_HASH, ["rows.json.gz", "worlds.json.gz"])
    all_rows = read_gzip(DIAGNOSTIC / "rows.json.gz")
    raw = read_gzip(DIAGNOSTIC / "worlds.json.gz")["4"]
    tables = {int(key): tuple(value) for key, value in cfg["rule_family"].items()}
    tables[2] = tuple(cfg["revision_A"])
    prepared = {}
    for name in COHORTS:
        worlds = [EvidenceWorld(**w) for w in raw[name]]
        batches = []
        for offset in range(0, len(worlds), cfg["eval_batch_size"]):
            values = worlds[offset:offset + cfg["eval_batch_size"]]
            cold = [cold_world(w, 1, tables) for w in values]
            inputs, _, _, _ = collate(cold, 1)
            batches.append((offset, values, cold, inputs))
        prepared[name] = batches

    residual = {}
    generator = torch.Generator().manual_seed(9543138)
    for (order, seed, mode), checkpoint in checkpoints.items():
        model = ContinualCircuit(load_base(cfg, seed), seed)
        state = torch.load(PARENT / checkpoint, weights_only=True)
        model.load_state_dict(state)
        model.eval()
        for name in COHORTS:
            key = f"{order}/{seed}/{mode}/4/{name}"
            stored = all_rows[key]
            rows = []
            for offset, values, cold, inputs in prepared[name]:
                classes = model(inputs).argmax(-1).tolist()
                for idx, (world, p) in enumerate(zip(values, classes, strict=True)):
                    witness = stored[offset + idx]
                    actual = world.labels[1][world.target]
                    if world.uid != witness["uid"] or p[world.target] != witness["target"]["cold"][1]:
                        raise ValueError("Stored cold result did not replay")
                    if world.labels[0][world.target] != actual and p[world.target] != actual:
                        rows.append({"uid": world.uid, **describe(world, p)})
                if name != "fresh_BA":
                    cases = [r for r in rows if r["terminal_relations"] == [3]]
                    if cases:
                        _, interventions = intervene_terminal_b(model, cold, 1, tables, generator)
                        by_uid = {r["uid"]: r for r in interventions}
                        for r in cases:
                            match = by_uid.get(r["uid"])
                            if match:
                                r["same_semantics_b_value"] = match["value"]
                                r["random_b_value"] = match["random_value"]
            residual[key] = rows
        if any(not torch.equal(value, state[key]) for key, value in model.state_dict().items()):
            raise ValueError("A checkpoint changed")

    report = {}
    for name in COHORTS:
        rows = [row for key, records in residual.items() if key.endswith("/" + name) for row in records]
        counts = Counter()
        for row in rows:
            counts["cold_errors"] += 1
            counts["all_direct_parents_read_correct"] += row["wrong_parent_count"] == 0
            counts["all_other_ancestors_read_correct"] += row["wrong_upstream_count"] == 0
            counts["terminal_B"] += row["terminal_relations"] == [3]
            if "same_semantics_b_value" in row:
                counts["B_value_matched"] += 1
                counts["B_value_repaired"] += row["same_semantics_b_value"] == row["expected"]
                counts["random_value_repaired"] += row["random_b_value"] == row["expected"]
        report[name] = dict(counts)
    save_gzip(args.output / "residual.json.gz", residual)
    write(args.output / "summary.json", report)
    print(json.dumps(report), flush=True)


if __name__ == "__main__":
    main()
