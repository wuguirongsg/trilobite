"""Collect an offline 2×2 compatibility matrix in disposable virtual environments."""

import argparse
from hashlib import file_digest
from itertools import product
import json
from pathlib import Path
import platform
import subprocess
import sys

PANDAS = ("2.1.1", "2.2.2")
NUMPY = ("1.26.4", "2.0.0")
EXTRA = ("python-dateutil==2.9.0.post0", "pytz==2024.2", "tzdata==2024.2", "six==1.16.0")
PROBE = """
from datetime import datetime, timezone
import json
import numpy as np
import pandas as pd

frame = pd.DataFrame({"group": ["a", "a", "b"], "value": np.array([2, 3, 7])})
sums = frame.groupby("group")["value"].sum().to_dict()
assert sums == {"a": 5, "b": 7}, sums
print(json.dumps({"pandas": pd.__version__, "numpy": np.__version__, "group_sums": sums}))
"""
METADATA = """
import json
from importlib.metadata import distribution

packages = {}
for name in ("pandas", "numpy", "python-dateutil", "pytz", "tzdata", "six"):
    dist = distribution(name)
    packages[name] = {"version": dist.version, "requires_dist": dist.requires or [],
                      "requires_python": dist.metadata.get("Requires-Python")}
print(json.dumps(packages))
"""


def execute(argv):
    command = [str(part) for part in argv]
    try:
        result = subprocess.run(command, capture_output=True, text=True, check=False, timeout=120)
        return {"argv": command, "exit_code": result.returncode,
                "stdout": result.stdout, "stderr": result.stderr}
    except subprocess.TimeoutExpired:
        return {"argv": command, "exit_code": None, "error": "timeout"}


def run_case(folder, wheels, pandas, numpy):
    py = folder / "bin/python"
    data = {"pandas": pandas, "numpy": numpy}
    data["create"] = execute([sys.executable, "-Im", "venv", folder])
    if data["create"]["exit_code"] != 0:
        return data
    pip = [py, "-Im", "pip", "--isolated", "--disable-pip-version-check", "--no-cache-dir"]
    pins = [f"pandas=={pandas}", f"numpy=={numpy}", *EXTRA]
    data["install"] = execute([*pip, "install", "--no-index", "--find-links", wheels,
                               "--only-binary=:all:", *pins])
    if data["install"]["exit_code"] != 0:
        return data
    data["metadata_receipt"] = execute([py, "-Ic", METADATA])
    metadata = data["metadata_receipt"]
    if metadata["exit_code"] == 0:
        data["metadata"] = json.loads(metadata["stdout"])
    data["pip_check"] = execute([*pip, "check"])
    data["import"] = execute([py, "-Ic", "import pandas"])
    data["groupby"] = execute([py, "-Ic", PROBE])
    data["runtime_label"] = (
        "unknown" if data["groupby"]["exit_code"] is None else
        "pass" if data["groupby"]["exit_code"] == 0 else "fail"
    )
    return data


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--wheels", type=Path, required=True)
    parser.add_argument("--scratch", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    wheels = args.wheels.resolve()
    wheel_hashes = {}
    for file in sorted(wheels.glob("*.whl")):
        with file.open("rb") as stream:
            wheel_hashes[file.name] = file_digest(stream, "sha256").hexdigest()
    if not wheel_hashes:
        raise ValueError("No wheels available")
    args.scratch.mkdir(parents=True, exist_ok=False)
    args.output.mkdir(parents=True, exist_ok=False)
    rows = []
    for pandas, numpy in product(PANDAS, NUMPY):
        row = run_case(args.scratch.resolve() / f"pd{pandas}-np{numpy}", wheels, pandas, numpy)
        rows.append(row)
        print(pandas, numpy, row.get("runtime_label", "setup incomplete"), flush=True)
    result = {"python": sys.version, "platform": platform.platform(),
              "wheel_sha256": wheel_hashes, "cases": rows}
    (args.output / "matrix.json").write_text(json.dumps(result, indent=2) + "\n")
    if any("runtime_label" not in row or row["runtime_label"] == "unknown" for row in rows):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
