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

describe("A 执行台浮层缩略态布局契约（REQ-143）", () => {
  it("浮层是列向 flex 容器，标题栏固定高、正文区吃剩余高度", () => {
    // 不是 flex 容器时 head 的 flex:0 0 auto 与 body 的 flex:1 都失效，
    // 正文高度会被内容撑到远超面板高度，缩略态的等比缩放也会算错。
    const float = blockContaining(".companion-workspace__a-float {");
    expect(float).toContain("display: flex");
    expect(float).toContain("flex-direction: column");
    expect(float).toContain("overflow: hidden");
  });

  it("缩略画布不参与 flex 收缩，否则缩放后只剩半个面板宽", () => {
    // 缩略态的内联宽高是 1/scale 的逻辑尺寸，比正文区更宽；
    // 被 shrink 压回容器宽度再乘 scale，就会出现「右边一半空着」。
    const canvas = css.match(/^\.companion-workspace__a-float-canvas \{[^}]*\}/m)?.[0] ?? "";
    expect(canvas, "样式里找不到 A 执行台画布规则").toBeTruthy();
    expect(canvas).toContain("flex: none");
    expect(canvas).not.toContain("flex-shrink: 1");
  });
});
