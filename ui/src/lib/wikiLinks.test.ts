// @vitest-environment jsdom

import { BlockNoteEditor } from "@blocknote/core";
import { describe, expect, it } from "vitest";
import {
  createWikiLink,
  hydrateWikiLinksInBlocks,
  markdownLinksToWikiLinks,
  parseWikiLinks,
  parseCompletedWikiLinkInput,
  wikiLinkHref,
  wikiLinksToMarkdownLinks,
} from "./wikiLinks";

describe("wiki links", () => {
  it("parses Obsidian targets, aliases, paths and headings", () => {
    expect(parseWikiLinks("见 [[研究/气候]]、[[模型|这篇模型笔记]] 与 [[笔记#小节]]")).toEqual([
      { raw: "[[研究/气候]]", target: "研究/气候", displayText: "研究/气候" },
      { raw: "[[模型|这篇模型笔记]]", target: "模型", displayText: "这篇模型笔记" },
      { raw: "[[笔记#小节]]", target: "笔记", displayText: "笔记" },
    ]);
  });

  it("keeps canonical syntax when creating links", () => {
    expect(createWikiLink("  笔记  ")).toBe("[[笔记]]");
    expect(createWikiLink("笔记", "别名")).toBe("[[笔记|别名]]");
  });

  it("recognizes direct editor input before the final closing bracket", () => {
    expect(parseCompletedWikiLinkInput("前文 [[项目计划]")).toEqual({
      index: 3,
      target: "项目计划",
      displayText: "项目计划",
    });
    expect(parseCompletedWikiLinkInput("[[项目计划#结论|最终结论]")).toMatchObject({
      target: "项目计划#结论",
      displayText: "最终结论",
    });
  });

  it("round-trips wiki links through BlockNote-compatible Markdown links", () => {
    const source = "参见 [[项目计划]] 和 [[研究/样本#结论|最终结论]]。";
    const rendered = wikiLinksToMarkdownLinks(source);
    expect(rendered).toContain("[项目计划](https://inknote.local/");
    expect(markdownLinksToWikiLinks(rendered)).toBe(source);
  });

  it("does not render wiki syntax inside inline or fenced code", () => {
    const source = "`[[Inline]]`\n\n```\n[[Fenced]]\n```\n\n[[Real]]";
    const rendered = wikiLinksToMarkdownLinks(source);
    expect(rendered).toContain("`[[Inline]]`");
    expect(rendered).toContain("[[Fenced]]");
    expect(rendered).toContain("[Real](https://inknote.local/Real)");
  });

  it("upgrades plain wiki syntax in legacy BlockNote caches without touching code", () => {
    const blocks = hydrateWikiLinksInBlocks([
      {
        type: "paragraph",
        content: [{ type: "text", text: "看 [[项目|这个项目]]。", styles: { bold: true } }],
        children: [],
      },
      {
        type: "codeBlock",
        content: [{ type: "text", text: "[[NotALink]]", styles: {} }],
        children: [],
      },
    ]);
    expect(blocks[0].content[1]).toMatchObject({
      type: "link",
      content: [{ text: "这个项目", styles: { bold: true } }],
    });
    expect(blocks[1].content[0].text).toBe("[[NotALink]]");
  });

  it("migrates legacy custom-protocol links to a serializer-safe href", () => {
    const blocks = hydrateWikiLinksInBlocks([{
      type: "paragraph",
      content: [{
        type: "link",
        href: "inknote://note/%E9%A1%B9%E7%9B%AE%E8%AE%A1%E5%88%92",
        content: [{ type: "text", text: "项目计划", styles: {} }],
      }],
      children: [],
    }]);
    expect(blocks[0].content[0].href).toBe(
      "https://inknote.local/%E9%A1%B9%E7%9B%AE%E8%AE%A1%E5%88%92",
    );
  });

  it("survives BlockNote's real Markdown export and restores wiki syntax", () => {
    const editor = BlockNoteEditor.create({
      initialContent: [{
        type: "paragraph",
        content: [{
          type: "link",
          href: wikiLinkHref("项目计划"),
          content: "显示文字",
        }],
      }],
    });
    const exported = editor.blocksToMarkdownLossy();
    expect(exported).toContain("https://inknote.local/");
    expect(markdownLinksToWikiLinks(exported).trim()).toBe("[[项目计划|显示文字]]");
  });
});
