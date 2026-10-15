"""End-to-end check for the two capabilities the browsing scenario needs.

Drives the host's own op protocol (the same channel the operating loop uses):

  observe -> read the page text -> click -> read one element -> navigate

`read` is exercised both ways: as the model sees it (``kind: act`` with a read
action) and as the raw op. Navigation is checked for a real destination plus one
that must be refused, since a refusal is as much a part of the contract as a
success.

No CDP is used by this harness itself; it only speaks the private chat pipe, so
the readout is not contaminated by an observer.
"""

from __future__ import annotations

import json
import os
import pathlib
import select
import socket
import subprocess
import sys
import time

BUNDLE = (
    "/Users/wuguirong/sourceCode/trilobite/experiments/cef-browser/target/"
    "c0-bundle/trilobite-cef-c0.app/Contents/MacOS/trilobite-cef-c0"
)
DATA_ROOT = "/tmp/trilobite-cef-read"
LOG_PATH = "/tmp/trilobite-cef-read.log"
DESTINATION = "https://example.com/"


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
            ready, _, _ = select.select([self.proc.stdout], [], [], 1.0)
            if not ready:
                continue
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
            ready, _, _ = select.select([self.proc.stdout], [], [], 1.0)
            if not ready:
                continue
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
    env = dict(os.environ)
    env["TLB_CEF_DATA_ROOT"] = DATA_ROOT
    env["TLB_CEF_CHAT_PIPE"] = "1"
    env["TLB_CEF_DEBUG_PORT"] = str(free_loopback_port())

    print("[read-arm] launching probe")
    log = open(LOG_PATH, "w")  # noqa: SIM115 - closed in finally
    proc = subprocess.Popen(
        [BUNDLE], env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=log, text=True, bufsize=1,
    )
    verdict: dict = {}
    try:
        pipe = Pipe(proc)
        if pipe.next_message("ready") is None:
            print("[read-arm] probe never became ready")
            return 1
        pipe.send({"type": "connected", "version": 1})
        time.sleep(0.8)

        observed = (pipe.request({"kind": "observe"}) or {}).get("data") or {}
        verdict["baseline_title"] = observed.get("title")
        elements = observed.get("elements") or []
        verdict["element_count"] = len(elements)
        button = next((e for e in elements if "测试点击" in (e.get("name") or "")), None)
        verdict["button_ref"] = (button or {}).get("ref")

        # 1) read the whole page, as the model would ask for it
        whole = pipe.request({"kind": "act", "action": {"type": "read", "max_chars": 1200}})
        whole_data = (whole or {}).get("data") or {}
        note = whole_data.get("note") or ""
        verdict["read_raw"] = whole
        verdict["read_ok"] = bool((whole or {}).get("ok"))
        verdict["read_note_head"] = note[:120]
        verdict["read_message"] = whole_data.get("message")
        verdict["read_saw_fixture_text"] = "虚构测试内容" in note

        # 2) click, then read exactly one element by selector
        if button:
            pipe.request({"kind": "act", "action": {"type": "click", "ref": button["ref"]}})
        element = pipe.request({"kind": "read", "selector": "#result"})
        element_data = (element or {}).get("data") or {}
        verdict["element_read_ok"] = bool((element or {}).get("ok"))
        verdict["element_text"] = (element_data.get("text") or "")[:120]

        # What the page can see about this browser, read back through the same
        # bounded read action the agent uses — no script evaluation anywhere.
        fingerprint = pipe.request({"kind": "read", "selector": "#probe", "max_chars": 800}) or {}
        verdict["fingerprint"] = ((fingerprint.get("data") or {}).get("text") or "")[:700]

        # 3) navigate to a real destination, then confirm the page really changed
        moved = pipe.request({"kind": "act", "action": {"type": "navigate", "url": DESTINATION}})
        verdict["navigate_ok"] = bool((moved or {}).get("ok"))
        verdict["navigate_note"] = ((moved or {}).get("data") or {}).get("note")
        time.sleep(9.0)
        after = (pipe.request({"kind": "observe"}) or {}).get("data") or {}
        verdict["title_after_navigate"] = after.get("title")
        verdict["url_after_navigate"] = after.get("url")
        arrived = pipe.request({"kind": "act", "action": {"type": "read", "max_chars": 600}})
        arrived_note = ((arrived or {}).get("data") or {}).get("note") or ""
        verdict["arrived_text_head"] = arrived_note[:120]
        verdict["arrived_ok"] = bool((arrived or {}).get("ok"))

        # 4) a destination that must be refused
        refused = pipe.request({"kind": "act", "action": {"type": "navigate", "url": "file:///etc/passwd"}})
        verdict["local_file_refused"] = (refused or {}).get("ok") is False
        verdict["local_file_message"] = ((refused or {}).get("data") or {}).get("message")

        print("\n--- verdict ---")
        print(json.dumps(verdict, ensure_ascii=False, indent=2))
    finally:
        try:
            proc.terminate()
            proc.wait(timeout=20)
        except Exception as exc:  # noqa: BLE001
            print(f"[read-arm] teardown issue: {exc}")
        log.close()
        try:
            tail = pathlib.Path(LOG_PATH).read_text(errors="replace").strip().splitlines()
            print("[read-arm] probe log tail:")
            for line in tail[-3:]:
                print(f"    {line[:140]}")
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
