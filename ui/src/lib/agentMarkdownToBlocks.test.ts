// @vitest-environment jsdom

import { describe, expect, it, vi } from "vitest";
import { agentMarkdownToBlocks, splitPlainMarkdownForParsing } from "./agentMarkdownToBlocks";

vi.mock("./plugin", () => ({
  createPluginBlockFromAgentFence: async () => null,
}));

describe("splitPlainMarkdownForParsing", () => {
  it("does not split inside fenced code blocks", () => {
    const markdown = [
      "# Title",
      "",
      "```kotlin",
      "package demo",
      "",
      "import android.content.Context",
      "import androidx.room.Database",
      "",
      "@Database(",
      "    version = 1",
      ")",
      "abstract class AppDatabase",
      "```",
      "",
      "after",
    ].join("\n");

    const chunks = splitPlainMarkdownForParsing(markdown, 5);

    expect(chunks).toHaveLength(2);
    expect(chunks[0]).toContain("```kotlin");
    expect(chunks[0]).toContain("abstract class AppDatabase");
    expect(chunks[0]).toContain("```");
    expect(chunks[1].trim()).toBe("after");
  });

  it("converts wiki links before handing prose to BlockNote", async () => {
    const received: string[] = [];
    const editor = {
      tryParseMarkdownToBlocks: async (markdown: string) => {
        received.push(markdown);
        return [];
      },
    };

    await agentMarkdownToBlocks(editor, "参见 [[项目计划|计划]]");
    expect(received.join("\n")).toContain(
      "[计划](https://inknote.local/%E9%A1%B9%E7%9B%AE%E8%AE%A1%E5%88%92)",
    );
  });
});
