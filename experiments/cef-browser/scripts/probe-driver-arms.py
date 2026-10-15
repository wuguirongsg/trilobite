"""Driver-arm harness: compare input injectors against one build.

Arms
----
native     CEF browser-level injection (`send_mouse_*` / `send_key_event`),
           the default and the point of this study.
synthetic  `TLB_CEF_INPUT=synthetic`: the legacy act.js JS-synthesised path,
           kept only so both arms can be measured on one binary.
manual     nothing is injected; a human performs the same actions in the window.

Every arm drives the same action set and reads its verdict out of the page
title, which the fixture probe mirrors there — so the entire comparison stays
inside the inventory protocol. No CDP attachment is involved at any point.

Experiment-only harness; the probe it launches is terminated on exit.
"""

from __future__ import annotations

import argparse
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
BUNDLE_APP = "/Users/wuguirong/sourceCode/trilobite/experiments/cef-browser/target/c0-bundle/trilobite-cef-c0.app"
DATA_ROOT = "/tmp/trilobite-cef-arms"
LOG_PATH = "/tmp/trilobite-cef-arms.log"


class Pipe:
    def __init__(self, proc: subprocess.Popen) -> None:
        self.proc = proc
        self.next_id = 0

    def send(self, value: dict) -> None:
        self.proc.stdin.write(json.dumps(value, ensure_ascii=False) + "\n")
        self.proc.stdin.flush()

    def next_message(self, timeout: float = 20.0):
        deadline = time.time() + timeout
        while time.time() < deadline:
            ready, _, _ = select.select([self.proc.stdout], [], [], max(0.1, deadline - time.time()))
            if not ready:
                continue
            line = self.proc.stdout.readline()
            if not line:
                return None
            line = line.strip()
            if not line:
                continue
            try:
                return json.loads(line)
            except json.JSONDecodeError:
                continue
        return None

    def op(self, kind: str, timeout: float = 30.0, **extra):
        self.next_id += 1
        ident = str(self.next_id)
        payload = {"kind": kind}
        payload.update(extra)
        self.send({"type": "op", "id": ident, "op": payload})
        deadline = time.time() + timeout
        while time.time() < deadline:
            value = self.next_message(timeout=max(0.5, deadline - time.time()))
            if value is None:
                return None
            if value.get("type") == "op_result" and value.get("id") == ident:
                return value
        return None

    def observe(self):
        result = self.op("observe")
        return (result or {}).get("data") or {}


def title_of(page: dict) -> str:
    return page.get("title") or ""


def free_loopback_port() -> int:
    """Ask the OS for a port the DevTools injector can bind."""
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", default="devtools", choices=["devtools", "native", "synthetic"],
                        help="injector under test; devtools is the shipped default")
    parser.add_argument("--manual", action="store_true", help="do not inject; wait for a human")
    parser.add_argument("--manual-wait", type=float, default=25.0)
    parser.add_argument("--activate", action="store_true", default=True,
                        help="bring the app to the front before injecting (default on)")
    parser.add_argument("--no-activate", dest="activate", action="store_false")
    args = parser.parse_args()

    pathlib.Path(DATA_ROOT).mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    env["TLB_CEF_DATA_ROOT"] = DATA_ROOT
    env["TLB_CEF_CHAT_PIPE"] = "1"
    # The devtools injector needs the loopback port; the other arms ignore it.
    env["TLB_CEF_DEBUG_PORT"] = str(free_loopback_port())
    # devtools is the built-in default, so only the comparison arms pin a mode.
    env.pop("TLB_CEF_INPUT", None)
    if not args.manual and args.input != "devtools":
        env["TLB_CEF_INPUT"] = args.input

    arm = "manual" if args.manual else args.input
    print(f"=== arm: {arm} ===")
    log = open(LOG_PATH, "w")  # noqa: SIM115 - closed in finally
    proc = subprocess.Popen(
        [BUNDLE], env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=log, text=True, bufsize=1,
    )
    pipe = Pipe(proc)
    verdict: dict = {"arm": arm}

    if args.activate:
        # Bring the already-running app to the front. Keyboard and wheel events
        # are delivered to the *focused* widget, unlike mouse events which are
        # routed by coordinate — so a background window may never see them.
        subprocess.run(["open", BUNDLE_APP], check=False)
        time.sleep(1.5)
        verdict["activated"] = True

    def record(key: str, value) -> None:
        verdict[key] = value
        print(f"  {key}: {value}")

    try:
        hello = pipe.next_message(timeout=45)
        if hello is None:
            print("no handshake from the probe")
            return 1
        pipe.send({"type": "connected", "version": 1})
        time.sleep(0.4)

        page = pipe.observe()
        record("baseline_title", title_of(page))
        record("baseline_scroll_y", (page.get("scroll") or {}).get("y"))
        elements = page.get("elements") or []
        button = next((e for e in elements if "测试点击" in (e.get("name") or "")), None)
        field = next((e for e in elements if (e.get("type") or "") == "text"), None)
        record("button_ref", (button or {}).get("ref"))
        record("field_ref", (field or {}).get("ref"))

        if args.manual:
            print(f"\n  请在窗口里手动完成：点击「测试点击」→ 在中文输入框里输入文字并按回车 → 向下滚动。等待 {args.manual_wait:.0f} 秒…")
            time.sleep(args.manual_wait)
        else:
            if button:
                clicked = pipe.op("act", action={"type": "click", "ref": button["ref"]})
                record("click_reply", (clicked or {}).get("data"))
            if field:
                typed = pipe.op("act", action={"type": "type", "ref": field["ref"], "text": "便携咖啡杯\n"})
                record("type_reply", (typed or {}).get("data"))
            scrolled = pipe.op("act", action={"type": "scroll", "dy": 600})
            record("scroll_reply", (scrolled or {}).get("data"))

        after = pipe.observe()
        record("title_after", title_of(after))
        record("scroll_y_after", (after.get("scroll") or {}).get("y"))
        record("button_name_after", next(
            (e.get("name") for e in (after.get("elements") or []) if (e.get("type") or "") == "submit"),
            None,
        ))

        title = title_of(after)
        trusted = "click=trusted" in title
        synthetic = "click=SYNTHETIC" in title
        record("click_trusted", trusted)
        record("click_synthetic", synthetic)
        record("has_mousemove", "mousemove=" in title)
        record("input_trusted", "input=trusted" in title)
        record("keydown_trusted", "keydown=trusted" in title)
        record("webdriver_absent", "no-webdriver" in title)

        print("\n--- verdict ---")
        print(json.dumps(verdict, ensure_ascii=False, indent=2))

    finally:
        try:
            proc.terminate()
            proc.wait(timeout=20)
        except Exception:  # noqa: BLE001
            pass
        log.close()

    return 0


if __name__ == "__main__":
    sys.exit(main())
