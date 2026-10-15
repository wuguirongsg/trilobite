"""CDP-input arm: drive the CEF page through the browser input pipeline.

Why this arm exists
-------------------
``Input.dispatchMouseEvent`` / ``Input.dispatchKeyEvent`` / ``Input.insertText``
are the commands behind every trusted event Playwright generates: they enter the
browser's own input pipeline, so the page sees ``isTrusted: true``. That is the
mechanism we are measuring here, not Playwright itself.

Deliberately minimal CDP surface
--------------------------------
This harness never enables the ``Runtime`` domain — the ``Runtime.enable`` leak
is exactly what bot detectors look for when they test for an attached debugger.
The only CDP surface used is:

* plain HTTP ``/json/list`` to locate the page and read its title,
* page-level ``Input.*`` commands on that page's websocket.

Geometry comes from the host's own inventory over the private chat pipe, and the
verdict is read back out of the page title, so no script evaluation happens
anywhere in this harness.
"""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import socket
import subprocess
import sys
import time
import urllib.request

BUNDLE = (
    "/Users/wuguirong/sourceCode/trilobite/experiments/cef-browser/target/"
    "c0-bundle/trilobite-cef-c0.app/Contents/MacOS/trilobite-cef-c0"
)
DATA_ROOT = "/tmp/trilobite-cef-cdp-arm"
LOG_PATH = "/tmp/trilobite-cef-cdp-arm.log"
CONTENT_TITLE_PREFIX = "手动浏览测试页"


def free_loopback_port() -> int:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


def get_json(url: str, timeout: float = 2.0):
    with urllib.request.urlopen(url, timeout=timeout) as response:
        return json.load(response)


class Pipe:
    """Newline-delimited JSON over the probe's private chat pipe."""

    def __init__(self, proc: subprocess.Popen):
        self.proc = proc
        self.next_id = 0

    def next(self, want: str, timeout: float = 25.0):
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

    def op(self, kind: str, **extra):
        self.next_id += 1
        ident = str(self.next_id)
        payload = {"kind": kind}
        payload.update(extra)
        self.send({"type": "op", "id": ident, "op": payload})
        deadline = time.time() + 25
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


def find_elements(inventory: dict) -> dict:
    wanted = {}
    for element in inventory.get("elements") or []:
        name = element.get("name") or ""
        if name.startswith("测试点击"):
            wanted["button"] = element
        elif name.startswith("例如") or "便携咖啡杯" in name:
            wanted["field"] = element
    return wanted


def centre(element: dict) -> tuple[float, float]:
    rect = element.get("rect") or {}
    return (
        rect.get("x", 0) + rect.get("w", 0) / 2,
        rect.get("y", 0) + rect.get("h", 0) / 2,
    )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--keep-open", action="store_true")
    args = parser.parse_args()

    port = free_loopback_port()
    pathlib.Path(DATA_ROOT).mkdir(parents=True, exist_ok=True)
    endpoint = f"http://127.0.0.1:{port}"

    env = dict(os.environ)
    env["TLB_CEF_DATA_ROOT"] = DATA_ROOT
    env["TLB_CEF_DEBUG_PORT"] = str(port)
    env["TLB_CEF_CHAT_PIPE"] = "1"
    env.pop("TLB_CEF_INPUT", None)

    print(f"[cdp-arm] launching probe: debug_port={port}")
    log = open(LOG_PATH, "w")  # noqa: SIM115 - closed in finally
    proc = subprocess.Popen(
        [BUNDLE], env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=log, text=True, bufsize=1,
    )
    verdict: dict = {"arm": "cdp-input"}
    try:
        pipe = Pipe(proc)
        if pipe.next("ready") is None:
            print("[cdp-arm] probe never became ready")
            return 1
        pipe.send({"type": "connected", "version": 1})
        time.sleep(0.8)

        # --- geometry from the host's own inventory (no CDP for this part) ---
        observed = pipe.op("observe") or {}
        inventory = observed.get("data") or {}
        elements = find_elements(inventory)
        viewport = inventory.get("viewport") or {"w": 900, "h": 600}
        print(f"[cdp-arm] inventory: {len(inventory.get('elements') or [])} elements,"
              f" viewport={viewport}, found={sorted(elements)}")
        if "button" not in elements or "field" not in elements:
            print("[cdp-arm] test page shape not recognised; aborting")
            return 1

        # --- locate the content page on the CDP endpoint ---
        targets = get_json(endpoint + "/json/list")
        content = None
        for target in targets:
            if (target.get("title") or "").startswith(CONTENT_TITLE_PREFIX):
                content = target
        print(f"[cdp-arm] targets={len(targets)}"
              f" content_type={content and content.get('type')}")
        if content is None:
            print("[cdp-arm] content page target not found")
            return 1
        ws_url = content.get("webSocketDebuggerUrl")
        print(f"[cdp-arm] websocket={ws_url}")

        from websockets.sync.client import connect

        counter = 0
        methods: list[str] = []

        def command(conn, method: str, **params):
            nonlocal counter
            counter += 1
            ident = counter
            methods.append(method)
            conn.send(json.dumps({"id": ident, "method": method, "params": params}))
            while True:
                payload = json.loads(conn.recv())
                if payload.get("id") == ident:
                    if "error" in payload:
                        print(f"[cdp-arm] !! {method} -> {payload['error']}")
                    return payload

        bx, by = centre(elements["button"])
        fx, fy = centre(elements["field"])
        vx, vy = viewport.get("w", 900) / 2, viewport.get("h", 600) / 2

        with connect(ws_url, max_size=None, open_timeout=8) as conn:
            # 1) click the button through the browser input pipeline
            command(conn, "Input.dispatchMouseEvent", type="mouseMoved",
                    x=bx, y=by, button="none")
            time.sleep(0.05)
            command(conn, "Input.dispatchMouseEvent", type="mousePressed",
                    x=bx, y=by, button="left", clickCount=1)
            time.sleep(0.04)
            command(conn, "Input.dispatchMouseEvent", type="mouseReleased",
                    x=bx, y=by, button="left", clickCount=1)
            time.sleep(0.25)

            # 2) focus the text field, then type: ASCII via key events, then a
            #    Chinese run via insertText (which is what an IME produces).
            command(conn, "Input.dispatchMouseEvent", type="mousePressed",
                    x=fx, y=fy, button="left", clickCount=1)
            time.sleep(0.04)
            command(conn, "Input.dispatchMouseEvent", type="mouseReleased",
                    x=fx, y=fy, button="left", clickCount=1)
            time.sleep(0.15)
            for ch in "ab":
                code = ord(ch.upper())
                command(conn, "Input.dispatchKeyEvent", type="keyDown", text=ch,
                        unmodifiedText=ch, key=ch,
                        windowsVirtualKeyCode=code, nativeVirtualKeyCode=code)
                command(conn, "Input.dispatchKeyEvent", type="keyUp", key=ch,
                        windowsVirtualKeyCode=code, nativeVirtualKeyCode=code)
                time.sleep(0.04)
            command(conn, "Input.insertText", text="便携咖啡杯")
            time.sleep(0.15)

            # 3) wheel scroll
            command(conn, "Input.dispatchMouseEvent", type="mouseWheel",
                    x=vx, y=vy, deltaX=0, deltaY=600)
            time.sleep(0.5)

        print(f"[cdp-arm] CDP commands sent: {len(methods)}"
              f" ({', '.join(sorted(set(methods)))})")

        # --- read the verdict back out ---
        time.sleep(0.3)
        after = None
        for target in get_json(endpoint + "/json/list"):
            if (target.get("title") or "").startswith(CONTENT_TITLE_PREFIX):
                after = target
        title = (after or {}).get("title") or ""
        print(f"[cdp-arm] title after: {title!r}")

        scroll = (pipe.op("observe") or {}).get("data", {}).get("scroll") or {}
        print(f"[cdp-arm] inventory scroll after: {scroll}")

        def trusted(channel: str) -> bool:
            return f"{channel}=trusted" in title

        def synthetic(channel: str) -> bool:
            return f"{channel}=SYNTHETIC" in title

        verdict.update({
            "commands": sorted(set(methods)),
            "title_after": title,
            "scroll_after": scroll,
            "click_trusted": trusted("click"),
            "click_synthetic": synthetic("click"),
            "has_pointerdown": "pointerdown=trusted" in title,
            "has_mousemove": "mousemove=trusted" in title,
            "keydown_trusted": trusted("keydown"),
            "input_trusted": trusted("input"),
            "wheel_trusted": trusted("wheel"),
            "scroll_trusted": trusted("scroll"),
            "webdriver_absent": "no-webdriver" in title,
        })
        print("\n--- verdict ---")
        print(json.dumps(verdict, ensure_ascii=False, indent=2))

        if args.keep_open:
            input("[cdp-arm] press enter to stop the probe...")
    finally:
        try:
            proc.terminate()
            proc.wait(timeout=20)
            print(f"[cdp-arm] probe terminated rc={proc.returncode}")
        except Exception as exc:  # noqa: BLE001
            print(f"[cdp-arm] teardown issue: {exc}")
        log.close()
        try:
            tail = pathlib.Path(LOG_PATH).read_text(errors="replace").strip().splitlines()
            print("[cdp-arm] probe log tail:")
            for line in tail[-4:]:
                print(f"    {line[:150]}")
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
