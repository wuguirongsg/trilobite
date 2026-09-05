import { describe, expect, it, beforeEach, vi } from "vitest";
import { HTML_COPY_THEMES, saveHtmlCopyTheme } from "./htmlCopyTheme";
import { renderMarkdownForHtmlCopy } from "./clipboard";

describe("HTML clipboard themes", () => {
  beforeEach(() => {
    const values = new Map<string, string>();
    vi.stubGlobal("localStorage", {
      getItem: (key: string) => values.get(key) ?? null,
      setItem: (key: string, value: string) => values.set(key, value),
      clear: () => values.clear(),
    });
  });

  it.each(HTML_COPY_THEMES)("renders $name with inline theme styles", (theme) => {
    saveHtmlCopyTheme(theme.id);
    const html = renderMarkdownForHtmlCopy("# 标题\n\n## 小节\n\n正文含有 **重点** 与 `code`。\n\n> 引用");

    expect(html).toContain(`color:${theme.primary}`);
    expect(html).toMatch(/<span leaf=""[^>]*>01<\/span>/);
    expect(html).toContain(`border-left:4px solid ${theme.primary}`);
    expect(html).not.toContain("border-bottom:2px solid");
    expect(html).not.toContain("<style");
  });
});
