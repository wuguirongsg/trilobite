import { describe, expect, it } from "vitest";
import { matchInlineMath, renderChatMath } from "./chatMath";
import { parseChatMarkdown } from "./highlightChatCode";

describe("matchInlineMath", () => {
  it("解析行内公式并保留后续文字", () => {
    expect(matchInlineMath("$a^2+b^2$ 与后续文字")).toEqual({
      raw: "$a^2+b^2$",
      text: "a^2+b^2",
      displayMode: false,
    });
  });

  it("$$...$$ 按 display 处理", () => {
    expect(matchInlineMath("$$x^2$$")).toEqual({
      raw: "$$x^2$$",
      text: "x^2",
      displayMode: true,
    });
  });

  it("不匹配未闭合、空公式与空白定界", () => {
    expect(matchInlineMath("$100 元")).toBeNull();
    expect(matchInlineMath("$$")).toBeNull();
    expect(matchInlineMath("$ a $")).toBeNull();
  });

  it("行内公式不跨行", () => {
    expect(matchInlineMath("$a\nb$")).toBeNull();
  });

  it("反斜杠转义的 $ 不作为闭合", () => {
    expect(matchInlineMath("$a\\$")).toBeNull();
  });
});

describe("renderChatMath", () => {
  it("合法公式输出 KaTeX 节点", () => {
    const html = renderChatMath("\\sin^2\\theta+\\cos^2\\theta=1", false);
    expect(html).toContain('class="katex"');
    expect(html).not.toContain("chat-math-error");
  });

  it("display 模式输出 katex-display", () => {
    expect(renderChatMath("e^{i\\theta}", true)).toContain("katex-display");
  });

  it("非法 LaTeX 回退为原始文本而不是抛错", () => {
    const html = renderChatMath("\\notarealcommand{x}", false);
    expect(html).toContain("chat-math-error");
    expect(html).toContain("notarealcommand");
  });
});

describe("parseChatMarkdown 数学渲染", () => {
  it("行内公式渲染为公式且不残留源码", () => {
    const html = parseChatMarkdown("勾股定理 $a^2+b^2=c^2$ 成立。");
    expect(html).toContain("katex");
    expect(html).not.toContain("$a^2");
  });

  it("独立成块的 $$ 渲染为 display 公式", () => {
    const html = parseChatMarkdown("$$\n\\sin^2\\theta+\\cos^2\\theta=1\n$$");
    expect(html).toContain("katex-display");
  });

  it("紧跟在文字后的 $$ 块同样渲染", () => {
    const html = parseChatMarkdown("推导如下\n$$\ne^{i\\theta}=\\cos\\theta+i\\sin\\theta\n$$");
    expect(html).toContain("katex-display");
    expect(html).toContain("推导如下");
  });

  it("代码围栏与行内代码不渲染", () => {
    const fenced = parseChatMarkdown("```text\n$E=mc^2$\n```");
    expect(fenced).not.toContain("katex");
    expect(fenced).toContain("$E=mc^2$");

    const inlineCode = parseChatMarkdown("代码 `$x$` 与公式 $y$");
    expect(inlineCode).toContain("$x$");
    expect(inlineCode).toContain("katex");
  });

  it("转义美元符号与货币文本不误渲染", () => {
    expect(parseChatMarkdown("价格 \\$100")).not.toContain("katex");
    expect(parseChatMarkdown("区间 $100 到 200 元")).not.toContain("katex");
  });

  it("未闭合的 $$ 不中断解析", () => {
    const html = parseChatMarkdown("$$\nx^2");
    expect(html).toContain("x^2");
  });

  it("公式与既有 Markdown 结构共存", () => {
    const html = parseChatMarkdown("- 平方恒等式 $\\sin^2\\theta+\\cos^2\\theta=1$\n- **重点**");
    expect(html).toContain("katex");
    expect(html).toContain("<strong>重点</strong>");
    expect(html).toContain("<li>");
  });
});
