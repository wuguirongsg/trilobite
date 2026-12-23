"""Isolated native CEF restart regression; run using the sidecar Python env."""
import base64
import json
import os
import pathlib
import queue
import socket
import subprocess
import tempfile
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from playwright.sync_api import sync_playwright

ROOT = pathlib.Path(tempfile.mkdtemp(prefix="tbrowser-session-ui-"))
CRATE = pathlib.Path(__file__).resolve().parents[1]
OUT = CRATE.parents[1] / "output/playwright"
OUT.mkdir(parents=True, exist_ok=True)
HELPER = ROOT / "native-events"
subprocess.run(["xcrun", "swiftc", "-module-cache-path", str(ROOT / "swift-cache"),
                str(pathlib.Path(__file__).with_name("native-ui-events.swift")), "-o", str(HELPER)], check=True)


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        title = "页面 " + self.path.strip("/").upper()
        cookie = self.headers.get("Cookie", "")
        body = f"<html><head><title>{title}</title></head><body><h1>{title}</h1><p id='cookie'>{cookie}</p></body></html>".encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Set-Cookie", "synthetic_session=kept; Max-Age=3600; Path=/; SameSite=Lax")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args):
        pass


SERVER = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
threading.Thread(target=SERVER.serve_forever, daemon=True).start()
URL = f"http://127.0.0.1:{SERVER.server_port}"
STATE = ROOT / "cef-c0-profile/tbrowser-session.json"


def state():
    return json.loads(STATE.read_text())


class Run:
    def __init__(self, pw, index):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        env = os.environ.copy()
        env.pop("TLB_CEF_URL", None)
        env.update(TLB_CEF_DATA_ROOT=str(ROOT), TLB_CEF_DEBUG_PORT=str(port),
                   TLB_CEF_FIXTURE_PORT=str(SERVER.server_port), TLB_CEF_CHAT_PIPE="1")
        self.log = (ROOT / f"cef-{index}.log").open("w")
        self.process = subprocess.Popen([str(CRATE / "target/c0-bundle/trilobite-cef-c0.app/Contents/MacOS/trilobite-cef-c0")],
                                        env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self.log, text=True)
        self.messages = queue.Queue()

        def read():
            for line in self.process.stdout:
                try:
                    self.messages.put(json.loads(line))
                except ValueError:
                    pass
        threading.Thread(target=read, daemon=True).start()
        assert self.messages.get(timeout=15) == {"type": "ready", "version": 1}
        self.process.stdin.write('{"type":"connected","version":1}\n')
        self.process.stdin.flush()
        for _ in range(100):
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list", timeout=1) as response:
                    targets = json.load(response)
                if any(target.get("title") == "浏览器导航" for target in targets):
                    break
            except Exception:
                pass
            assert self.process.poll() is None
            time.sleep(.1)
        self.browser = pw.chromium.connect_over_cdp(f"http://127.0.0.1:{port}")
        for _ in range(100):
            self.toolbar = next((page for page in self.pages() if page.title() == "浏览器导航"), None)
            if self.toolbar:
                break
            time.sleep(.1)
        assert self.toolbar
        self.tc = self.toolbar.context.new_cdp_session(self.toolbar)
        self.wait(lambda: self.toolbar.locator(".tab").count() > 0)
        print("RUN", index, self.toolbar.locator("body").aria_snapshot(), flush=True)

    def pages(self):
        return [page for context in self.browser.contexts for page in context.pages]

    def wait(self, predicate):
        for _ in range(150):
            if predicate():
                return
            time.sleep(.08)
        raise AssertionError("condition did not settle")

    def click(self, page, selector):
        # CEF cancels these form navigations in the host. Direct trusted input
        # avoids Playwright waiting for a navigation that intentionally won't commit.
        session = page.context.new_cdp_session(page)
        expression = "(()=>{const e=document.querySelector(" + json.dumps(selector) + ");if(!e)throw Error('missing');const r=e.getBoundingClientRect();return {x:r.x+r.width/2,y:r.y+r.height/2};})()"
        point = session.send("Runtime.evaluate", {"expression": expression, "returnByValue": True})["result"]["value"]
        for kind in ("mousePressed", "mouseReleased"):
            session.send("Input.dispatchMouseEvent", {"type": kind, **point, "button": "left", "clickCount": 1})

    def page(self, title):
        self.wait(lambda: any(page.title() == title for page in self.pages()))
        return next(page for page in self.pages() if page.title() == title)

    def select(self, title):
        tab_id = self.toolbar.evaluate("title=>[...document.querySelectorAll('.tab')].find(tab=>tab.querySelector('.label').textContent===title).dataset.tabId", title)
        self.click(self.toolbar, f'.tab[data-tab-id="{tab_id}"] .label')
        self.wait(lambda: self.toolbar.locator(".tab.active .label").text_content() == title)

    def navigate(self, suffix):
        self.toolbar.evaluate("document.getElementById('address').focus();document.getElementById('address').select()")
        self.tc.send("Input.insertText", {"text": URL + suffix})
        self.click(self.toolbar, "#go")
        self.wait(lambda: self.toolbar.locator("#address").get_attribute("data-current") == URL + suffix)
        return self.page("页面 " + suffix.strip("/").upper())

    def new(self):
        self.click(self.toolbar, ".newtab")
        self.wait(lambda: self.toolbar.locator(".tab.active .label").text_content() == "新标签页 · Tbrowser")

    def save_mode(self, mode):
        home = self.page("新标签页 · Tbrowser")
        self.click(home, 'nav a')
        settings = self.page("设置 · Tbrowser")
        print(settings.locator("body").aria_snapshot(), flush=True)
        self.click(settings, f'input[value="{mode}"]')
        self.click(settings, 'button[type="submit"]')
        self.wait(lambda: settings.locator("#save-status").text_content() == "已保存，下次启动生效")
        assert state()["startup"] == mode
        return settings

    def capture(self, page, name):
        session = page.context.new_cdp_session(page)
        for width in (1180, 640):
            session.send("Emulation.setDeviceMetricsOverride", {"width": width, "height": 668, "deviceScaleFactor": 1, "mobile": False})
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            data = session.send("Page.captureScreenshot", {})["data"]
            (OUT / f"tbrowser-{name}-{width}.png").write_bytes(base64.b64decode(data))
        session.send("Emulation.clearDeviceMetricsOverride")

    def quit(self):
        subprocess.run([str(HELPER), str(self.process.pid), "quit"], check=True)
        assert self.process.wait(timeout=20) == 0
        self.log.close()

    def cleanup(self):
        if self.process.poll() is None:
            self.process.kill()
            self.process.wait(timeout=10)
        self.log.close()


print("root", ROOT, flush=True)
run = None
try:
    with sync_playwright() as pw:
        run = Run(pw, 1)
        home = run.page("新标签页 · Tbrowser")
        run.capture(home, "home")
        settings = run.save_mode("new_tab")
        run.click(settings, 'input[value="restore"]')
        run.wait(lambda: settings.locator("#save-status").text_content() == "有未保存的更改")
        assert state()["startup"] == "new_tab"
        run.click(settings, 'input[value="new_tab"]')
        run.wait(lambda: settings.locator("#save-status").text_content() == "")
        run.click(settings, 'button[type="submit"]')
        run.wait(lambda: settings.locator("#save-status").text_content() == "已保存，下次启动生效")
        print("PASS save/change/unsaved feedback/return/save updates status without changing preference early", flush=True)
        run.capture(settings, "settings")
        run.click(run.toolbar, ".tab.active .close")
        run.wait(lambda: run.toolbar.locator(".tab").count() == 1)
        run.navigate("/a")
        run.new(); run.navigate("/b")
        run.new(); run.navigate("/c")
        run.click(run.toolbar, ".tab.active .close")
        run.wait(lambda: run.toolbar.locator(".tab").count() == 2)
        run.select("页面 A")
        run.wait(lambda: state()["tabs"] == [URL + "/a", URL + "/b"] and state()["active"] == 0)
        run.quit()
        assert state()["tabs"] == [URL + "/a", URL + "/b"]
        print("PASS save preference, remove closed tab, preserve ordered tabs on native Quit", flush=True)

        run = Run(pw, 2)
        run.wait(lambda: run.toolbar.locator(".tab").count() == 1)
        assert run.toolbar.locator(".tab.active .label").text_content() == "新标签页 · Tbrowser"
        run.save_mode("restore")
        run.click(run.toolbar, ".tab.active .close")
        run.wait(lambda: run.toolbar.locator(".tab").count() == 1)
        run.navigate("/a"); run.new(); run.navigate("/b"); run.select("页面 A")
        run.quit()
        print("PASS new-tab startup and switching setting back to restore", flush=True)

        run = Run(pw, 3)
        run.wait(lambda: run.toolbar.locator(".tab").count() == 2 and run.toolbar.locator(".tab.active .label").text_content() == "页面 A")
        assert [page for page in run.toolbar.locator(".tab .label").all_text_contents()] == ["页面 A", "页面 B"]
        assert "synthetic_session=kept" in run.page("页面 B").locator("#cookie").text_content()
        run.select("页面 B"); run.click(run.toolbar, ".tab.active .close")
        run.wait(lambda: state()["tabs"] == [URL + "/a"])
        run.process.kill(); run.process.wait(timeout=10); run.log.close()
        print("PASS restores order, active position and profile cookie; live session survives abrupt exit", flush=True)

        run = Run(pw, 4)
        run.wait(lambda: run.toolbar.locator(".tab.active .label").text_content() == "页面 A")
        assert run.toolbar.locator(".tab").count() == 1
        run.click(run.toolbar, ".tab.active .close")
        assert run.process.wait(timeout=20) == 0
        run.log.close()
        assert state()["tabs"] == []
        print("PASS explicitly closing final tab clears restore session and exits 0", flush=True)

        run = Run(pw, 5)
        run.page("新标签页 · Tbrowser")
        assert run.toolbar.locator(".tab").count() == 1
        run.quit()
        print("PASS empty saved session opens new home; all restart cycles completed", flush=True)
finally:
    if run:
        run.cleanup()
    SERVER.shutdown()
