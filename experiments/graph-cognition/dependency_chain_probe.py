"""Collect frozen predictions and runtime labels for real dependency chains."""

import argparse
from hashlib import file_digest
from itertools import product
import json
from pathlib import Path
import platform
from statistics import mean
import sys

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name
import torch

from compatibility_feedback import Learners, persist
from diagnostic_run import ROOT, digest, write
from runtime_compatibility import EXTRA, NUMPY, PANDAS, execute

PRIOR = ROOT / "artifacts/feedback-pilot-v1/runtime-events.jsonl"
PRIOR_HASH = "342d57cbc90296a0c0bf27aad7530a41b705120f33c30954ae63e44eebe598c3"
ROOTS = {"seaborn": "0.13.2", "xarray": "2024.5.0"}
EXTRAS = {"seaborn": ("matplotlib==3.9.2", "contourpy==1.3.1", "cycler==0.12.1",
                     "fonttools==4.55.0", "kiwisolver==1.4.7", "pillow==11.0.0",
                     "pyparsing==3.2.0", "packaging==24.1"),
          "xarray": ("packaging==24.1",)}
PROBES = {"seaborn": """
import os
import sys
os.environ["MPLCONFIGDIR"] = os.path.join(sys.prefix, "mplconfig")
import matplotlib
matplotlib.use("Agg")
import pandas as pd
import seaborn as sns
ax = sns.barplot(data=pd.DataFrame({"group": ["A", "B"], "value": [2, 7]}), x="group", y="value")
assert [round(bar.get_height()) for bar in ax.patches] == [2, 7]
print("seaborn bar plot passed")
""", "xarray": """
import xarray as xr
array = xr.DataArray([2, 3, 7], dims="sample", coords={"group": ("sample", [0, 0, 1])})
assert array.groupby("group").sum().values.tolist() == [5, 7]
print("xarray grouped sum passed")
"""}
METADATA = """import json
from importlib.metadata import distributions
print(json.dumps({d.metadata["Name"].lower(): {"version": d.version, "requires": d.requires or []}
                  for d in distributions()}))
"""


def frozen_learners():
    if digest(PRIOR) != PRIOR_HASH:
        raise ValueError("Prior feedback artifact changed")
    learner, observed = Learners(), {}
    for line in PRIOR.read_text().splitlines():
        row = json.loads(line)
        if not row.get("id", "").startswith("pandas/"):
            continue
        if row["type"] == "prediction":
            observed[row["id"]] = row["features"]
        elif row["type"] == "feedback":
            learner.feedback(observed[row["id"]], row["failure"])
    if len(learner.history) != 4:
        raise ValueError("Expected four archived pandas labels")
    return learner


def active_edges(installed):
    edges = []
    for parent, metadata in installed.items():
        for raw in metadata["requires"]:
            requirement = Requirement(raw)
            if requirement.marker and not requirement.marker.evaluate({"extra": ""}):
                continue
            child = canonicalize_name(requirement.name)
            actual = installed.get(child)
            edges.append({"from": parent, "to": child, "specifier": str(requirement.specifier),
                          "satisfied": actual is not None and actual["version"] in requirement.specifier})
    return sorted(edges, key=lambda row: (row["from"], row["to"], row["specifier"]))


def predict(learner, root, actual, edges, check):
    required = {(edge["from"], edge["to"]) for edge in edges}
    if not {(root, "pandas"), ("pandas", "numpy")} <= required:
        raise ValueError("Required chain missing from installed wheel metadata")
    x = [int(actual["pandas"]["version"] == PANDAS[0]),
         int(actual["numpy"]["version"] == NUMPY[1]), int(check != 0)]
    result = learner.predict(x)
    exact = [label for features, label in learner.history if features == x]
    return x, {**result, "exact_retrieval": mean(exact) if exact else result["retrieval"]}


def measure(wheels, scratch, output):
    learner = frozen_learners()
    scratch.mkdir(parents=True)
    output.mkdir(parents=True)
    hashes = {}
    for path in sorted(wheels.glob("*.whl")):
        with path.open("rb") as wheel:
            hashes[path.name] = file_digest(wheel, "sha256").hexdigest()
    rows = []
    with (output / "events.jsonl").open("x") as stream:
        persist(stream, {"type": "environment", "python": sys.version, "platform": platform.platform(),
                         "source_hash": digest(Path(__file__)), "wheels": hashes, "training": PRIOR_HASH})
        for root, pandas, numpy in product(ROOTS, PANDAS, NUMPY):
            case_id = f"{root}/{pandas}/{numpy}"
            folder = scratch / case_id.replace("/", "_")
            py = folder / "bin/python"
            created = execute([sys.executable, "-Im", "venv", "--without-pip", folder])
            pip = [sys.executable, "-Im", "pip", "--isolated", "--disable-pip-version-check",
                   "--no-cache-dir", "--python", py]
            install = execute([*pip, "install", "--no-index", "--find-links", wheels, "--only-binary=:all:",
                               f"{root}=={ROOTS[root]}", f"pandas=={pandas}", f"numpy=={numpy}",
                               *EXTRA, *EXTRAS[root]]) if created["exit_code"] == 0 else None
            if install is None or install["exit_code"] != 0:
                persist(stream, {"type": "setup_failed", "id": case_id, "create": created, "install": install})
                raise ValueError(f"Could not install {case_id}")
            meta = execute([py, "-Ic", METADATA])
            check = execute([*pip, "check"])
            if meta["exit_code"] != 0 or check["exit_code"] not in (0, 1):
                raise ValueError(f"Could not read metadata for {case_id}")
            installed = {canonicalize_name(k): v for k, v in json.loads(meta["stdout"]).items()}
            if [installed[name]["version"] for name in (root, "pandas", "numpy")] != [ROOTS[root], pandas, numpy]:
                raise ValueError(f"Installed versions differ from manifest in {case_id}")
            edges = active_edges(installed)
            x, forecasts = predict(learner, root, installed, edges, check["exit_code"])
            persist(stream, {"type": "prediction", "id": case_id, "root": root, "inputs": x,
                             "scores": forecasts, "installed": installed, "edges": edges,
                             "create": created, "install": install, "pip_check": check})
            receipt = execute([py, "-Ic", PROBES[root]])
            exit_code = receipt["exit_code"]
            label = int(exit_code != 0) if exit_code is not None and exit_code >= 0 else None
            persist(stream, {"type": "feedback", "id": case_id, "failure": label, "probe": receipt})
            rows.append({"case": case_id, "metadata": check["exit_code"], "failure": label, "scores": forecasts})
            print(case_id, check["exit_code"], label, flush=True)
    write(output / "result.json", rows)


def replay(path):
    learner = frozen_learners()
    rows, pending = [], {}
    for line in path.read_text().splitlines():
        event = json.loads(line)
        if event["type"] == "prediction":
            if pending:
                raise ValueError("Missing feedback for previous prediction")
            check = event["pip_check"]["exit_code"]
            edges = active_edges(event["installed"])
            x, forecasts = predict(learner, event["root"], event["installed"], edges, check)
            if (edges, x, forecasts) != (event["edges"], event["inputs"], event["scores"]):
                raise ValueError("Frozen prediction failed to replay")
            pending[event["id"]] = (check, forecasts)
        elif event["type"] == "feedback":
            check, forecasts = pending.pop(event["id"])
            code = event["probe"]["exit_code"]
            label = int(code != 0) if code is not None and code >= 0 else None
            if label != event["failure"]:
                raise ValueError("Runtime label differs from probe receipt")
            rows.append({"case": event["id"], "metadata": check, "failure": label, "scores": forecasts})
    if pending:
        raise ValueError("Unmatched predictions")
    return rows


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--wheels", required=True, type=Path)
    parser.add_argument("--scratch", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    torch.set_num_threads(1)
    torch.use_deterministic_algorithms(True)
    measure(args.wheels, args.scratch, args.output)
    if replay(args.output / "events.jsonl") != json.loads((args.output / "result.json").read_text()):
        raise ValueError("Full dependency comparison did not replay")


if __name__ == "__main__":
    main()
