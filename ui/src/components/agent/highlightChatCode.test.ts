import { describe, expect, it } from "vitest";
import {
  chatCodeClassName,
  highlightChatCode,
  normalizeHighlightLang,
  parseChatMarkdown,
} from "./highlightChatCode";

describe("highlightChatCode", () => {
  it("colors javascript keywords", () => {
    const html = highlightChatCode("const x = 1;", "js");
    expect(html).toContain("hljs-keyword");
    expect(html).toContain("const");
  });

  it("auto-detects unlabeled javascript", () => {
    const html = highlightChatCode("import fs from 'fs'\nconst x = 1;");
    expect(html).toContain("hljs-keyword");
  });

  it("escapes html in plaintext", () => {
    const html = highlightChatCode("<script>alert(1)</script>", "plaintext");
    expect(html).not.toContain("<script>");
    expect(html).toContain("&lt;script&gt;");
  });

  it("maps tsx to typescript", () => {
    expect(normalizeHighlightLang("tsx")).toBe("typescript");
    expect(chatCodeClassName("tsx")).toBe("hljs language-typescript");
  });

  it("highlights fenced javascript in chat html", () => {
    const html = parseChatMarkdown("```js\nconst x = 1;\n```");
    expect(html).toContain('class="hljs language-js"');
    expect(html).toContain("hljs-keyword");
  });
});
