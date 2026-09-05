import TurndownService from "turndown";

// 配置好自定义规则（删除线 / 表格 / figure / 噪声标签移除）的 Turndown 单例，
// 供粘贴 HTML → Markdown 使用。模块级单例，不依赖 React 状态。从 Editor.tsx 抽离。
export const turndownService = (() => {
  const svc = new TurndownService({
    headingStyle: "atx",
    bulletListMarker: "-",
    codeBlockStyle: "fenced",
    strongDelimiter: "**",
    emDelimiter: "*",
  });
  svc.addRule("strikethrough", {
    filter: ["del", "s", "strike"] as (keyof HTMLElementTagNameMap)[],
    replacement: (content) => `~~${content}~~`,
  });
  svc.addRule("figure", {
    filter: "figure" as keyof HTMLElementTagNameMap,
    replacement: (content) => content,
  });
  svc.addRule("tableCell", {
    filter: ["th", "td"] as (keyof HTMLElementTagNameMap)[],
    replacement: (content, node) => {
      const el = node as HTMLElement;
      const clean = content.replace(/\r?\n/g, " ").replace(/\|/g, "\\|").trim();
      return (!el.previousElementSibling ? "| " : "") + clean + " |";
    },
  });
  svc.addRule("tableRow", {
    filter: "tr" as keyof HTMLElementTagNameMap,
    replacement: (content, node) => {
      const row = node as HTMLElement;
      const parent = row.parentElement;
      const isHeader =
        parent?.tagName === "THEAD" ||
        (parent?.tagName === "TABLE" && !row.previousElementSibling) ||
        (parent?.tagName === "TBODY" &&
          !row.previousElementSibling &&
          !parent.previousElementSibling);
      const rowMd = "\n" + content;
      if (isHeader) {
        const sep = Array.from(row.children).map(() => "| --- ").join("") + "|";
        return rowMd + "\n" + sep;
      }
      return rowMd;
    },
  });
  svc.addRule("tableSection", {
    filter: ["thead", "tbody", "tfoot"] as (keyof HTMLElementTagNameMap)[],
    replacement: (content) => content,
  });
  svc.addRule("table", {
    filter: (node) => {
      if (node.nodeName !== "TABLE") return false;
      return (node as HTMLTableElement).rows.length > 0;
    },
    replacement: (content) => "\n\n" + content.trim() + "\n\n",
  });
  svc.remove(["nav", "header", "footer", "aside", "script", "style"]);
  return svc;
})();
