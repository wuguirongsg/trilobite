"""Change one message per run along the deep A-to-B development path."""

import argparse
from collections import defaultdict, deque
import gzip
import json
from pathlib import Path

import torch

from diagnostic_run import ROOT, digest, model_from, node_depths, write
from evidence_worlds import EvidenceWorld, collate
from message_intervention import PARENT, PARENT_HASH, forward, last_updates, normalize, random_control

PRIOR = ROOT / "artifacts/message-intervention-v1"
PRIOR_HASH = "967c7f1b1cd9bfe5691c3d56857220177a0ecbfd85077348557c1cecfe5ed5b3"


def reachable(start, outgoing):
    found = {start}
    pending = [start]
    while pending:
        node = pending.pop()
        for _, destination, _, _ in outgoing[node]:
            if destination not in found:
                pending.append(destination)
                found.add(destination)
    return found


def path(start, goal, outgoing):
    pending = deque([(start, [])])
    seen = {start}
    while pending:
        node, edges = pending.popleft()
        if node == goal:
            return edges
        for edge in sorted(outgoing[node]):
            if edge[1] not in seen:
                seen.add(edge[1])
                pending.append((edge[1], [*edges, edge]))
    raise ValueError("Expected directed A-to-B path")


def baseline_key(row):
    return row["seed"], row["group"], row["uid"], row["phase"]


def tally(rows):
    counts = {"cases": len(rows), "baseline_wrong": sum(r["baseline"] != r["truth"] for r in rows)}
    for condition in ("same", "random"):
        repairs = sum(r["baseline"] != r["truth"] and r[condition] == r["truth"] for r in rows)
        spoils = sum(r["baseline"] == r["truth"] and r[condition] != r["truth"] for r in rows)
        counts[condition] = {"repair": repairs, "spoil": spoils, "net": repairs - spoils}
    return counts


def evaluate(model, worlds, phase, generator):
    inputs, _, _, _ = collate(worlds, phase)
    ordinary = model(inputs)
    original, states, messages = forward(model, inputs, observe=True)
    if not torch.equal(ordinary, original):
        raise ValueError("Trace did not preserve ordinary logits")
    preds = original.argmax(-1)
    edge_weights = torch.cat((model.core.relations, torch.stack(list(model.new_relations))))
    latest = last_updates(inputs)
    donor_bank = defaultdict(list)
    case_paths = []
    offset = 0
    for row, world in enumerate(worlds):
        depth = node_depths(world)
        incoming, outgoing = defaultdict(list), defaultdict(list)
        novel = {}
        for index, (src, dst, relation) in enumerate(world.edges, offset):
            edge = (src, dst, relation, index)
            incoming[dst].append(edge)
            outgoing[src].append(edge)
            if relation >= 2:
                novel[relation] = edge
        offset += len(world.edges)
        a, b = novel[2], novel[3]
        route = [a, *path(a[1], b[0], outgoing), b, *path(b[1], world.target, outgoing)]
        affected = reachable(a[1], outgoing) | reachable(b[1], outgoing)
        truth = world.labels[phase]
        signature = {n: (world.ops[n], depth[n], len(incoming[n]), truth[n]) for n in depth}
        for node in depth:
            if node not in affected and (depth[node] or node in world.sources) and preds[row, node] == truth[node]:
                state = states[world.query_times[phase] - 1][row * world.n + node]
                donor_bank[signature[node]].append((row, node, state))
        case_paths.append((route, signature, outgoing))

    all_results = []
    for layer in range(1, 5):
        replacements = {name: defaultdict(list) for name in ("original", "same", "random")}
        unchanged = torch.ones_like(original[..., 0], dtype=torch.bool)
        results = []
        for row, (route, signature, outgoing) in enumerate(case_paths):
            world = worlds[row]
            matching = [edge for edge in route if signature[edge[1]][1] == layer]
            if len(matching) != 1:
                continue
            edge = matching[0]
            src, dst, relation, global_index = edge
            truth = world.labels[phase]
            if preds[row, src] != truth[src]:
                continue
            tick = latest[row * world.n + dst]
            source_tick = latest[row * world.n + src]
            if not source_tick < tick < world.query_times[phase]:
                raise ValueError("Selected edge does not carry the final source update")
            applied = messages[tick][global_index]
            matrix = edge_weights[relation]
            source = states[source_tick][row * world.n + src]
            torch.testing.assert_close(source @ matrix, applied, atol=2e-6, rtol=1e-5)
            norm = applied.norm()
            if norm < 1e-6:
                continue
            donors = []
            for donor_row, node, representation in donor_bank[signature[src]]:
                if donor_row != row:
                    message = representation @ matrix
                    if message.norm() >= 1e-6:
                        donors.append((float((message.norm() - norm).abs()), donor_row, node, message))
            if not donors:
                continue
            _, donor_row, node, message = min(donors, key=lambda donor: donor[:3])
            same = normalize(message, norm)
            random = random_control(applied, same, generator)
            torch.testing.assert_close(random.norm(), norm, atol=2e-6, rtol=1e-5)
            torch.testing.assert_close((random - applied).norm(), (same - applied).norm(), atol=2e-5, rtol=1e-5)
            for name, value in (("original", applied), ("same", same), ("random", random)):
                replacements[name][tick].append((global_index, value))
            unchanged[row, list(reachable(dst, outgoing))] = False
            results.append((row, {"uid": world.uid, "phase": phase, "layer": layer,
                "source": src, "destination": dst, "relation": relation, "tick": tick,
                "edge_role": "A" if edge == route[0] else "B" if relation == 3 else
                             "target_input" if dst == world.target else "bridge",
                "donor": [worlds[donor_row].uid, node],
                "baseline": int(preds[row, world.target]), "truth": truth[world.target]}))
        if not results:
            continue
        for name, edits in replacements.items():
            modified, _, _ = forward(model, inputs, edits)
            if not torch.equal(modified[unchanged], original[unchanged]):
                raise ValueError("An unrelated output changed")
            if name == "original" and not torch.equal(modified, original):
                raise ValueError("Original-value replacement changed output")
            for row, result in results:
                result[name] = int(modified[row, worlds[row].target].argmax())
        all_results.extend(result for _, result in results)
    return all_results


def verified_archive(root, manifest_hash, paths):
    manifest = root / "manifest.json"
    if digest(manifest) != manifest_hash:
        raise ValueError("Archived manifest changed")
    files = json.loads(manifest.read_text())
    if "files" in files:
        files = files["files"]
    for relative in paths:
        if digest(root / relative) != files[relative]:
            raise ValueError(f"Archived input changed: {relative}")


@torch.no_grad()
def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    torch.set_num_threads(1)
    torch.use_deterministic_algorithms(True)
    data = "diagnostic/data.json.gz"
    predictions = "diagnostic/predictions.json.gz"
    models = {(seed, stage): f"diagnostic/checkpoints/relation_all-{seed}-stage{stage}.pt"
              for seed in range(5) for stage in (3, 4)}
    verified_archive(PARENT, PARENT_HASH, [data, predictions, *models.values()])
    verified_archive(PRIOR, PRIOR_HASH, ["cases.json.gz"])
    with gzip.open(PARENT / data, "rt") as stream:
        groups = json.load(stream)
    with gzip.open(PARENT / predictions, "rt") as stream:
        original_archive = {(r["seed"], r["group"]): r["predictions"] for r in json.load(stream)
                            if r["group"].endswith("/A_B/depth4")}
    with gzip.open(PRIOR / "cases.json.gz", "rt") as stream:
        previous_errors = {baseline_key(r) for r in json.load(stream)
                           if r["group"].endswith("/A_B/depth4") and r["baseline"] != r["truth"]}
    generator = torch.Generator().manual_seed(20261123)
    cases = []
    for (seed, stage), checkpoint in models.items():
        model = model_from(PARENT / checkpoint, seed)
        before = {name: value.clone() for name, value in model.state_dict().items()}
        group = f"{stage}/A_B/depth4"
        worlds = [EvidenceWorld(**raw) for raw in groups[group]]
        row_by_uid = {world.uid: row for row, world in enumerate(worlds)}
        for phase in range(3):
            for row in evaluate(model, worlds, phase, generator):
                archived = original_archive[seed, group][phase][row_by_uid[row["uid"]]]
                target = worlds[row_by_uid[row["uid"]]].target
                if archived[target] != row["baseline"]:
                    raise ValueError("Baseline differs from archived prediction")
                row.update(seed=seed, group=group)
                cases.append(row)
        if any(not torch.equal(value, before[name]) for name, value in model.state_dict().items()):
            raise ValueError("Unexpected weight change")
    if len({(*baseline_key(r), r["layer"]) for r in cases}) != len(cases):
        raise ValueError("Duplicate layer trial")
    with gzip.GzipFile(args.output / "cases.json.gz", "wb", mtime=0) as stream:
        stream.write(json.dumps(cases, separators=(",", ":")).encode())
    summary = {"former_terminal_errors": len(previous_errors), "all_trials": len(cases),
               "unique_queries": len({baseline_key(r) for r in cases}), "by_layer": {},
               "by_edge_role": {}}
    for layer in range(1, 5):
        subset = [r for r in cases if r["layer"] == layer]
        summary["by_layer"][layer] = {**tally(subset), "former_terminal_error_subset":
                                     tally([r for r in subset if baseline_key(r) in previous_errors])}
    for role in sorted({r["edge_role"] for r in cases}):
        summary["by_edge_role"][role] = tally([r for r in cases if r["edge_role"] == role])
    write(args.output / "summary.json", summary)
    print(summary, flush=True)


if __name__ == "__main__":
    main()
