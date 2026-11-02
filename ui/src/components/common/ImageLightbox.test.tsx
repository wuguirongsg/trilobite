/** 图片全屏预览层测试。
 *
 * node 环境下 document 不存在，组件走内联渲染分支（不改用 portal），
 * 因此这里验证的是"预览层该给什么"：来源、可访问名称、关闭入口、双击切换的初始态。
 */

import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { ImageLightbox } from "./ImageLightbox";

function render(props: Partial<Parameters<typeof ImageLightbox>[0]>) {
  return renderToStaticMarkup(
    <ImageLightbox src="https://example.com/a.png" onClose={() => undefined} {...props} />,
  );
}

describe("ImageLightbox", () => {
  it("渲染全屏对话框与原始图片地址", () => {
    const html = render({ alt: "粘贴的截图", title: "screenshot.png" });
    expect(html).toContain('role="dialog"');
    expect(html).toContain('aria-modal="true"');
    expect(html).toContain('src="https://example.com/a.png"');
    expect(html).toContain("screenshot.png");
  });

  it("提供可访问的关闭入口", () => {
    const html = render({});
    expect(html).toContain('aria-label="关闭预览"');
  });

  it("没有标题与 alt 时退回通用名称，不留空标签", () => {
    const html = render({});
    expect(html).toContain('aria-label="图片 预览"');
  });

  it("默认按适应屏幕展示，图片可双指/双击放大", () => {
    const html = render({});
    expect(html).toContain("object-contain");
    expect(html).toContain("cursor-zoom-in");
    expect(html).toContain("双击切换 1:1");
  });
});
