"""Separate persistent-state effects from composition errors after retraction."""

import argparse
from dataclasses import replace
from itertools import product
import json
from pathlib import Path

import torch

import diagnostic_worlds as diagnostic
from deep_message_trace import verified_archive
from diagnostic_run import ROOT, write
from evidence_worlds import EvidenceWorld, collate
import retention_worlds as rules
from r_allocation import inputs_key, read_gzip, save_gzip
from retention_run import load_base
from continual_models import ContinualCircuit

PARENT = ROOT / "artifacts/r-allocation-v1"
PARENT_HASH = "c14f2c04182f74d2992296c002f17433f7342d182f3daea669caff116f2289e4"
MODES = ("history", "idle", "cold", "source", "gates", "both")


def cold_world(world, phase, tables):
    initial = world.events[:world.query_times[0]]
    observed = {node: value for node, value in world.events[:world.query_times[phase]] if node >= 0}
    if sorted(node for node, _ in initial if node >= 0) != sorted(world.sources):
        raise ValueError("Cold replay requires each source to appear once before first query")
    events = [[node, observed[node]] if node >= 0 else [node, 0] for node, _ in initial]
    result = replace(world, events=events, query_times=[len(events)] * 3)
    truth = world.labels[phase]
    if (rules.oracle(result, len(events), tables) != truth or
            rules.reference(result, len(events), tables) != truth):
        raise ValueError("Cold reconstruction differs from full-history truth")
    return replace(result, labels=[truth] * 3)


def phase_inputs(values, tables):
    result = []
    for phase in range(3):
        ordinary, _, _, _ = collate(values, phase)
        idle = []
        for world in values:
            tick = world.query_times[phase]
            events = world.events[:tick] + [[-1, 0]] * 8
            idle.append(replace(world, events=events, query_times=[len(events)] * 3))
        idle_inputs, _, _, _ = collate(idle, 0)
        cold, _, _, _ = collate([cold_world(w, phase, tables) for w in values], 0)
        result.append((ordinary, idle_inputs, cold, *reset_masks(ordinary, values)))
    return result


def reset_masks(inputs, worlds):
    n = inputs["n"]
    first = torch.tensor([world.query_times[0] for world in worlds]).repeat_interleave(n)
    events = inputs["events"].transpose(0, 1).reshape(-1, inputs["nodes"], 4)
    dirty = torch.zeros(inputs["nodes"], dtype=torch.bool)
    sources, gates = [], []
    for tick, obs in enumerate(events):
        # Mark only the causal waves from evidence updates after the first answer.
        root = obs.any(dim=1) & (tick >= first)
        received = torch.zeros(inputs["nodes"], dtype=torch.long)
        received.index_add_(0, inputs["dst"], dirty[inputs["src"]].long())
        downstream = received > 0
        if torch.any(downstream & root):
            raise ValueError("Expected updates only at source nodes")
        sources.append(root)
        gates.append(downstream)
        dirty = root | downstream
    return torch.stack(sources), torch.stack(gates)


def reset_forward(model, inputs, reset):
    ticks = iter(reset)

    def change_hidden(_, args):
        features, old = args
        mask = next(ticks)
        return features, torch.where(mask[:, None], torch.zeros_like(old), old)

    hook = model.core.cell.register_forward_pre_hook(change_hidden)
    try:
        output = model(inputs)
    finally:
        hook.remove()
    if next(ticks, None) is not None:
        raise ValueError("A recurrent update was not intercepted")
    return output


def measure(model, values, prepared, archive):
    predictions = {mode: [] for mode in MODES}
    for phase, (inputs, idle, cold, source_mask, gate_mask) in enumerate(prepared):
        history = model(inputs)
        cold_logits = model(cold)
        idle_logits = model(idle)
        if not torch.equal(history, idle_logits):
            raise ValueError("Waiting changed a query expected to have settled")
        if phase == 0 and not torch.equal(history, cold_logits):
            raise ValueError("Cold replay changed the initial query")
        logits = {"history": history, "idle": idle_logits, "cold": cold_logits}
        for name, mask in (("source", source_mask), ("gates", gate_mask), ("both", source_mask | gate_mask)):
            altered = reset_forward(model, inputs, mask)
            affected = (source_mask | gate_mask).any(dim=0).reshape(inputs["batch"], inputs["n"])
            if not torch.equal(history[~affected], altered[~affected]):
                raise ValueError(f"Out-of-path logits changed under {name}")
            logits[name] = altered
        for name, value in logits.items():
            classes = value.argmax(-1).tolist()
            if archive is not None and name == "history" and classes != [row[phase] for row in archive]:
                raise ValueError("Original output differs from saved R predictions")
            predictions[name].append(classes)
    rows = []
    for row, world in enumerate(values):
        truth = [label[world.target] for label in world.labels]
        memory = [label[world.memory] for label in world.labels]
        rows.append({
            "uid": world.uid, "target_truth": truth, "memory_truth": memory,
            "target": {k: [p[row][world.target] for p in ticks] for k, ticks in predictions.items()},
            "memory": {k: [p[row][world.memory] for p in ticks] for k, ticks in predictions.items()},
        })
    return rows


def summarize(rows):
    changed = [r for r in rows if r["target_truth"][0] != r["target_truth"][1]]
    unchanged = [r for r in rows if r["target_truth"][0] == r["target_truth"][1]]

    def outcomes(values, mode):
        return [r["target"][mode][1] == r["target_truth"][1] for r in values]

    old = outcomes(changed, "history")
    cold = outcomes(changed, "cold")
    scores = {}
    for mode in MODES:
        found = outcomes(changed, mode)
        scores[mode] = {
            "changed_withdraw_correct": sum(found), "changed_withdraw_total": len(changed),
            "unchanged_withdraw_correct": sum(outcomes(unchanged, mode)),
            "unchanged_withdraw_total": len(unchanged),
            "fixed_changed": sum(not a and b for a, b in zip(old, found, strict=True)),
            "spoiled_changed": sum(a and not b for a, b in zip(old, found, strict=True)),
            "restored_correct": sum(r["target"][mode][2] == r["target_truth"][2] for r in rows),
            "all_six": sum(r["target"][mode] == r["target_truth"] and r["memory"][mode] == r["memory_truth"]
                           for r in rows),
            "worlds": len(rows),
        }
    return {"modes": scores,
            "changed_both_wrong": sum(not a and not b for a, b in zip(old, cold, strict=True)),
            "changed_kept_old_class": sum(r["target"]["history"][1] == r["target_truth"][0] for r in changed)}


def make_groups(cfg, data):
    old = {int(k): tuple(v) for k, v in cfg["rule_family"].items()}
    revision = {**old, 2: tuple(cfg["revision_A"])}
    fresh = {}
    seen = {inputs_key(EvidenceWorld(**w)) for values in data.values() for w in values}
    for name, seed, n, predicates, pattern in (
        ("fresh_AB", 9543101, 64, [2, 3], "A_B"),
        ("fresh_BA", 9543102, 64, [2, 3], "B_A"),
        ("fresh_B", 9543103, 48, [3], "old_B"),
    ):
        values = diagnostic.split(seed, n, [4], predicates, old, name,
                                  secondary_tables=revision, pattern=pattern)
        for item in values:
            key = inputs_key(item)
            if key in seen:
                raise ValueError("Evaluation input overlaps earlier inputs")
            seen.add(key)
        fresh[name] = values

    tables = {3: old, 4: revision}
    groups = {
        stage: {
            "archived_AB": [EvidenceWorld(**w) for w in data[
                "deep_cross/AB" if stage == 3 else "corrected_deep/AB"]],
            "archived_B": [EvidenceWorld(**w) for w in data["long/B"]],
            **{name: [rules.relabel(w, tables[stage]) for w in values] for name, values in fresh.items()},
        }
        for stage in tables
    }
    for stage, sections in groups.items():
        for values in sections.values():
            for world in values:
                for phase, tick in enumerate(world.query_times):
                    if (rules.oracle(world, tick, tables[stage]) != world.labels[phase] or
                            rules.reference(world, tick, tables[stage]) != world.labels[phase]):
                        raise ValueError("Rule solver disagreement")
    return groups, tables


@torch.no_grad()
def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    torch.set_num_threads(1)
    torch.use_deterministic_algorithms(True)

    cfg = json.loads((PARENT / "inputs/metadata.json").read_text())["config"]
    jobs = list(product(cfg["orders"], cfg["seeds"]))
    records = {key: f"workers/{key[0]}-{key[1]}/results.json.gz" for key in jobs}
    checkpoints = {(order, seed, mode, stage): f"workers/{order}-{seed}/{mode}-stage{stage}.pt"
                   for order, seed in jobs for mode, stage in product(cfg["modes"], (3, 4))}
    verified_archive(PARENT, PARENT_HASH, ["inputs/metadata.json", "inputs/data.json.gz",
                                         *records.values(), *checkpoints.values()])
    groups, tables = make_groups(cfg, read_gzip(PARENT / "inputs/data.json.gz"))
    batch_size = cfg["eval_batch_size"]
    prepared = {}
    for stage, sections in groups.items():
        for name, listing in sections.items():
            batches = [listing[i:i + batch_size] for i in range(0, len(listing), batch_size)]
            prepared[stage, name] = [(batch, phase_inputs(batch, tables[stage])) for batch in batches]
    args.output.mkdir(parents=True, exist_ok=False)
    all_rows, summary = {}, {}
    for order, seed in jobs:
        archived = read_gzip(PARENT / records[order, seed])["models"]
        for mode, stage in product(cfg["modes"], (3, 4)):
            model = ContinualCircuit(load_base(cfg, seed), seed)
            checkpoint = torch.load(PARENT / checkpoints[order, seed, mode, stage], weights_only=True)
            model.load_state_dict(checkpoint)
            model.eval()
            source = archived[mode]["checkpoints"][str(stage)]["new"]
            for name in groups[stage]:
                prior = ("deep_cross/AB" if stage == 3 else "corrected_deep/AB") if name == "archived_AB" else (
                    "long/B" if name == "archived_B" else None)
                rows = []
                for index, (batch, inputs) in enumerate(prepared[stage, name]):
                    offset = index * batch_size
                    archive = source[prior]["predictions"][offset:offset + len(batch)] if prior else None
                    rows.extend(measure(model, batch, inputs, archive))
                key = f"{order}/{seed}/{mode}/{stage}/{name}"
                all_rows[key] = rows
                summary[key] = summarize(rows)
            if any(not torch.equal(value, checkpoint[key]) for key, value in model.state_dict().items()):
                raise ValueError("Frozen checkpoint changed")
        print(f"{order} seed={seed} verified", flush=True)
    save_gzip(args.output / "rows.json.gz", all_rows)
    save_gzip(args.output / "worlds.json.gz", {stage: {g: [w.to_dict() for w in values]
                  for g, values in groups[stage].items()} for stage in groups})
    write(args.output / "summary.json", summary)


if __name__ == "__main__":
    main()
