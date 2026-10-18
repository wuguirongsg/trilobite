import { beforeEach, describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { useI18n } from "../../i18n";
import { ToolCallBlock, ToolCallGroup } from "./ToolCallBlock";
import type { ToolCall } from "./types";

beforeEach(() => useI18n.setState({ locale: "zh-CN" }));

const tool = (extra: Partial<ToolCall> = {}): ToolCall => ({
  name: "read_file", input: { path: "README.md" }, output: "project description", status: "done", ...extra,
});

describe("SNN tool origin", () => {
  it.each(["running", "done", "error"] as const)("shows provenance independently of %s execution status", (status) => {
    const html = renderToStaticMarkup(<ToolCallBlock tc={tool({ status, source: "snn" })} />);
    expect(html).toContain("SNN 自主发起");
    expect(html).toContain("执行结果以工具状态为准");
  });

  it("does not infer provenance from tool names or user/model supplied arguments", () => {
    const html = renderToStaticMarkup(<ToolCallBlock tc={tool({ input: { source: "snn", purpose: "查看项目" } })} />);
    expect(html).not.toContain("SNN 自主发起");
  });

  it("keeps the SNN count visible before the collapsed group's hidden details", () => {
    const html = renderToStaticMarkup(<ToolCallGroup tools={[tool({ source: "snn" }), tool()]} />);
    const visibleHeader = html.slice(0, html.indexOf(" hidden"));
    expect(visibleHeader).toContain("SNN 自主发起 1 次");
    expect(html).not.toContain("SNN 自主发起 2 次");
  });

  it("supports English labels", () => {
    useI18n.setState({ locale: "en-US" });
    expect(renderToStaticMarkup(<ToolCallBlock tc={tool({ source: "snn" })} />)).toContain("SNN initiated");
  });
});
