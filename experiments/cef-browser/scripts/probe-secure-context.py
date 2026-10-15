"""Measure what a *secure context* page can see about this browser.

`navigator.userAgentData` is only exposed in secure contexts, and the built-in
test page is delivered as a `data:` URL. So an earlier reading of
`brands=none` may say more about the delivery scheme than about the browser —
which matters, because "a real Chrome always has brands" is exactly the kind of
one-line check a site uses.

The loopback fixture serves the same instrumented page over http on 127.0.0.1,
and 127.0.0.1 *is* a secure context. Reading the same fields there answers what
an https site would actually learn.
"""

from __future__ import annotations

import json
import os
import pathlib
import re
import socket
import subprocess
import sys
import time

EXPERIMENT_ROOT = pathlib.Path(
    "/Users/wuguirong/sourceCode/trilobite/experiments/cef-browser"
)
PROBE_BUNDLE = (
    EXPERIMENT_ROOT
    / "target/c0-bundle/trilobite-cef-c0.app/Contents/MacOS/trilobite-cef-c0"
)
DATA_ROOT = "/tmp/trilobite-cef-secure-context"


def fixture_binary() -> pathlib.Path:
    candidates = [
        EXPERIMENT_ROOT / "target/debug/cef-c0-fixture",
        pathlib.Path(
            os.environ.get(
                "CARGO_TARGET_DIR",
                "/Users/wuguirong/.trilobite-dev/builds/baseline/cargo-target",
            )
        )
        / "debug/cef-c0-fixture",
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    raise SystemExit(f"fixture binary not found; looked in {[str(c) for c in candidates]}")


def free_loopback_port() -> int:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


class Pipe:
    def __init__(self, proc: subprocess.Popen) -> None:
        self.proc = proc
        self.next_id = 0

    def next_message(self, want: str, timeout: float = 45.0):
        deadline = time.time() + timeout
        while time.time() < deadline:
            line = self.proc.stdout.readline()
            if not line:
                return None
            line = line.strip()
            if not line:
                continue
            try:
                value = json.loads(line)
            except json.JSONDecodeError:
                continue
            if value.get("type") == want:
                return value
        return None

    def send(self, value: dict) -> None:
        self.proc.stdin.write(json.dumps(value) + "\n")
        self.proc.stdin.flush()

    def request(self, op: dict, timeout: float = 45.0):
        self.next_id += 1
        ident = str(self.next_id)
        self.send({"type": "op", "id": ident, "op": op})
        deadline = time.time() + timeout
        while time.time() < deadline:
            line = self.proc.stdout.readline()
            if not line:
                return None
            line = line.strip()
            if not line:
                continue
            try:
                value = json.loads(line)
            except json.JSONDecodeError:
                continue
            if value.get("type") == "op_result" and value.get("id") == ident:
                return value
        return None


def main() -> int:
    pathlib.Path(DATA_ROOT).mkdir(parents=True, exist_ok=True)
    binary = fixture_binary()
    print(f"[secure] fixture binary: {binary}")

    fixture = subprocess.Popen(
        [str(binary)], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        text=True, bufsize=1,
    )
    port = None
    probe = None
    fixture_log = open("/tmp/trilobite-cef-secure-fixture.log", "w")  # noqa: SIM115
    probe_log = open("/tmp/trilobite-cef-secure-probe.log", "w")  # noqa: SIM115
    try:
        deadline = time.time() + 15
        while time.time() < deadline and port is None:
            line = fixture.stdout.readline()
            if not line:
                break
            match = re.search(r"127\.0\.0\.1:(\d+)/manual\.html", line)
            if match:
                port = int(match.group(1))
        if port is None:
            print("[secure] could not learn the fixture port")
            return 1
        print(f"[secure] fixture serving on 127.0.0.1:{port}")

        env = dict(os.environ)
        env["TLB_CEF_DATA_ROOT"] = DATA_ROOT
        env["TLB_CEF_DEBUG_PORT"] = str(free_loopback_port())
        env["TLB_CEF_CHAT_PIPE"] = "1"
        env["TLB_CEF_FIXTURE_PORT"] = str(port)
        env["TLB_CEF_URL"] = f"http://127.0.0.1:{port}/manual.html"
        env.pop("TLB_CEF_INPUT", None)

        probe = subprocess.Popen(
            [str(PROBE_BUNDLE)], env=env, stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=probe_log, text=True, bufsize=1,
        )
        pipe = Pipe(probe)
        if pipe.next_message("ready") is None:
            print("[secure] probe never became ready")
            return 1
        pipe.send({"type": "connected", "version": 1})
        time.sleep(4.0)

        observed = (pipe.request({"kind": "observe"}) or {}).get("data") or {}
        verdict = {
            "url": observed.get("url"),
            "title": observed.get("title"),
            "elements": len(observed.get("elements") or []),
        }
        read = pipe.request({"kind": "read", "selector": "#probe", "max_chars": 800}) or {}
        verdict["read_ok"] = read.get("ok")
        verdict["read_raw"] = read.get("data")
        verdict["fingerprint"] = ((read.get("data") or {}).get("text") or "")[:700]
        if not verdict["fingerprint"]:
            whole = pipe.request({"kind": "read", "max_chars": 1200}) or {}
            verdict["whole_ok"] = whole.get("ok")
            verdict["whole_text"] = ((whole.get("data") or {}).get("text") or "")[:900]
        print("\n--- verdict ---")
        print(json.dumps(verdict, ensure_ascii=False, indent=2))
    finally:
        for process, name in ((probe, "probe"), (fixture, "fixture")):
            if process is None:
                continue
            try:
                process.terminate()
                process.wait(timeout=15)
                print(f"[secure] {name} terminated rc={process.returncode}")
            except Exception as exc:  # noqa: BLE001
                print(f"[secure] {name} teardown issue: {exc}")
        fixture_log.close()
        probe_log.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
