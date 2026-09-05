// @vitest-environment jsdom

import { describe, it, expect, vi } from "vitest";
import type { Block } from "@blocknote/core";
import { blocksToMarkdownWithCustom } from "./editorMarkdown";
import { WRITING_COMMENT_BLOCK_TYPE } from "./blocks/WritingCommentBlock";

vi.mock("./plugin", () => ({
  serializePluginBlock: () => null,
}));

function mockEditor() {
  return {
    blocksToMarkdownLossy: vi.fn(async (blocks: Block[]) => {
      return blocks
        .map((b) => {
          const block = b as { type: string; content?: unknown };
          if (block.type === "paragraph" && Array.isArray(block.content)) {
            return block.content
              .map((c) => (typeof c === "object" && c && "text" in c ? (c as { text: string }).text : ""))
              .join("");
          }
          return "";
        })
        .filter(Boolean)
        .join("\n\n");
    }),
  };
}

describe("blocksToMarkdownWithCustom writingComment", () => {
  it("skips writing comment blocks on export", async () => {
    const ed = mockEditor();
    const blocks = [
      {
        id: "c1",
        type: WRITING_COMMENT_BLOCK_TYPE,
        props: { text: "这一节想写冲突升级" },
        children: [],
      },
      {
        id: "p1",
        type: "paragraph",
        props: {},
        content: [{ type: "text", text: "正式正文", styles: {} }],
        children: [],
      },
    ] as unknown as Block[];

    const md = await blocksToMarkdownWithCustom(ed, blocks);
    expect(md).toBe("正式正文");
    expect(md).not.toContain("冲突升级");
  });

  it("serializes internal links back to Obsidian wiki-link syntax", async () => {
    const ed = {
      blocksToMarkdownLossy: vi.fn(async () =>
        "[项目别名](https://inknote.local/%E9%A1%B9%E7%9B%AE%E8%AE%A1%E5%88%92)"),
    };
    const blocks = [{
      id: "p1",
      type: "paragraph",
      props: {},
      content: [],
      children: [],
    }] as unknown as Block[];

    await expect(blocksToMarkdownWithCustom(ed, blocks)).resolves.toBe(
      "[[项目计划|项目别名]]",
    );
  });
});
