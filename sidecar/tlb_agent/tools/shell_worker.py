"""Windows launch gate: no command runs until its private job is assigned.

Executed by absolute script path; importing the tool catalog here is unnecessary.
"""

from __future__ import annotations

import json
import subprocess
import sys


def main() -> int:
    payload = json.loads(sys.stdin.buffer.read().decode("utf-8"))
    return subprocess.run(
        payload["command"],
        shell=True,
        executable=payload["shell"],
        stdin=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW,
        check=False,
    ).returncode


if __name__ == "__main__":
    raise SystemExit(main())
