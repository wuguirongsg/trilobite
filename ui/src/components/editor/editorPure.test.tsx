// @vitest-environment jsdom
import { describe, it, expect } from "vitest";
import type { Block } from "@blocknote/core";
import { looksLikeMarkdown, hasSemanticHtml, hasHtmlTable } from "../../lib/markdownDetect";
import {
  countChars,
  getInlineBlockText,
  isShortLatinImeArtifact,
  hasCjkText,
  isInlineTextBlock,
} from "../../lib/blockText";
import { getTypographyVariables } from "../../lib/typographyVars";
import { defaultTypographyConfig } from "../../stores/typographyStore";
import { NOTE_COLORS, getPaperBg } from "./paperStyles";

describe("looksLikeMarkdown", () => {
  it.each([
    ["# 标题", true],
    ["- item", true],
    ["1. item", true],
    ["> quote", true],
    ["```\ncode\n```", true],
    ["**bold**", true],
    ["`code`", true],
    ["[link](http://x)", true],
    ["| a | b |", true],
    ["普通一句话没有标记", false],
    ["", false],
    ["   ", false],
  ])("%s -> %s", (text, expected) => {
    expect(looksLikeMarkdown(text)).toBe(expected);
  });
});

describe("hasSemanticHtml (jsdom DOMParser)", () => {
  it("含语义标签返回 true", () => {
    expect(hasSemanticHtml("<p>hi <strong>x</strong></p>")).toBe(true);
    expect(hasSemanticHtml("<ul><li>a</li></ul>")).toBe(true);
    expect(hasSemanticHtml("<table><tr><td>1</td></tr></table>")).toBe(true);
  });
  it("纯 div/纯文本返回 false", () => {
    expect(hasSemanticHtml("<div>plain</div>")).toBe(false);
    expect(hasSemanticHtml("plain text")).toBe(false);
    expect(hasSemanticHtml("")).toBe(false);
  });
});

describe("hasHtmlTable (jsdom DOMParser)", () => {
  it("含 table 返回 true，否则 false", () => {
    expect(hasHtmlTable("<table><tr><td>1</td></tr></table>")).toBe(true);
    expect(hasHtmlTable("<p>no table</p>")).toBe(false);
    expect(hasHtmlTable("")).toBe(false);
  });
});

describe("countChars", () => {
  it("剥离围栏/内联代码/图片，保留链接文字，去除标记与空白", () => {
    expect(countChars("# 标题\n\n正文 `code`")).toBe(4);
    expect(countChars("[abc](http://x)")).toBe(3);
    expect(countChars("```\nfoo\n```bar")).toBe(3);
    expect(countChars("![img](x)")).toBe(0);
    expect(countChars("**粗体**")).toBe(2);
  });
});

describe("getInlineBlockText", () => {
  it("拼接 text 与 link 内的文字", () => {
    const block = {
      content: [
        { type: "text", text: "Hello" },
        { type: "link", content: [{ type: "text", text: "X" }] },
      ],
    } as unknown as Block;
    expect(getInlineBlockText(block)).toBe("HelloX");
  });
  it("content 非数组返回空串", () => {
    expect(getInlineBlockText({} as unknown as Block)).toBe("");
  });
});

describe("isShortLatinImeArtifact", () => {
  it.each([
    ["hello", true],
    ["a b c", true],
    ["你好", false],
    ["abc123", false],
    ["", false],
  ])("%s -> %s", (text, expected) => {
    expect(isShortLatinImeArtifact(text)).toBe(expected);
  });
});

describe("hasCjkText", () => {
  it("中文返回 true，纯拉丁返回 false", () => {
    expect(hasCjkText("你好")).toBe(true);
    expect(hasCjkText("hello")).toBe(false);
  });
});

describe("isInlineTextBlock", () => {
  it("段落/标题/列表是内联文本块，图片不是", () => {
    expect(isInlineTextBlock({ type: "paragraph" } as unknown as Block)).toBe(true);
    expect(isInlineTextBlock({ type: "heading" } as unknown as Block)).toBe(true);
    expect(isInlineTextBlock({ type: "image" } as unknown as Block)).toBe(false);
  });
});

describe("getTypographyVariables", () => {
  it("默认配置生成预期 CSS 变量", () => {
    const v = getTypographyVariables(defaultTypographyConfig);
    expect(v["--custom-body-size"]).toBe("16px");
    expect(v["--custom-line-height"]).toBe("1.55");
    expect(v["--custom-paragraph-spacing"]).toBe("9.6px");
    expect(v["--custom-h1-size"]).toBe("36px");
    expect(v["--custom-h1-weight"]).toBe("700");
    expect(v["--custom-h6-after"]).toBe("4px");
  });
});

describe("paperStyles", () => {
  it("NOTE_COLORS 含 8 项且 red=#C4614A", () => {
    expect(NOTE_COLORS).toHaveLength(8);
    expect(NOTE_COLORS.find((c) => c.value === "red")?.hex).toBe("#C4614A");
  });
  it("getPaperBg 各纸张样式", () => {
    expect(getPaperBg(undefined, false)).toEqual({});
    expect(getPaperBg("lined", false).backgroundImage).toContain("repeating-linear-gradient");
    expect(getPaperBg("dot", true).backgroundSize).toBe("24px 24px");
    expect(getPaperBg("grid", false).backgroundImage).toContain("90deg");
    expect(getPaperBg("cornell", false).backgroundImage).toContain("29.5%");
  });
});
