import { beforeAll, describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { ToolCallBlock } from "./ToolCallBlock";
import { useI18n } from "../../i18n";

// 测试环境无浏览器语言，默认落到 en-US；固定 zh-CN 让动作文案断言稳定。
beforeAll(() => {
  useI18n.setState({ locale: "zh-CN" });
});

describe("ToolCallBlock 的 MCP 标签", () => {
  it("标题显示「服务 · 动作」，原始工具名只作技术标识", () => {
    const html = renderToStaticMarkup(
      <ToolCallBlock
        tc={{
          name: "mcp_blender_66104d__look",
          input: {},
          status: "done",
          mcpLabel: { server: "Blender", title: "查看场景内容" },
        }}
      />,
    );
    expect(html).toContain("Blender · 查看场景内容");
  });

  it("没有 MCP 标签的内置工具保持原动作文案", () => {
    const html = renderToStaticMarkup(
      <ToolCallBlock tc={{ name: "read_file", input: { path: "a.md" }, status: "done" }} />,
    );
    expect(html).toContain("读取");
    expect(html).not.toContain("mcp_");
  });
});
