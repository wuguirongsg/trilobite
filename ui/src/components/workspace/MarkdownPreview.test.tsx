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
});
