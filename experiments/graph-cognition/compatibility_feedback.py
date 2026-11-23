"""Prequential runtime-compatibility pilot with a frozen family holdout."""

import argparse
from copy import deepcopy
from datetime import datetime, timezone
from hashlib import file_digest
import json
import os
from pathlib import Path
import platform
import sys

import torch
from torch import nn

from runtime_compatibility import EXTRA, PROBE, execute

FAMILIES = (
    ("pandas", ("2.1.1", "2.2.2"), PROBE, EXTRA),
    ("h5py", ("3.10.0", "3.11.0"), """
from io import BytesIO
import h5py
import numpy as np
with h5py.File(BytesIO(), "w") as file:
    file["values"] = np.array([2, 3, 7])
    assert file["values"][:].sum() == 12
print("h5py read/write passed")
""", ()),
    ("opencv-python-headless", ("4.9.0.80", "4.10.0.84"), """
import cv2
import numpy as np
image = np.zeros((2, 3, 3), dtype=np.uint8)
image[:, :, 2] = 255
gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
assert gray.shape == (2, 3) and (gray == 76).all()
print("OpenCV color conversion passed")
""", ()),
    ("pyarrow", ("14.0.2", "16.1.0"), """
import numpy as np
import pyarrow as pa
original = np.array([2, 3, 7])
assert np.array_equal(pa.array(original).to_numpy(), original)
print("PyArrow array round-trip passed")
""", ()),
)
NUMPY = ("1.26.4", "2.0.0")
ORDER = ((0, 1), (1, 1), (0, 0), (1, 0))
HOLDOUT = FAMILIES[-1][0]
SEEDS = range(5)
STEPS = 16


class DependencyGraph(nn.Module):
    def __init__(self):
        super().__init__()
        self.consumer = nn.Linear(2, 8)
        self.provider = nn.Linear(1, 8)
        self.receive = nn.GRUCell(8, 8)
        self.readout = nn.Linear(8, 1)

    def forward(self, inputs):
        older, major, metadata = inputs.split(1, dim=-1)
        consumer = torch.tanh(self.consumer(torch.cat((older, metadata), dim=-1)))
        message = torch.tanh(self.provider(major))
        return self.readout(self.receive(message, consumer))


class Logistic(nn.Linear):
    def __init__(self):
        super().__init__(4, 1)

    def forward(self, inputs):
        interaction = inputs[:, :1] * inputs[:, 1:2]
        return super().forward(torch.cat((inputs, interaction), dim=-1))


class Learners:
    def __init__(self):
        self.history = []
        self.models = {}
        for seed in SEEDS:
            for name, constructor in (
                ("graph", DependencyGraph), ("logistic", Logistic),
                ("mlp", lambda: nn.Sequential(nn.Linear(3, 20), nn.Tanh(),
                                              nn.Linear(20, 20), nn.Tanh(), nn.Linear(20, 1))),
            ):
                torch.manual_seed(seed)
                model = constructor()
                readout = model.readout if name == "graph" else model if name == "logistic" else model[-1]
                nn.init.zeros_(readout.weight)
                nn.init.zeros_(readout.bias)
                self.models[f"{name}/{seed}"] = (model, torch.optim.Adam(model.parameters(), lr=0.03))

    @torch.no_grad()
    def predict(self, features):
        recent = []
        if self.history:
            distance = min(sum(a != b for a, b in zip(features, previous, strict=True))
                           for previous, _ in self.history)
            recent = [failure for previous, failure in self.history
                      if sum(a != b for a, b in zip(features, previous, strict=True)) == distance]
        x = torch.tensor([features], dtype=torch.float32)
        return {"metadata": float(features[-1]), "retrieval": (sum(recent) + 0.5) / (len(recent) + 1),
                **{name: float(model(x).sigmoid().item()) for name, (model, _) in self.models.items()}}

    def feedback(self, features, failure):
        self.history.append((features, failure))
        x = torch.tensor([v for v, _ in self.history], dtype=torch.float32)
        y = torch.tensor([[v] for _, v in self.history], dtype=torch.float32)
        for model, optimizer in self.models.values():
            for _ in range(STEPS):
                optimizer.zero_grad()
                nn.functional.binary_cross_entropy_with_logits(model(x), y).backward()
                optimizer.step()


def persist(stream, event):
    stream.write(json.dumps({"utc": datetime.now(timezone.utc).isoformat(), **event}) + "\n")
    stream.flush()
    os.fsync(stream.fileno())


def prepare(case, folder, wheels, extra):
    name, version, numpy = (case[key] for key in ("family", "version", "numpy"))
    create = execute([sys.executable, "-Im", "venv", "--without-pip", folder])
    if create["exit_code"] != 0:
        return {"create": create}
    python = folder / "bin/python"
    pip = [sys.executable, "-Im", "pip", "--isolated", "--disable-pip-version-check",
           "--no-cache-dir", "--python", python]
    install = execute([*pip, "install", "--no-index", "--find-links", wheels,
                       "--only-binary=:all:", f"{name}=={version}", f"numpy=={numpy}", *extra])
    if install["exit_code"] != 0:
        return {"create": create, "install": install}
    check = execute([*pip, "check"])
    versions = execute([python, "-Ic", "from importlib.metadata import version; import sys; "
                        "print(version(sys.argv[1]), version('numpy'))", name])
    return {"create": create, "install": install, "check": check, "versions": versions}


def measure(output, scratch, wheels):
    output.mkdir(parents=True, exist_ok=False)
    scratch.mkdir(parents=True, exist_ok=False)
    hashes = {}
    for path in sorted(wheels.glob("*.whl")):
        with path.open("rb") as stream:
            hashes[path.name] = file_digest(stream, "sha256").hexdigest()
    live = Learners()
    with (output / "events.jsonl").open("x") as events:
        persist(events, {"type": "environment", "python": sys.version, "platform": platform.platform(),
                         "wheel_sha256": hashes})
        labels = {}
        for family, versions, probe, extra in FAMILIES:
            frozen = deepcopy(live) if family == HOLDOUT else None
            for consumer, provider in ORDER:
                case_id = f"{family}/{versions[consumer]}/{NUMPY[provider]}"
                case = {"id": case_id, "family": family, "version": versions[consumer],
                        "numpy": NUMPY[provider], "ranks": [1 - consumer, provider]}
                folder = scratch / case_id.replace("/", "_")
                prepared = prepare(case, folder, wheels, extra)
                persist(events, {"type": "setup", **case, "receipt": prepared})
                check = prepared.get("check", {}).get("exit_code")
                actual = prepared.get("versions", {})
                if check not in (0, 1) or actual.get("exit_code") != 0 or actual["stdout"].split() != [
                    case["version"], case["numpy"]
                ]:
                    persist(events, {"type": "unavailable", "id": case_id, "status": "setup_failed"})
                    print(case_id, "setup failed", flush=True)
                    continue
                features = [*case["ranks"], int(check != 0)]
                persist(events, {"type": "prediction", "id": case_id, "family": family, "features": features,
                                 "feedback_count": len(live.history), "live": live.predict(features),
                                 "holdout": frozen.predict(features) if frozen else None,
                                 "holdout_feedback_count": len(frozen.history) if frozen else None})
                receipt = execute([folder / "bin/python", "-Ic", probe])
                status = receipt["exit_code"]
                label = int(status != 0) if status is not None and status >= 0 else None
                persist(events, {"type": "feedback", "id": case_id, "failure": label, "receipt": receipt})
                if label is not None:
                    live.feedback(features, label)
                    labels[case_id] = (family, features, label)
                print(case_id, f"metadata={check} runtime={status}", flush=True)
            scores = {case_id: live.predict(x) for case_id, (old_pack, x, _) in labels.items()
                      if old_pack != family}
            persist(events, {"type": "retention", "after_family": family, "scores": scores})


def replay(events):
    live, frozen = Learners(), None
    pending = {}
    labeled = {}
    rows, retention = [], []
    for event in events:
        kind = event["type"]
        if kind == "prediction":
            x = event["features"]
            if event["feedback_count"] != len(live.history) or event["live"] != live.predict(x):
                raise ValueError("Prequential prediction did not replay")
            if event["family"] == HOLDOUT:
                if frozen is None:
                    frozen = deepcopy(live)
                if event["holdout_feedback_count"] != len(frozen.history) or event["holdout"] != frozen.predict(x):
                    raise ValueError("Held-out prediction did not replay")
            if event["id"] in pending or event["id"] in labeled:
                raise ValueError("Duplicate case")
            pending[event["id"]] = event
        elif kind == "feedback":
            prediction = pending.pop(event["id"])
            status = event["receipt"]["exit_code"]
            label = int(status != 0) if status is not None and status >= 0 else None
            if label != event["failure"]:
                raise ValueError("Feedback label and runtime receipt differ")
            if label is not None:
                live.feedback(prediction["features"], label)
                labeled[event["id"]] = (prediction["family"], prediction["features"], label)
                rows.append({**prediction, "failure": label})
        elif kind == "retention":
            expected = {case_id: live.predict(x) for case_id, (family, x, _) in labeled.items()
                        if family != event["after_family"]}
            if expected != event["scores"]:
                raise ValueError("Retention prediction did not replay")
            retention.append({"after_family": event["after_family"],
                              "previous_examples": len(expected),
                              "metrics": summarize([(scores, labeled[case_id][2])
                                                    for case_id, scores in expected.items()])})
    if pending:
        raise ValueError("Capture ended before feedback arrived")
    return rows, retention


def summarize(rows):
    if not rows:
        return {}
    result = {}
    for name in rows[0][0]:
        values = [(scores[name], failure) for scores, failure in rows]
        result[name] = {
            "brier": sum((p - y)**2 for p, y in values) / len(values),
            "correct": sum((p >= 0.5) == y for p, y in values),
            "failures_detected": sum(y and p >= 0.5 for p, y in values),
        }
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--scratch", type=Path)
    parser.add_argument("--wheels", type=Path)
    parser.add_argument("--replay", type=Path)
    args = parser.parse_args()
    torch.set_num_threads(1)
    torch.use_deterministic_algorithms(True)
    if args.replay:
        args.output.mkdir(parents=True, exist_ok=False)
        log = args.replay
    else:
        if not args.scratch or not args.wheels:
            parser.error("Live capture requires --scratch and --wheels")
        measure(args.output, args.scratch.resolve(), args.wheels.resolve())
        log = args.output / "events.jsonl"
    with log.open() as stream:
        events = [json.loads(line) for line in stream]
    rows, retention = replay(events)
    holdout = [r for r in rows if r["holdout"] is not None]
    summary = {"cases_labeled": len(rows), "failures": sum(r["failure"] for r in rows),
               "unavailable": sum(e["type"] == "unavailable" for e in events),
               "unknown_runtime": sum(e["type"] == "feedback" and e["failure"] is None for e in events),
               "holdout_labeled": len(holdout), "holdout_failures": sum(r["failure"] for r in holdout),
               "holdout": summarize([(r["holdout"], r["failure"]) for r in holdout]),
               "prequential": summarize([(r["live"], r["failure"]) for r in rows]),
               "retention": retention}
    (args.output / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print({k: v for k, v in summary.items() if isinstance(v, int)}, flush=True)


if __name__ == "__main__":
    main()
