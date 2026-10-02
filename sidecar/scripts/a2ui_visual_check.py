#!/usr/bin/env python3
"""A2UI 固定样本的布局核对（开发期工具，不参与运行时）。

为什么用 Python：核对需要**真实浏览器布局**（jsdom 量不出宽高与对齐），而 playwright
已经在 sidecar 的 venv 里；UI 侧没有 playwright 的 npm 依赖。所以它放在 sidecar/scripts/
而不是 ui/ 下——但它不是运行时组件，只在开发与验收时手动跑：

    sidecar/.venv/bin/python sidecar/scripts/a2ui_visual_check.py --scenario entity --shot /tmp/a2ui.png

它核对的是「机器能判定的设计底线」：条目等宽、同行等高、字段成列、页脚对齐、窄容器降级。
判不了的（图片是否切题、层级是否够、观感好不好）仍然要看截图与真人判断——**本脚本通过
不等于设计通过**。固定样本见 ui/dev/a2ui-theme-preview.tsx。
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
UI = REPO / "ui"

# 在浏览器里分组：按 top 归行、按卡片归字段列，避免在 Python 侧重算几何
PROBE = """() => {
  const entities = Array.from(document.querySelectorAll(".a2ui-entity"));
  const rect = (el) => el.getBoundingClientRect();
  const rows = new Map();
  for (const el of entities) {
    const top = Math.round(rect(el).top);
    const key = [...rows.keys()].find((known) => Math.abs(known - top) <= 2) ?? top;
    if (!rows.has(key)) rows.set(key, { heights: [], footers: [] });
    const row = rows.get(key);
    row.heights.push(Math.round(rect(el).height));
    const footer = el.querySelector(".a2ui-entity-footer");
    if (footer) row.footers.push(Math.round(rect(footer).bottom));
  }
  const unique = (nodes) => [...new Set(nodes.map((node) => Math.round(rect(node).left)))];
  return {
    widths: entities.map((el) => Math.round(rect(el).width)),
    rows: [...rows.values()],
    cards: entities.map((el) => ({
      labelLefts: unique(Array.from(el.querySelectorAll(".a2ui-entity-attr-label"))),
      valueLefts: unique(Array.from(el.querySelectorAll(".a2ui-entity-attr-value"))),
    })),
  };
}"""

NARROW_PROBE = """() => Array.from(document.querySelectorAll(".a2ui-row"))
  .map((el) => getComputedStyle(el).gridTemplateColumns)"""


def wait_for(url: str, seconds: int = 40) -> bool:
    for _ in range(seconds):
        try:
            with urllib.request.urlopen(url, timeout=2) as response:
                if response.status == 200:
                    return True
        except Exception:
            time.sleep(1)
    return False


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenario", default="entity", help="预览页场景：news / compare / form / entity")
    parser.add_argument("--theme", default="neutral")
    parser.add_argument("--port", type=int, default=31499)
    parser.add_argument("--shot", default="", help="可选：把整页截图存到这个路径，供人眼判断")
    args = parser.parse_args()

    from playwright.sync_api import sync_playwright

    server = subprocess.Popen(
        [str(UI / "node_modules/.bin/vite"), "--port", str(args.port), "--strictPort"],
        cwd=str(UI),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    failures: list[str] = []
    try:
        base = f"http://localhost:{args.port}/a2ui-theme-preview.html"
        if not wait_for(base):
            print("无法启动临时 dev server（端口被占用？）", file=sys.stderr)
            return 2
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page(viewport={"width": 1280, "height": 1100}, device_scale_factor=2)
            page.goto(f"{base}?scenario={args.scenario}&theme={args.theme}", wait_until="networkidle")
            page.wait_for_timeout(2000)
            if args.shot:
                page.screenshot(path=args.shot, full_page=True)
            facts = page.evaluate(PROBE)
            print(f"[样本] scenario={args.scenario} theme={args.theme}")
            print(f"[条目] 宽度 {facts['widths']}")
            for index, row in enumerate(facts["rows"]):
                print(f"[第 {index + 1} 行] 高度 {row['heights']} 页脚底边 {row['footers']}")
            for index, card in enumerate(facts["cards"]):
                print(f"[卡片 {index + 1}] 标签左缘 {card['labelLefts']} 数值左缘 {card['valueLefts']}")

            if len(set(facts["widths"])) > 1:
                failures.append(f"同一网格内条目宽度不一致：{facts['widths']}")
            for index, row in enumerate(facts["rows"]):
                if len(set(row["heights"])) > 1:
                    failures.append(f"第 {index + 1} 行条目高度不一致：{row['heights']}")
                if len(set(row["footers"])) > 1:
                    failures.append(f"第 {index + 1} 行页脚未对齐：{row['footers']}")
            for index, card in enumerate(facts["cards"]):
                if len(card["labelLefts"]) > 1:
                    failures.append(f"卡片 {index + 1} 字段标签未成列：{card['labelLefts']}")
                if len(card["valueLefts"]) > 1:
                    failures.append(f"卡片 {index + 1} 字段数值未成列：{card['valueLefts']}")

            # 窄容器（手机宽度）应降为单列，不能横向挤压
            page.set_viewport_size({"width": 420, "height": 900})
            page.wait_for_timeout(600)
            narrow = page.evaluate(NARROW_PROBE)
            print(f"[窄视口 420px] 各行列宽 {narrow}")
            for tracks in narrow:
                if len(tracks.split()) > 1:
                    failures.append(f"窄视口未降为单列：{tracks}")
            browser.close()
    finally:
        server.terminate()
        try:
            server.wait(timeout=10)
        except Exception:
            pass

    if failures:
        print("\n布局核对未通过：")
        for failure in failures:
            print("  ✗ " + failure)
        return 1
    print("\n✓ 布局核对通过（等宽、等高、字段成列、页脚对齐、窄容器单列）")
    print("  注意：通过不等于设计通过——观感、图片是否切题、层级是否够，仍要看截图。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
