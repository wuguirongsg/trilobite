// @vitest-environment node

import { describe, expect, it } from "vitest";
// @ts-expect-error 应用 tsconfig 不含 node 类型；本用例只在 vitest(node) 下运行
import { readFileSync } from "node:fs";

// 直接读样式源码：这里校验的是布局契约，不需要浏览器布局引擎，也不该被 CSS 转换清空。
const css = readFileSync(new URL("./companionWorkspace.css", import.meta.url), "utf8");

/** 取包含某段声明的规则块（从最近的 `{` 到其后的 `}`）。 */
function blockContaining(needle: string): string {
  const at = css.indexOf(needle);
  expect(at, `样式里找不到：${needle}`).toBeGreaterThan(-1);
  const open = css.lastIndexOf("{", at);
  const close = css.indexOf("}", at);
  return css.slice(open, close + 1);
}

describe("伙伴工作台两栏动画契约（REQ-141）", () => {
  it("两栏宽度带过渡，折叠用 visibility 而不是 display:none", () => {
    const panes = blockContaining("flex: 0 0 auto");
    expect(panes).toContain("transition:");
    expect(panes).toContain("width .22s");
    // display:none 会让该栏退出布局轨道，后面的列整体左移。
    expect(panes).not.toContain("display: none");
    expect(panes).toContain("overflow: hidden");

    // 折叠要等宽度收完再隐藏内容，否则动画期间内容先消失、只剩空白列。
    const collapsed = blockContaining("visibility 0s linear .22s");
    expect(collapsed).not.toContain("display: none");
  });

  it("拖拽期间与 reduced-motion 下关闭过渡", () => {
    // 拖拽时每帧都在改宽度，过渡会让跟手感滞后。
    expect(css).toMatch(/\.companion-workspace\.is-resizing [^{]*\{[^}]*transition: none/);
    expect(css).toMatch(/prefers-reduced-motion[\s\S]*?transition: none/);
  });
});
