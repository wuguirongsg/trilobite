#!/usr/bin/env python3
"""R0 基线截图：四类固定样本 × 宽窄 × 浅暗（现状）+ 隔离 Themes 候选。

用法（在仓库任意目录）：
    python3 ui/scripts/capture-a2ui-baseline.py                  # R0 基线：四类样本 × 宽窄 × 浅暗
    python3 ui/scripts/capture-a2ui-baseline.py --samples overview --out docs/testing/assets/<目录>

可选参数：`--out <目录>`、`--samples a,b,c`、`--no-candidate`。

行为：
- 若 http://127.0.0.1:31420 已在服务，直接复用；否则用 `npm run dev:no-watch` 起一个
  临时 Vite（结束时会终止该进程组）。
- 用本机 Playwright(Chromium) 无头截图，默认产出到
  docs/testing/assets/2026-10-05-a2ui-radix-baseline/。
- 只读：样本来自 ui/dev/a2ui-baseline-fixtures.ts，不读取真实会话，不提交动作。
"""
from __future__ import annotations

import gzip
import json
import os
import shutil
import signal
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
UI = REPO / "ui"
DEFAULT_OUT = REPO / "docs" / "testing" / "assets" / "2026-10-05-a2ui-radix-baseline"
DEFAULT_SAMPLES = ["news", "task", "entity", "comparison"]
DEV_PORT = 31420
BASE = f"http://localhost:{DEV_PORT}"  # localhost 同时覆盖 IPv4/IPv6 绑定
WIDTHS = {"wide": 920, "narrow": 420}
APPEARANCES = ["light", "dark"]
VIEWPORT_HEIGHT = 1400

OUT = DEFAULT_OUT
SAMPLES = list(DEFAULT_SAMPLES)
WITH_CANDIDATE = True


def parse_args(argv: list[str]) -> None:
    """--out <目录> 换输出目录；--samples a,b,c 换样本；--port N 换端口（避开被占用的旧 server）；
    --no-candidate 跳过隔离 Themes 候选。"""
    global OUT, SAMPLES, WITH_CANDIDATE, BASE, DEV_PORT
    rest = list(argv)
    while rest:
        arg = rest.pop(0)
        if arg == "--out":
            OUT = Path(rest.pop(0)).resolve()
        elif arg == "--samples":
            SAMPLES = [name.strip() for name in rest.pop(0).split(",") if name.strip()]
        elif arg == "--port":
            DEV_PORT = int(rest.pop(0))
            BASE = f"http://localhost:{DEV_PORT}"
        elif arg == "--no-candidate":
            WITH_CANDIDATE = False
        else:
            raise SystemExit(f"未知参数：{arg}（可用：--out / --samples / --port / --no-candidate）")


def settle_lazy(page) -> None:
    """把懒加载配图改为 eager 并等待全部 load/error，保证截图里图片已就位。"""
    page.evaluate(
        """async () => {
            const imgs = [...document.querySelectorAll('img')];
            imgs.forEach((i) => { i.loading = 'eager'; });
            window.scrollTo(0, 0);
            await Promise.all(imgs.map((i) => (i.complete
                ? Promise.resolve()
                : new Promise((r) => { i.addEventListener('load', r, { once: true });
                                       i.addEventListener('error', r, { once: true }); }))));
        }"""
    )
    page.wait_for_timeout(500)


def port_ready(timeout: float = 60.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(BASE + "/", timeout=2) as resp:
                if resp.status < 500:
                    return True
        except Exception:
            time.sleep(0.5)
    return False


def start_dev() -> subprocess.Popen | None:
    if port_ready(timeout=3):
        print("复用已在运行的 Vite（31420）")
        return None
    print(f"启动临时 Vite（dev:no-watch，端口 {DEV_PORT}）…")
    cmd = ["npm", "run", "dev:no-watch"]
    if DEV_PORT != 31420:
        cmd += ["--", "--port", str(DEV_PORT)]
    proc = subprocess.Popen(
        cmd,
        cwd=str(UI),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    if not port_ready(timeout=60):
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
        except Exception:
            pass
        raise SystemExit("Vite 未在 60s 内就绪")
    return proc


def stop_dev(proc: subprocess.Popen | None) -> None:
    if proc is None:
        return
    try:
        os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
        proc.wait(timeout=10)
    except Exception:
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        except Exception:
            pass


def main() -> int:
    parse_args(sys.argv[1:])
    OUT.mkdir(parents=True, exist_ok=True)
    proc = start_dev()
    manifest: list[dict] = []
    try:
        from playwright.sync_api import sync_playwright
    except Exception as exc:  # pragma: no cover
        stop_dev(proc)
        raise SystemExit(f"缺少 playwright: {exc}")

    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch()

            # 预热：首访会触发 Vite 依赖预构建并整页重载，必须先跑一遍再截图。
            warm = browser.new_page(viewport={"width": 1200, "height": 1200})
            warm.goto(f"{BASE}/a2ui-baseline.html?sample=news&appearance=light", wait_until="domcontentloaded")
            warm.wait_for_selector("main.a2ui-baseline-frame", timeout=60000)
            warm.wait_for_timeout(1500)
            warm.close()

            for sample in SAMPLES:
                for appearance in APPEARANCES:
                    for size_name, width in WIDTHS.items():
                        page = browser.new_page(viewport={"width": width, "height": VIEWPORT_HEIGHT})
                        url = f"{BASE}/a2ui-baseline.html?sample={sample}&appearance={appearance}"
                        page.goto(url, wait_until="domcontentloaded")
                        page.wait_for_selector("main.a2ui-baseline-frame", timeout=30000)
                        settle_lazy(page)
                        name = f"current-{sample}-{size_name}-{appearance}.png"
                        page.screenshot(path=str(OUT / name), full_page=True)
                        manifest.append({"view": "current", "sample": sample, "size": size_name,
                                         "appearance": appearance, "width": width, "file": name})
                        page.close()
            # 隔离 Themes 候选：试验页目前只有任务样本，宽窄 × 浅暗。
            for appearance in (APPEARANCES if WITH_CANDIDATE else []):
                for size_name, width in WIDTHS.items():
                    page = browser.new_page(viewport={"width": width, "height": VIEWPORT_HEIGHT})
                    url = (f"{BASE}/a2ui-radix-themes-trial.html?view=themes"
                           f"&appearance={appearance}&scaling=95%25")
                    page.goto(url, wait_until="domcontentloaded")
                    page.wait_for_selector(".themes-trial-theme", timeout=30000)
                    settle_lazy(page)
                    name = f"candidate-task-{size_name}-{appearance}.png"
                    page.screenshot(path=str(OUT / name), full_page=True)
                    manifest.append({"view": "candidate", "sample": "task", "size": size_name,
                                     "appearance": appearance, "width": width, "file": name})
                    page.close()
            browser.close()
    finally:
        stop_dev(proc)

    # 记录每张截图字节数，便于后续切片对比。
    for item in manifest:
        p = OUT / item["file"]
        item["bytes"] = p.stat().st_size if p.exists() else 0
    (OUT / "manifest.json").write_text(
        json.dumps({"base": BASE, "count": len(manifest), "shots": manifest},
                   ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"产出 {len(manifest)} 张截图 -> {OUT}")
    for item in manifest:
        print(f"  {item['file']}  {item['bytes']}B")
    return 0


if __name__ == "__main__":
    sys.exit(main())
