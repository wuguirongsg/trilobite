import { describe, expect, it } from "vitest";
import { splitChatMarkdown } from "./chatMarkdown";

describe("splitChatMarkdown", () => {
  it("keeps ordinary markdown as a single segment", () => {
    expect(splitChatMarkdown("你好\n\n第二段")).toEqual([
      { kind: "md", text: "你好\n\n第二段" },
    ]);
  });

  it("extracts a closed mermaid fence between prose", () => {
    const segments = splitChatMarkdown(
      [
        "市场格局",
        "```mermaid",
        "graph TD",
        "  A[基础模型] --> B[垂直 Agent]",
        "```",
        "价值在工作流所有权。",
      ].join("\n"),
    );

    expect(segments).toEqual([
      { kind: "md", text: "市场格局" },
      {
        kind: "mermaid",
        text: "graph TD\n  A[基础模型] --> B[垂直 Agent]",
        pending: false,
      },
      { kind: "md", text: "价值在工作流所有权。" },
    ]);
  });

  it("marks an unclosed fence as pending for streaming", () => {
    const segments = splitChatMarkdown("```mermaid\ngraph TD\n  A --> B");
    expect(segments).toEqual([
      { kind: "mermaid", text: "graph TD\n  A --> B", pending: true },
    ]);
  });
});
