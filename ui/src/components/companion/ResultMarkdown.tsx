import { open } from "@tauri-apps/plugin-shell";
import { Children, type ComponentPropsWithoutRef, isValidElement, type ReactNode, useMemo } from "react";
import ReactMarkdown, { type Components } from "react-markdown";
import rehypeRaw from "rehype-raw";
import rehypeSanitize from "rehype-sanitize";
import remarkGfm from "remark-gfm";
import { useT } from "../../i18n";
import { markdownSanitizeSchema } from "../../lib/markdownSanitize";
import { ChatD2 } from "../agent/ChatD2";
import { ChatMermaid } from "../agent/ChatMermaid";
import { MarkdownMathCode } from "../agent/MarkdownMath";
import { remarkChatMath } from "../agent/remarkChatMath";

/** 与工作区预览同一套做法：只替换 ```mermaid / ```d2 围栏，普通代码块原样输出。 */
function ResultPre({ children }: ComponentPropsWithoutRef<"pre">) {
  const [block] = Children.toArray(children);
  if (isValidElement<{ className?: string; children?: ReactNode }>(block)) {
    const classes = (block.props.className ?? "").split(" ");
    if (classes.includes("language-mermaid") || classes.includes("language-d2")) {
      const code = typeof block.props.children === "string" ? block.props.children : "";
      return classes.includes("language-d2") ? (
        <ChatD2 code={code.trim()} />
      ) : (
        <ChatMermaid code={code.trim()} />
      );
    }
  }
  return <pre>{children}</pre>;
}

/**
 * 结果文档的 Markdown 渲染器：GFM + 数学公式 + mermaid/d2。
 * 与工作区预览的差别只在链接/图片策略——结果文档是快照，
 * 不允许重新加载外部资源，外链一律交给系统浏览器。
 */
export function ResultMarkdown({ content }: { content: string }) {
  const t = useT();
  const components = useMemo<Components>(
    () => ({
      a: ({ href, children }) => {
        if (href?.startsWith("#")) return <a href={href}>{children}</a>;
        if (!href || !/^https?:\/\//i.test(href)) return <span>{children}</span>;
        return (
          <a
            href={href}
            onClick={(event) => {
              event.preventDefault();
              void open(href).catch(console.error);
            }}
          >
            {children}
          </a>
        );
      },
      // External images remain explicit links. They are not a snapshot and must
      // not silently contact a server when a user reopens a historical document.
      img: ({ src, alt }) =>
        /^https?:\/\//i.test(src ?? "") ? (
          <a
            href={src}
            onClick={(event) => {
              event.preventDefault();
              void open(src!).catch(console.error);
            }}
          >
            {t("companion.result_window.image_link", {
              alt: alt || t("companion.result_window.image"),
            })}
          </a>
        ) : (
          <span className="voice-result-image-missing">
            {t("companion.result_window.image_missing", {
              alt: alt || t("companion.result_window.image"),
            })}
          </span>
        ),
      code: MarkdownMathCode,
      pre: ResultPre,
    }),
    [t],
  );

  return (
    <ReactMarkdown
      remarkPlugins={[remarkGfm, remarkChatMath]}
      rehypePlugins={[rehypeRaw, [rehypeSanitize, markdownSanitizeSchema]]}
      components={components}
    >
      {content}
    </ReactMarkdown>
  );
}
