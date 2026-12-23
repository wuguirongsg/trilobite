"""Isolated headed Playwright session spike; never imported by production.

Default: a real person clicks fixture login and returns control on each site.
--automated simulates those clicks, NOT a human acceptance test.
No real accounts, remote sites, model calls, purchase, or payment are involved.
"""

from __future__ import annotations

import argparse
import json
import secrets
import tempfile
import threading
import time
import urllib.parse
from contextlib import ExitStack
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from playwright.sync_api import sync_playwright


class Fixture:
    def __init__(self, host: str, name: str):
        self.host = host
        self.name = name
        self.nonce = secrets.token_urlsafe(24)
        self.returned = threading.Event()
        fixture = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                pass

            def reply(self, body: str, *, cookie: bool = False):
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'")
                if cookie:
                    self.send_header("Set-Cookie", "fixture_login=yes; Path=/; Max-Age=86400; HttpOnly; SameSite=Strict")
                self.end_headers()
                self.wfile.write(body.encode())

            def valid_host(self):
                return self.headers.get("Host") == urllib.parse.urlsplit(fixture.url).netloc

            def do_GET(self):
                if not self.valid_host() or self.path != "/":
                    self.send_error(404)
                    return
                logged_in = "fixture_login=yes" in self.headers.get("Cookie", "")
                status = "已登录（虚构测试账号）" if logged_in else "未登录"
                content = (
                    '<section id="data">订单 TEST-001：咖啡杯，数量 2</section>'
                    if fixture.name == "订单站" else
                    '<section id="data">候选商品：咖啡杯，测试单价 12 元</section>'
                ) if logged_in else '<section id="data">请先人工测试登录</section>'
                self.reply(f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
                <title>协作测试 · {fixture.name}</title><style>
                body{{font:18px system-ui;margin:60px;line-height:1.7;color:#172330}}
                button,input{{font:inherit;padding:10px;margin:8px 0}} section{{margin:24px 0}}
                </style><h1>{fixture.name} · 本地协作测试</h1>
                <p>这里只使用虚构数据，没有真实登录、采购或付款。</p>
                <p id="login-status">{status}</p>{content}
                <form method="post" action="/login"><input type="hidden" name="nonce" value="{fixture.nonce}">
                <button>1. 人工测试登录（无需密码）</button></form>
                <form method="post" action="/return"><input type="hidden" name="nonce" value="{fixture.nonce}">
                <button {'' if logged_in else 'disabled'}>2. 登录完成，交还给 Agent 测试驱动</button></form>
                </html>""")

            def do_POST(self):
                if not self.valid_host():
                    self.send_error(403)
                    return
                size = int(self.headers.get("Content-Length", "0"))
                if size > 512:
                    self.send_error(413)
                    return
                fields = urllib.parse.parse_qs(self.rfile.read(size).decode())
                origin = self.headers.get("Origin")
                if fields.get("nonce") != [fixture.nonce] or (origin and origin != fixture.url.rstrip("/")):
                    self.send_error(403)
                    return
                if self.path == "/login":
                    self.reply('<p>测试登录完成。请返回上一页并刷新，然后点击“交还”。</p><a href="/">返回测试页</a>', cookie=True)
                elif self.path == "/return" and "fixture_login=yes" in self.headers.get("Cookie", ""):
                    self.reply("<p>已交还操作权，测试驱动将继续。</p>")
                    fixture.returned.set()
                else:
                    self.send_error(403)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://{host}:{self.server.server_port}/"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)

    def simulate_human(self, page):
        """Fixture test actor bypasses the agent API; never evidence of human input."""
        page.get_by_role("button", name="1. 人工测试登录（无需密码）").click()
        page.get_by_role("link", name="返回测试页").click()
        page.get_by_role("button", name="2. 登录完成，交还给 Agent 测试驱动").click()


class Session:
    """Single-threaded prototype gate, not production input fencing."""

    def __init__(self, pw, profile: Path, fixtures: list[Fixture]):
        self.context = pw.chromium.launch_persistent_context(
            str(profile), headless=False, chromium_sandbox=True,
            viewport={"width": 1100, "height": 760},
        )
        self.allowed = {urllib.parse.urlsplit(f.url).netloc for f in fixtures}
        self.context.route("**/*", self.route)
        self.owner = "agent"
        self.calls = 0

    def route(self, route):
        parsed = urllib.parse.urlsplit(route.request.url)
        if parsed.scheme == "http" and parsed.netloc in self.allowed:
            route.continue_()
        else:
            route.abort()

    def command(self, fn):
        if self.owner != "agent":
            raise PermissionError("人工接管期间禁止 Agent 读取或操作")
        self.calls += 1
        return fn()

    def close(self):
        self.context.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--automated", action="store_true")
    parser.add_argument("--wait-seconds", type=int, default=600)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[3]
    output = root / "output" / "playwright"
    output.mkdir(parents=True, exist_ok=True)
    profile = Path(tempfile.mkdtemp(prefix="headed-session-", dir=output))
    checks = []

    def passed(name):
        checks.append(name)
        print(f"PASS {name}", flush=True)

    with ExitStack() as stack:
        fixtures = []
        for host, name in (("127.0.0.1", "订单站"), ("localhost", "采购站")):
            fixture = Fixture(host, name)
            stack.callback(fixture.close)
            fixtures.append(fixture)
        with sync_playwright() as pw:
            session = Session(pw, profile, fixtures)
            try:
                for fixture in fixtures:
                    page = session.command(session.context.new_page)
                    session.command(lambda: page.goto(fixture.url))
                    session.command(page.bring_to_front)
                    assert "未登录" in session.command(lambda: page.locator("#login-status").inner_text())
                    passed(f"{fixture.name}: 初始未登录与站点隔离")
                    session.owner = "human"
                    before = session.calls
                    for operation in (lambda: page.inner_text("body"), lambda: page.reload()):
                        try:
                            session.command(operation)
                        except PermissionError:
                            pass
                        else:
                            raise AssertionError("接管期间命令未被拒绝")
                    assert session.calls == before
                    passed(f"{fixture.name}: 人工阶段读取/操作被拒绝")
                    print(f"WAITING_FOR_HUMAN {fixture.name}: {fixture.url} 请点击测试登录，返回测试页后点击交还。", flush=True)
                    if args.automated:
                        fixture.simulate_human(page)
                    deadline = time.monotonic() + args.wait_seconds
                    while not fixture.returned.is_set():
                        if time.monotonic() >= deadline:
                            raise TimeoutError("等待人工交还超时，未宣称人工验收通过")
                        # Sync Playwright must pump events for route callbacks. This
                        # services network/UI events only; no DOM or input is read.
                        page.wait_for_timeout(250)
                    session.owner = "agent"
                    session.command(lambda: page.goto(fixture.url))
                    data = session.command(lambda: page.locator("#data").inner_text())
                    assert ("TEST-001" if fixture.name == "订单站" else "测试单价") in data
                    passed(f"{fixture.name}: 交还后重新感知并读取结果")
                    session.command(lambda: page.screenshot(path=str(output / f"headed-{fixture.host}-{'auto' if args.automated else 'manual'}.png")))
                assert len(session.context.pages) >= 2
                passed("同一上下文多标签跨站操作")
            finally:
                session.close()
            restored = Session(pw, profile, fixtures)
            try:
                for fixture in fixtures:
                    page = restored.command(restored.context.new_page)
                    restored.command(lambda: page.goto(fixture.url))
                    assert "已登录" in restored.command(lambda: page.locator("#login-status").inner_text())
                    passed(f"{fixture.name}: 关闭重开 profile 登录保留")
            finally:
                restored.close()
    report = {"mode": "simulated-human" if args.automated else "real-human", "profile": str(profile), "checks": checks,
              "limits": ["没有真实模型/research_agent 接入", "没有真实站点/账户", "没有生产接管 fencing", "没有持久业务 checkpoint"]}
    (output / f"headed-session-{'auto' if args.automated else 'manual'}.json").write_text(json.dumps(report, ensure_ascii=False, indent=2))
    print(json.dumps(report, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
