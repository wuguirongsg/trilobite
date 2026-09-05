import { createReactBlockSpec } from "@blocknote/react";
import { useEffect, useRef, useState } from "react";
import { withBlockError } from "./BlockErrorBoundary";

function sanitizeHtml(html: string): string {
  const div = document.createElement("div");
  div.innerHTML = html;

  function clean(node: Node): void {
    if (node.nodeType === Node.TEXT_NODE) return;
    if (node.nodeType !== Node.ELEMENT_NODE) {
      node.parentNode?.removeChild(node);
      return;
    }
    const el = node as Element;
    const tag = el.tagName.toLowerCase();
    const allowed = new Set(["b", "strong", "i", "em", "u", "s", "del", "strike", "code", "a", "br", "span", "p", "ul", "ol", "li", "h1", "h2", "h3", "h4", "h5", "h6"]);
    if (!allowed.has(tag)) {
      const parent = el.parentNode;
      if (parent) {
        Array.from(el.childNodes).forEach((c) => parent.insertBefore(c.cloneNode(true), el));
        parent.removeChild(el);
        return;
      }
    }
    if (tag === "a") {
      const href = el.getAttribute("href") ?? "";
      Array.from(el.attributes).forEach((a) => el.removeAttribute(a.name));
      if (href) el.setAttribute("href", href);
      el.setAttribute("target", "_blank");
      el.setAttribute("rel", "noopener noreferrer");
    } else if (tag !== "br") {
      Array.from(el.attributes).forEach((a) => el.removeAttribute(a.name));
    }
    Array.from(el.childNodes).forEach(clean);
  }

  Array.from(div.childNodes).forEach(clean);
  return div.innerHTML;
}

export function colsToMarkdownTable(colData: string[]): string {
  const texts = colData.map((html) => {
    const div = document.createElement("div");
    div.innerHTML = html;
    return (div.textContent ?? "").replace(/\|/g, "\\|").replace(/\n/g, " ");
  });
  const header = `| ${texts.join(" | ")} |`;
  const sep = `| ${texts.map(() => "---").join(" | ")} |`;
  return `${header}\n${sep}`;
}

type ColCount = "2" | "3";

export const ColumnsBlock = createReactBlockSpec(
  {
    type: "columns" as const,
    propSchema: {
      cols: { default: "2" as ColCount },
      col1: { default: "" },
      col2: { default: "" },
      col3: { default: "" },
    },
    content: "none",
  },
  {
    render: withBlockError(({ block, editor }) => {
      const { cols, col1, col2, col3 } = block.props;
      const colCount = Number(cols) as 2 | 3;
      const allColData = [col1, col2, col3];
      const colData = allColData.slice(0, colCount);

      // eslint-disable-next-line @typescript-eslint/no-explicit-any
      const editable = (editor as any).isEditable !== false;

      const ref0 = useRef<HTMLDivElement>(null);
      const ref1 = useRef<HTMLDivElement>(null);
      const ref2 = useRef<HTMLDivElement>(null);
      const colRefs = [ref0, ref1, ref2];

      const [focusedCol, setFocusedCol] = useState<number | null>(null);

      // 初始化 & 外部更新同步（只对未聚焦列生效，避免干扰正在输入的列）
      useEffect(() => {
        colRefs.forEach((ref, i) => {
          if (!ref.current) return;
          if (document.activeElement === ref.current) return;
          if (ref.current.innerHTML !== (allColData[i] ?? "")) {
            ref.current.innerHTML = allColData[i] ?? "";
          }
        });
      // eslint-disable-next-line react-hooks/exhaustive-deps
      }, [col1, col2, col3]);

      const saveCol = (colIndex: number) => {
        const ref = colRefs[colIndex];
        if (!ref.current) return;
        const html = sanitizeHtml(ref.current.innerHTML);
        const key = `col${colIndex + 1}` as "col1" | "col2" | "col3";
        editor.updateBlock(block, { props: { [key]: html } });
      };

      const execCmd = (cmd: string, value?: string) => {
        document.execCommand(cmd, false, value);
      };

      const toolbarButtons = [
        { label: "B", title: "粗体 (⌘B)", cmd: "bold", cls: "font-bold" },
        { label: "I", title: "斜体 (⌘I)", cmd: "italic", cls: "italic" },
        { label: "U", title: "下划线 (⌘U)", cmd: "underline", cls: "underline" },
        { label: "S", title: "删除线", cmd: "strikeThrough", cls: "line-through" },
      ];

      const handleLink = (e: React.MouseEvent) => {
        e.preventDefault();
        const sel = window.getSelection();
        const selectedText = sel?.toString();
        const url = prompt(selectedText ? `为"${selectedText}"插入链接：` : "输入链接地址：");
        if (url) execCmd("createLink", url);
      };

      const placeholders = ["第一列…", "第二列…", "第三列…"];

      return (
        <div className="columns-block my-2 rounded-lg border border-outline-variant/30 overflow-hidden">
          {/* 顶部工具栏 */}
          <div className="flex items-center gap-1.5 px-3 py-1.5 bg-surface-container/60 border-b border-outline-variant/20 min-h-[32px]">
            <span className="text-[11px] text-on-surface-variant/50 select-none mr-1">
              {colCount === 2 ? "两列布局" : "三列布局"}
            </span>
            {focusedCol !== null && editable && (
              <>
                <div className="w-px h-3.5 bg-outline-variant/40" />
                {toolbarButtons.map(({ label, title, cmd, cls }) => (
                  <button
                    key={cmd}
                    title={title}
                    onMouseDown={(e) => { e.preventDefault(); execCmd(cmd); }}
                    className={`w-6 h-6 rounded text-[11px] text-on-surface-variant hover:bg-surface-container flex items-center justify-center transition-colors ${cls}`}
                  >
                    {label}
                  </button>
                ))}
                <div className="w-px h-3.5 bg-outline-variant/40 mx-0.5" />
                <button
                  title="插入链接"
                  onMouseDown={handleLink}
                  className="w-6 h-6 rounded text-[11px] text-on-surface-variant hover:bg-surface-container flex items-center justify-center transition-colors"
                >
                  <svg width="12" height="12" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
                    <path d="M6.5 9.5a3.5 3.5 0 005 0l2-2a3.5 3.5 0 00-5-5L7 4"/>
                    <path d="M9.5 6.5a3.5 3.5 0 00-5 0l-2 2a3.5 3.5 0 005 5L9 12"/>
                  </svg>
                </button>
                <button
                  title="清除格式"
                  onMouseDown={(e) => { e.preventDefault(); execCmd("removeFormat"); execCmd("unlink"); }}
                  className="w-6 h-6 rounded text-[11px] text-on-surface-variant/60 hover:bg-surface-container flex items-center justify-center transition-colors"
                >
                  <svg width="11" height="11" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round">
                    <line x1="2" y1="2" x2="14" y2="14"/>
                    <line x1="14" y1="2" x2="2" y2="14"/>
                  </svg>
                </button>
              </>
            )}
          </div>

          {/* 列区域 */}
          <div className={`grid divide-x divide-outline-variant/20 ${colCount === 2 ? "grid-cols-2" : "grid-cols-3"}`}>
            {colData.map((_, i) => (
              <div
                key={i}
                ref={colRefs[i]}
                contentEditable={editable}
                suppressContentEditableWarning
                data-placeholder={placeholders[i]}
                className="columns-block-col px-4 py-3 min-h-[80px] text-sm text-on-surface outline-none leading-relaxed [&_ul]:list-disc [&_ul]:pl-4 [&_ol]:list-decimal [&_ol]:pl-4 [&_li]:mb-0.5 [&_p]:mb-1 [&_p:last-child]:mb-0 [&_h1]:font-bold [&_h2]:font-bold [&_h3]:font-semibold"
                onFocus={() => setFocusedCol(i)}
                onBlur={() => {
                  saveCol(i);
                  setFocusedCol(null);
                }}
                onKeyDown={(e) => {
                  if ((e.metaKey || e.ctrlKey) && e.key === "b") { e.preventDefault(); execCmd("bold"); }
                  if ((e.metaKey || e.ctrlKey) && e.key === "i") { e.preventDefault(); execCmd("italic"); }
                  if ((e.metaKey || e.ctrlKey) && e.key === "u") { e.preventDefault(); execCmd("underline"); }
                }}
              />
            ))}
          </div>
        </div>
      );
    }, "columns"),
  },
)();
