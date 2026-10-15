"""Step-1 baseline: prove the existing CEF pipe + observe/act loop really runs.

Experiment-only harness. Launches the bundled probe with the private chat pipe
enabled (and *without* any CDP debug port), performs the ready/connected
handshake, then drives one observe -> act -> observe round trip over the pipe.

This exercises the *existing* driver path (act.js JS-synthesised events) so the
later native-input version has a comparable baseline. Nothing here is imported
by production code; the probe is terminated at the end of the run.
"""

from __future__ import annotations

import json
import os
import pathlib
import select
import subprocess
import sys
import time

BUNDLE = (
    "/Users/wuguirong/sourceCode/trilobite/experiments/cef-browser/target/"
    "c0-bundle/trilobite-cef-c0.app/Contents/MacOS/trilobite-cef-c0"
)
DATA_ROOT = "/tmp/trilobite-cef-step1"
LOG_PATH = "/tmp/trilobite-cef-step1.log"


class Pipe:
    def __init__(self, proc: subprocess.Popen) -> None:
        self.proc = proc
        self.next_id = 0

    def send(self, value: dict) -> None:
        self.proc.stdin.write(json.dumps(value, ensure_ascii=False) + "\n")
        self.proc.stdin.flush()

    def next_message(self, timeout: float = 20.0):
        """Return the next JSON object from the child, or None on timeout/EOF."""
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
                continue  # CEF's own stdout noise, not our protocol
        return None

    def op(self, kind: str, timeout: float = 20.0, **extra):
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


def describe(payload) -> str:
    if not isinstance(payload, dict):
        return f"<{type(payload).__name__}>"
    return json.dumps(payload, ensure_ascii=False)[:220]


def main() -> int:
    pathlib.Path(DATA_ROOT).mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    env["TLB_CEF_DATA_ROOT"] = DATA_ROOT
    env["TLB_CEF_CHAT_PIPE"] = "1"
    env.pop("TLB_CEF_DEBUG_PORT", None)  # no CDP: we are testing the native path

    log = open(LOG_PATH, "w")  # noqa: SIM115 - closed in finally
    print(f"[step1] launching probe (pipe mode, no CDP) data_root={DATA_ROOT}")
    proc = subprocess.Popen(
        [BUNDLE],
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=log,
        text=True,
        bufsize=1,
    )
    pipe = Pipe(proc)
    results = []

    try:
        hello = pipe.next_message(timeout=45)
        print(f"[step1] child handshake: {describe(hello)}")
        results.append(("child ready/version=1", hello == {"type": "ready", "version": 1}))
        if hello is None:
            return 1

        pipe.send({"type": "connected", "version": 1})
        time.sleep(0.5)

        observe1 = pipe.op("observe")
        ok1 = bool(observe1 and observe1.get("ok"))
        elements = ((observe1 or {}).get("data") or {}).get("elements") or []
        print(f"\n[step1] observe#1 ok={ok1} elements={len(elements)}")
        for element in elements[:12]:
            print(f"    {element}")
        results.append(("observe returns a bounded inventory", ok1 and len(elements) >= 2))

        by_name = {element.get("name"): element for element in elements}
        button = next((e for e in elements if "测试点击" in (e.get("name") or "")), None)
        field = next((e for e in elements if (e.get("type") or "") == "text"), None)
        link = next((e for e in elements if "示例网站" in (e.get("name") or "")), None)
        print(f"\n[step1] picked button={button} field={field} link={link}")
        results.append(("fixture exposes button + text input", button is not None and field is not None))

        if button is not None:
            clicked = pipe.op("act", action={"type": "click", "ref": button["ref"]})
            print(f"\n[step1] act click -> {describe((clicked or {}).get('data'))}")
            results.append(("click accepted by the existing path", bool(clicked and clicked.get("ok"))))

        if field is not None:
            typed = pipe.op("act", action={"type": "type", "ref": field["ref"], "text": "便携咖啡杯\n"})
            print(f"[step1] act type  -> {describe((typed or {}).get('data'))}")
            results.append(("type accepted by the existing path", bool(typed and typed.get("ok"))))

        scrolled = pipe.op("act", action={"type": "scroll", "dy": 300})
        print(f"[step1] act scroll-> {describe((scrolled or {}).get('data'))}")
        results.append(("scroll accepted by the existing path", bool(scrolled and scrolled.get("ok"))))

        observe2 = pipe.op("observe")
        data2 = (observe2 or {}).get("data") or {}
        elements2 = data2.get("elements") or []
        print(f"\n[step1] observe#2 ok={bool(observe2 and observe2.get('ok'))} title={data2.get('title')!r} scroll={data2.get('scroll')}")
        for element in elements2[:12]:
            print(f"    {element}")
        relabelled = any("已点击" in (element.get("name") or "") for element in elements2)
        results.append(("click effect observable in-protocol (button relabelled)", relabelled))
        results.append(("re-observe after actions still works", bool(observe2 and observe2.get("ok"))))

        bad = pipe.op("act", action={"type": "eval", "code": "alert(1)"})
        print(f"[step1] act eval (must be rejected) -> {describe(bad)}")
        results.append(("non-whitelisted action is rejected", bool(bad) and bad.get("ok") is False))

    finally:
        print("\n[step1] ---- summary ----")
        failed = 0
        for name, passed in results:
            print(f"  [{'PASS' if passed else 'FAIL'}] {name}")
            failed += 0 if passed else 1
        print(f"[step1] {len(results) - failed}/{len(results)} passed")
        try:
            proc.terminate()
            proc.wait(timeout=20)
            print(f"[step1] probe terminated rc={proc.returncode}")
        except Exception as exc:  # noqa: BLE001
            print(f"[step1] teardown issue: {exc}")
        log.close()
        try:
            tail = pathlib.Path(LOG_PATH).read_text(errors="replace").strip().splitlines()
            print("[step1] probe log tail:")
            for line in tail[-8:]:
                print(f"    {line[:150]}")
        except Exception:
            pass

    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
