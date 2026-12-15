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
        kind: "diagram",
        lang: "mermaid",
        text: "graph TD\n  A[基础模型] --> B[垂直 Agent]",
        pending: false,
      },
      { kind: "md", text: "价值在工作流所有权。" },
    ]);
  });

  it("extracts a d2 fence and carries its language tag", () => {
    const segments = splitChatMarkdown(
      [
        "部署拓扑",
        "```d2",
        "direction: right",
        "browser -> api: HTTPS",
        "api -> db",
        "```",
      ].join("\n"),
    );

    expect(segments).toEqual([
      { kind: "md", text: "部署拓扑" },
      {
        kind: "diagram",
        lang: "d2",
        text: "direction: right\nbrowser -> api: HTTPS\napi -> db",
        pending: false,
      },
    ]);
  });

  it("marks an unclosed fence as pending for streaming", () => {
    const segments = splitChatMarkdown("```mermaid\ngraph TD\n  A --> B");
    expect(segments).toEqual([
      { kind: "diagram", lang: "mermaid", text: "graph TD\n  A --> B", pending: true },
    ]);
  });

  it("extracts a :::video fence with its JSON payload", () => {
    const segments = splitChatMarkdown(
      [
        "## 📹 演示",
        ":::video",
        '{"src":"video/demo/video.mp4","width":1024,"height":768,"caption":"程序化视频"}',
        ":::",
        "渲染完成后即可播放。",
      ].join("\n"),
    );

    expect(segments).toEqual([
      { kind: "md", text: "## 📹 演示" },
      {
        kind: "video",
        src: "video/demo/video.mp4",
        width: 1024,
        height: 768,
        caption: "程序化视频",
        pending: false,
      },
      { kind: "md", text: "渲染完成后即可播放。" },
    ]);
  });

  it("turns a standalone markdown link to a video file into a video segment", () => {
    const segments = splitChatMarkdown("看这个\n![演示](video/demo.mp4)\n结束");
    expect(segments).toEqual([
      { kind: "md", text: "看这个" },
      { kind: "video", src: "video/demo.mp4", caption: "演示", pending: false },
      { kind: "md", text: "结束" },
    ]);
  });

  it("keeps an unclosed :::video fence as markdown while streaming", () => {
    const segments = splitChatMarkdown(':::video\n{"src":"video/demo/video.mp4"}');
    expect(segments.every((segment) => segment.kind === "md")).toBe(true);
  });

  it("leaves ordinary code fences as markdown", () => {
    expect(splitChatMarkdown("```ts\nconst a = 1;\n```")).toEqual([
      { kind: "md", text: "```ts\nconst a = 1;\n```" },
    ]);
  });
});
