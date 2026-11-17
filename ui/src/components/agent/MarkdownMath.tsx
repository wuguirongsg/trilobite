// KaTeX 样式（含字体资源）：凡是用到公式的渲染器都经由这里引入，
// 避免某条渲染路径（结果窗口这类独立入口）只拿到 MathML 却没有排版。
import "katex/dist/katex.min.css";
import { type ComponentPropsWithoutRef, useMemo } from "react";
import { renderChatMath } from "./chatMath";
import { MATH_CLASS, MATH_DISPLAY_CLASS } from "./remarkChatMath";

/** 一条 KaTeX 公式：与聊天侧同一套渲染（非法 LaTeX 回退源码，不白屏、不抛错）。 */
export function MarkdownMath({ source, display }: { source: string; display: boolean }) {
  const html = useMemo(() => renderChatMath(source, display), [source, display]);
  // 外层只作容器：display:contents 让出盒子，块级公式才不会嵌在行内 span 里把段落拆断。
  return <span className="tlb-math-host" dangerouslySetInnerHTML={{ __html: html }} />;
}

/**
 * react-markdown 的 code 渲染：remarkChatMath 把 $…$ / $$…$$ 换成带 tlb-math 标记的
 * code 节点，这里交给 KaTeX；普通 code（含未处理的围栏）原样输出，
 * 围栏图表由各渲染器自己的 pre 组件接管。
 */
export function MarkdownMathCode({
  className,
  children,
  ...props
}: ComponentPropsWithoutRef<"code">) {
  const classes = (className ?? "").split(" ");
  if (classes.includes(MATH_CLASS)) {
    return (
      <MarkdownMath
        source={typeof children === "string" ? children : String(children ?? "")}
        display={classes.includes(MATH_DISPLAY_CLASS)}
      />
    );
  }
  return (
    <code className={className} {...props}>
      {children}
    </code>
  );
}
