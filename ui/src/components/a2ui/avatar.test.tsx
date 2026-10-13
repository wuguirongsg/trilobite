/** 头像（Avatar）渲染测试（REQ-74 / feat-a2ui-expressive-tokens）。
 *
 * 重点同样是"它不做什么"：非法图片来源不渲染 img（与 Image 共用同一条闸门）、
 * 没有图不留空框、缺 name 不造空格子。
 */

import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { A2uiRenderContext } from "./catalog";
import { A2uiAvatar, avatarInitial } from "./components/expressive";

const ctx: A2uiRenderContext = { dataModel: {} };

function render(props: Record<string, unknown>): string {
  const node = A2uiAvatar({ id: "a1", component: "Avatar", props, childNodes: [], ctx });
  return renderToStaticMarkup(<>{node}</>);
}

describe("头像（Avatar）", () => {
  it("有可核实图片时渲染 img，并给出无障碍标签", () => {
    const html = render({ name: "张三", src: "https://example.com/a.png", alt: "张三的头像" });
    expect(html).toContain("<img");
    expect(html).toContain('src="https://example.com/a.png"');
    expect(html).toContain('role="img"');
    expect(html).toContain('aria-label="张三的头像"');
  });

  it("没有图片时退回姓名首字，不留空框", () => {
    const html = render({ name: "张三" });
    expect(html).not.toContain("<img");
    expect(html).toContain("张");
    expect(html).toContain('data-a2ui-avatar-fallback="initial"');
    expect(html).toContain('aria-label="张三"');
  });

  it("非法图片来源不渲染 img，退回首字（与 Image 共用同一条闸门）", () => {
    const html = render({ name: "Li", src: "javascript:alert(1)" });
    expect(html).not.toContain("<img");
    expect(html).toContain("L");
  });

  it("缺 name 时不渲染——契约里 name 必填，渲染器不造空格子", () => {
    expect(render({ src: "https://example.com/a.png" })).toBe("");
  });

  it("尺寸档位落到属性上，未知档位回落到 m", () => {
    expect(render({ name: "A", size: "l" })).toContain('data-a2ui-avatar-size="l"');
    expect(render({ name: "A", size: "xl" })).toContain('data-a2ui-avatar-size="m"');
  });

  it("首字兜底取第一个字符，中英文都可读", () => {
    expect(avatarInitial("张三")).toBe("张");
    expect(avatarInitial(" Alice ")).toBe("A");
    expect(avatarInitial("")).toBe("?");
  });
});
