import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { MarkdownPreview } from "./MarkdownPreview";

describe("MarkdownPreview", () => {
  it("renders GFM while dropping raw HTML", () => {
    const html = renderToStaticMarkup(
      <MarkdownPreview
        relativePath="docs/readme.md"
        content={"| Key | Value |\n| --- | --- |\n| A | B |\n\n<script>alert(1)</script>"}
      />,
    );

    expect(html).toContain("<table>");
    expect(html).not.toContain("<script");
    expect(html).not.toContain("alert(1)");
  });

  it("renders a Mermaid fence through the shared diagram component", () => {
    const html = renderToStaticMarkup(
      <MarkdownPreview
        relativePath="docs/readme.md"
        content={"```mermaid\ngraph LR\n  A --> B\n```"}
      />,
    );

    expect(html).toContain("mermaid");
    expect(html).not.toContain('class="language-mermaid"');
  });

  it("renders inline and display math through KaTeX", () => {
    const inline = renderToStaticMarkup(
      <MarkdownPreview
        relativePath="docs/readme.md"
        content={"设 $AN\\perp BM$ 于 $O$。"}
      />,
    );
    expect(inline).toContain('class="katex"');
    expect(inline).not.toContain("$AN");

    const display = renderToStaticMarkup(
      <MarkdownPreview
        relativePath="docs/readme.md"
        content={"$$\na^2+b^2=c^2\n$$"}
      />,
    );
    expect(display).toContain("katex-display");
  });

  it("leaves dollar amounts and fenced code untouched", () => {
    const html = renderToStaticMarkup(
      <MarkdownPreview
        relativePath="docs/readme.md"
        content={"价格 \\$100 到 200 元。\n\n```sh\necho $HOME\n```"}
      />,
    );

    expect(html).not.toContain('class="katex"');
    expect(html).toContain("$HOME");
  });
});
