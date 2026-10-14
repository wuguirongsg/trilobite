"""Spike: can Playwright attach to our embedded CEF browser over CDP?

Experiment-only harness. It launches the bundled probe with
`TLB_CEF_DEBUG_PORT` set (loopback, random free port, dedicated data root),
then measures:

  1. CDP endpoint reachability (`/json/version`, `/json/list`)
  2. which targets the port exposes — in particular whether the trusted
     right-hand panel leaks into the same endpoint as the content page
  3. bind address (127.0.0.1 only, or wider?)
  4. `playwright.chromium.connect_over_cdp` success
  5. per-domain coverage: Target / DOM / Runtime / Page / Input
  6. Playwright high-level API (evaluate / inner_text / goto)

Nothing here is imported by production code. The probe is terminated at the
end of the run; the debug port only lives for the duration of this script.
"""

from __future__ import annotations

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
DATA_ROOT = "/tmp/trilobite-cef-spike"
LOG_PATH = "/tmp/trilobite-cef-spike.log"


def free_loopback_port() -> int:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


def get_json(url: str, timeout: float = 1.5):
    with urllib.request.urlopen(url, timeout=timeout) as response:
        return json.load(response)


def main() -> int:
    port = free_loopback_port()
    pathlib.Path(DATA_ROOT).mkdir(parents=True, exist_ok=True)
    endpoint = f"http://127.0.0.1:{port}"

    env = dict(os.environ)
    env["TLB_CEF_DATA_ROOT"] = DATA_ROOT
    env["TLB_CEF_DEBUG_PORT"] = str(port)
    env.pop("TLB_CEF_CHAT_PIPE", None)

    print(f"[spike] launching probe: debug_port={port} data_root={DATA_ROOT}")
    log = open(LOG_PATH, "w")  # noqa: SIM115 - closed in finally
    proc = subprocess.Popen(
        [BUNDLE], env=env, stdout=log, stderr=subprocess.STDOUT, text=True
    )

    version = None
    try:
        deadline = time.time() + 60
        while time.time() < deadline:
            if proc.poll() is not None:
                print(f"[spike] probe exited early rc={proc.returncode}")
                break
            try:
                version = get_json(endpoint + "/json/version")
                break
            except Exception:
                time.sleep(0.5)

        print("\n=== 1) CDP /json/version ===")
        if version is None:
            print("UNREACHABLE — CEF did not expose a CDP endpoint")
        else:
            print(json.dumps(version, ensure_ascii=False, indent=2)[:600])

        if version is not None:
            print("\n=== 2) /json/list targets (trusted-panel leak check) ===")
            try:
                targets = get_json(endpoint + "/json/list")
            except Exception as exc:  # noqa: BLE001
                targets = []
                print(f"/json/list failed: {type(exc).__name__}: {exc}")
            for target in targets:
                print(
                    "  type={t:<10} title={ti!r} url={u!r}".format(
                        t=target.get("type"),
                        ti=(target.get("title") or "")[:40],
                        u=(target.get("url") or "")[:70],
                    )
                )
            print(f"  -> total targets: {len(targets)}")

        print("\n=== 3) bind address ===")
        try:
            out = subprocess.run(
                ["lsof", "-nP", f"-iTCP:{port}", "-sTCP:LISTEN"],
                capture_output=True,
                text=True,
                timeout=15,
            )
            print(out.stdout.strip() or "(lsof: no listener line)")
        except Exception as exc:  # noqa: BLE001
            print(f"lsof failed: {type(exc).__name__}: {exc}")

        if version is not None:
            print("\n=== 4/5/6) Playwright over CDP ===")
            try:
                from playwright.sync_api import sync_playwright
            except Exception as exc:  # noqa: BLE001
                print(f"playwright import failed ({sys.executable}): {exc}")
            else:
                try:
                    with sync_playwright() as pw:
                        browser = pw.chromium.connect_over_cdp(endpoint)
                        print(f"connect_over_cdp: OK (browser.version={browser.version})")
                        context = browser.contexts[0]
                        pages = context.pages
                        print(f"pages in default context: {len(pages)}")
                        for index, candidate in enumerate(pages):
                            print(f"  page[{index}] url={candidate.url!r}")

                        if pages:
                            page = pages[0]
                            fixture_url = page.url
                            checks: list[tuple[str, str, str]] = []

                            def check(name: str, fn) -> None:
                                try:
                                    checks.append((name, "PASS", str(fn())[:110]))
                                except Exception as exc:  # noqa: BLE001
                                    checks.append(
                                        (name, "FAIL", f"{type(exc).__name__}: {exc}"[:110])
                                    )

                            check(
                                "page.goto(fixture)",
                                lambda: page.goto(
                                    fixture_url, wait_until="domcontentloaded", timeout=20000
                                )
                                is not None,
                            )
                            check("page.evaluate", lambda: page.evaluate("document.title"))
                            check("page.inner_text", lambda: page.inner_text("body")[:50])

                            session = context.new_cdp_session(page)
                            check(
                                "Target.getTargets",
                                lambda: len(
                                    session.send("Target.getTargets")["targetInfos"]
                                ),
                            )
                            check(
                                "DOM.getDocument",
                                lambda: session.send("DOM.getDocument", {"depth": 1})[
                                    "root"
                                ]["nodeName"],
                            )
                            check(
                                "Runtime.evaluate",
                                lambda: session.send(
                                    "Runtime.evaluate",
                                    {"expression": "1+1", "returnByValue": True},
                                )["result"]["value"],
                            )
                            check(
                                "Input.dispatchMouseEvent",
                                lambda: session.send(
                                    "Input.dispatchMouseEvent",
                                    {
                                        "type": "mousePressed",
                                        "x": 12,
                                        "y": 12,
                                        "button": "left",
                                        "clickCount": 1,
                                    },
                                ),
                            )
                            check(
                                "Page.navigate",
                                lambda: session.send(
                                    "Page.navigate", {"url": "about:blank"}
                                )["frameId"][:10],
                            )

                            print("\n--- domain / API coverage ---")
                            for name, status, detail in checks:
                                print(f"  [{status}] {name}: {detail}")

                        print("\n=== 7) real interaction on the content page ===")
                        content = None
                        for candidate in context.pages:
                            try:
                                if candidate.evaluate("document.title") == "手动浏览测试页":
                                    content = candidate
                                    break
                            except Exception:  # noqa: BLE001, PERF203
                                continue
                        if content is None:
                            print("content page not found among targets")
                        else:
                            print(f"content page url prefix: {content.url[:48]}...")
                            try:
                                content.fill("#query", "测试咖啡杯")
                                print(
                                    "  fill #query   ->",
                                    content.evaluate(
                                        "document.querySelector('#query').value"
                                    ),
                                )
                                content.click("button")
                                print("  click button  ->", content.inner_text("#result"))
                                content.mouse.wheel(0, 300)
                                print(
                                    "  wheel 300     -> scrollY =",
                                    content.evaluate("window.scrollY"),
                                )
                                shot = content.screenshot()
                                print("  screenshot    ->", len(shot), "bytes")
                            except Exception as exc:  # noqa: BLE001
                                print(f"  interaction FAILED: {type(exc).__name__}: {exc}")
                        browser.close()
                except Exception as exc:  # noqa: BLE001
                    print(f"playwright FAILED: {type(exc).__name__}: {exc}")
    finally:
        try:
            proc.terminate()
            proc.wait(timeout=20)
            print(f"\n[spike] probe terminated rc={proc.returncode}")
        except Exception as exc:  # noqa: BLE001
            print(f"[spike] teardown issue: {exc}")
        log.close()
        try:
            tail = pathlib.Path(LOG_PATH).read_text(errors="replace").strip().splitlines()
            print("[spike] probe log tail:")
            for line in tail[-6:]:
                print(f"    {line[:160]}")
        except Exception:
            pass

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
