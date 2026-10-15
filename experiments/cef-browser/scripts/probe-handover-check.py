"""Handover check: 「我来操作」must both gate new actions and stop one in flight.

The scenario this protects: the agent opens a site, the user takes over to log
in, then hands control back. Two properties have to hold, and neither had been
verified end to end before this script existed:

* every action is refused while the user is in control — nothing the agent had
  already planned may fire during a login;
* an action already in flight stops within a keystroke or two — a "stop" that
  only takes effect once the sequence has finished is not a stop.

Both are driven over the private chat pipe, which is the same channel the host
uses, so this exercises the real state machine rather than a test double.
"""

from __future__ import annotations

import json
import os
import pathlib
import socket
import subprocess
import sys
import time

BUNDLE = (
    "/Users/wuguirong/sourceCode/trilobite/experiments/cef-browser/target/"
    "c0-bundle/trilobite-cef-c0.app/Contents/MacOS/trilobite-cef-c0"
)
DATA_ROOT = "/tmp/trilobite-cef-handover"
LOG_PATH = "/tmp/trilobite-cef-handover.log"
LONG_TEXT = "abcdefghij" * 6  # 60 keys: long enough to interrupt mid-sequence


def free_loopback_port() -> int:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


class Pipe:
    """Newline-delimited JSON over the probe's private chat pipe."""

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

    def control(self, state: str) -> None:
        """user = the human takes over, agent = hand it back."""
        self.send({"type": "control", "state": state})


def field_ref(inventory: dict):
    for element in inventory.get("elements") or []:
        name = element.get("name") or ""
        if "例如" in name or "便携咖啡杯" in name:
            return element.get("ref")
    return None


def observe(pipe: Pipe) -> dict:
    return (pipe.request({"kind": "observe"}) or {}).get("data") or {}


def main() -> int:
    pathlib.Path(DATA_ROOT).mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    env["TLB_CEF_DATA_ROOT"] = DATA_ROOT
    env["TLB_CEF_DEBUG_PORT"] = str(free_loopback_port())
    env["TLB_CEF_CHAT_PIPE"] = "1"
    env.pop("TLB_CEF_INPUT", None)

    print("[handover] launching probe")
    log = open(LOG_PATH, "w")  # noqa: SIM115 - closed in finally
    proc = subprocess.Popen(
        [BUNDLE], env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=log, text=True, bufsize=1,
    )
    verdict: dict = {}
    try:
        pipe = Pipe(proc)
        if pipe.next_message("ready") is None:
            print("[handover] probe never became ready")
            return 1
        pipe.send({"type": "connected", "version": 1})
        time.sleep(0.8)

        base = observe(pipe)
        verdict["baseline_title"] = base.get("title")
        ref = field_ref(base)
        verdict["field_ref"] = ref
        if ref is None:
            print("[handover] test page shape not recognised; aborting")
            return 1

        # 1) while the user is in control, a planned action must be refused
        pipe.control("user")
        time.sleep(0.4)
        refused = pipe.request({"kind": "act", "action": {"type": "click", "ref": 3}}) or {}
        verdict["blocked_ok"] = refused.get("ok")
        verdict["blocked_message"] = ((refused.get("data") or {}).get("message") or "")[:80]
        # the page must not have seen the click at all
        verdict["title_while_user"] = observe(pipe).get("title")

        # 2) handing control back restores operation
        pipe.control("agent")
        time.sleep(0.4)
        allowed = pipe.request({"kind": "act", "action": {"type": "click", "ref": 3}}) or {}
        verdict["resumed_ok"] = allowed.get("ok")
        verdict["title_after_resume"] = observe(pipe).get("title")

        # 3) an action already in flight stops promptly
        started = time.time()
        pipe.next_id += 1
        ident = str(pipe.next_id)
        pipe.send({"type": "op", "id": ident,
                   "op": {"kind": "act", "action": {"type": "type", "ref": ref, "text": LONG_TEXT}}})
        time.sleep(0.8)
        pipe.control("user")
        interrupted = None
        deadline = time.time() + 40
        while time.time() < deadline:
            line = proc.stdout.readline()
            if not line:
                break
            line = line.strip()
            if not line:
                continue
            try:
                value = json.loads(line)
            except json.JSONDecodeError:
                continue
            if value.get("type") == "op_result" and value.get("id") == ident:
                interrupted = value
                break
        verdict["interrupt_seconds"] = round(time.time() - started, 2)
        verdict["interrupt_ok"] = (interrupted or {}).get("ok")
        verdict["interrupt_message"] = ((interrupted or {}).get("data") or {}).get("message") or ""

        # 4) it must stay stopped: the page cannot keep receiving keys afterwards
        text_read = pipe.request({"kind": "read", "selector": "#probe", "max_chars": 300}) or {}
        first = ((text_read.get("data") or {}).get("text") or "")
        time.sleep(1.5)
        text_read = pipe.request({"kind": "read", "selector": "#probe", "max_chars": 300}) or {}
        second = ((text_read.get("data") or {}).get("text") or "")
        verdict["stopped_cleanly"] = first == second

        # the field length is mirrored in the title by the probe page
        title_now = observe(pipe).get("title") or ""
        verdict["title_after_interrupt"] = title_now
        marker = "L="
        if marker in title_now:
            verdict["keys_landed"] = title_now.split(marker, 1)[1].split(" ", 1)[0]
        verdict["long_text_keys"] = len(LONG_TEXT)

        # 5) after resuming, the agent can finish the job
        pipe.control("agent")
        time.sleep(0.3)
        finished = pipe.request({"kind": "act",
                                 "action": {"type": "read", "max_chars": 200}}) or {}
        verdict["agent_works_again"] = finished.get("ok")

        print("\n--- verdict ---")
        print(json.dumps(verdict, ensure_ascii=False, indent=2))
    finally:
        try:
            proc.terminate()
            proc.wait(timeout=20)
            print(f"[handover] probe terminated rc={proc.returncode}")
        except Exception as exc:  # noqa: BLE001
            print(f"[handover] teardown issue: {exc}")
        log.close()
        try:
            tail = pathlib.Path(LOG_PATH).read_text(errors="replace").strip().splitlines()
            for line in tail[-3:]:
                print(f"    {line[:140]}")
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
