import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { ResultMarkdown } from "./ResultMarkdown";

function render(content: string): string {
  return renderToStaticMarkup(<ResultMarkdown content={content} />);
}

describe("ResultMarkdown", () => {
  it("renders inline math through KaTeX", () => {
    const html = render("由作图，$AN\\perp BM$ 于 $O$。");

    expect(html).toContain('class="katex"');
    expect(html).not.toContain("$AN");
  });

  it("renders a $$ block as display math", () => {
    const html = render("$$\nAB + BC = AC\n$$");

    expect(html).toContain("katex-display");
  });

  it("keeps math inside a code fence verbatim", () => {
    const html = render("```\n$AN\\perp BM$\n```");

    expect(html).not.toContain("katex");
    expect(html).toContain("$AN\\perp BM$");
  });

  it("leaves prose dollars alone", () => {
    const html = render("预算区间 $100 到 200 元，转义金额 \\$300 也一样。");

    expect(html).not.toContain("katex");
    expect(html).toContain("$100 到 200 元");
  });

  it("renders a mermaid fence as a diagram instead of a code block", () => {
    const html = render("```mermaid\ngraph LR\n  A --> B\n```");

    expect(html).toContain("mermaid");
    expect(html).not.toContain("language-mermaid");
  });

  it("renders a d2 fence as a diagram", () => {
    const html = render("```d2\na -> b\n```");

    expect(html).toContain("d2");
    expect(html).not.toContain("language-d2");
  });

  it("still drops raw html", () => {
    const html = render("<script>alert(1)</script>");

    expect(html).not.toContain("alert(1)");
  });
});
