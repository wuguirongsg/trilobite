"""Independently reload stored worlds/checkpoints and replay scored predictions."""

import argparse
import gzip
import hashlib
import json
from pathlib import Path

import torch

from models import Diffusion, GraphNetwork, RelationBag
from run import batches, evaluate
from worlds import World, fingerprint, oracle


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--run", type=Path, required=True)
    args = parser.parse_args()
    if not args.run.is_absolute():
        parser.error("--run must be absolute")
    torch.set_num_threads(1)
    torch.use_deterministic_algorithms(True)
    metadata = json.loads((args.run / "metadata.json").read_text())
    rows = json.loads((args.run / "results.json").read_text())
    with gzip.open(args.run / "worlds.json.gz", "rt") as handle:
        data = {name: [World(**w) for w in values] for name, values in json.load(handle).items()}
    if [row["seed"] for row in rows] != metadata["config"]["seeds"]:
        raise ValueError("Incomplete seed results")
    for name, expected in metadata["data_sha256"].items():
        if fingerprint(data[name]) != expected:
            raise ValueError(f"Dataset hash mismatch: {name}")
        if any(oracle(world) != world.label for world in data[name]):
            raise ValueError(f"Oracle label mismatch: {name}")
    root = Path(__file__).resolve().parent
    for name, expected in metadata["source_sha256"].items():
        if hashlib.sha256((root / name).read_bytes()).hexdigest() != expected:
            raise ValueError(f"Source hash changed: {name}")
    for name, worlds in data.items():
        if fingerprint(worlds) != metadata["data_sha256"][name]:
            raise ValueError(f"Dataset hash changed: {name}")
        if any(oracle(world) != world.label for world in worlds):
            raise ValueError(f"Oracle mismatch: {name}")
    checks = []
    config = metadata["config"]
    for row in rows:
        for kind, stored in row["models"].items():
            checkpoint = torch.load(args.run / f"{kind}-{row['seed']}.pt", weights_only=True)
            if checkpoint["kind"] != kind or checkpoint["seed"] != row["seed"]:
                raise ValueError("Checkpoint identity mismatch")
            if kind == "diffusion":
                model = Diffusion(config["ticks"])
            elif kind == "bag":
                model = RelationBag()
            else:
                model = GraphNetwork(kind, config["width"], config["ticks"])
            model.load_state_dict(checkpoint["state"])
            for name, expected in stored["test"].items():
                actual = evaluate(model, batches(data[name], config["batch_size"]), data[name])
                if actual["predictions"] != expected["predictions"]:
                    raise ValueError(f"Prediction mismatch: seed={row['seed']}, kind={kind}, split={name}")
                checks.append({"seed": row["seed"], "kind": kind, "split": name,
                               "count": len(data[name]), "exact_prediction_match": True})
    result = {"all_dataset_hashes_match": True, "all_oracle_labels_match": True,
              "all_frozen_source_hashes_match": True, "replay_checks": checks}
    (args.run / "verification.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps({"replayed_predictions": sum(c["count"] for c in checks),
                      "checks": len(checks), "all_matched": True}), flush=True)


if __name__ == "__main__":
    main()
