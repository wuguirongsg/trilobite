import "katex/dist/katex.min.css";
import { createReactBlockSpec } from "@blocknote/react";
import { withBlockError } from "./BlockErrorBoundary";
import { useEffect, useRef, useState } from "react";
import katex from "katex";
import { CodeEditor } from "./CodeEditor";
import { useThemeStore } from "../../stores/themeStore";

function renderKatex(formula: string): string {
  return katex.renderToString(formula, {
    displayMode: true,
    throwOnError: false,
    errorColor: "var(--color-error, #c62828)",
  });
}

export const MathBlock = createReactBlockSpec(
  {
    type: "mathBlock",
    propSchema: {
      formula: { default: "" },
    },
    content: "none",
  },
  {
    render: withBlockError(({ block, editor }) => {
      const { resolved: resolvedTheme } = useThemeStore();
      const isEmpty = !block.props.formula.trim();
      const [mode, setMode] = useState<"edit" | "preview">(isEmpty ? "edit" : "preview");
      const [html, setHtml] = useState(() =>
        block.props.formula ? renderKatex(block.props.formula) : ""
      );
      const [draft, setDraft] = useState(block.props.formula);
      // eslint-disable-next-line @typescript-eslint/no-explicit-any
      const editable = (editor as any).isEditable !== false;
      const autoTimer = useRef<ReturnType<typeof setTimeout>>();

      useEffect(() => () => clearTimeout(autoTimer.current), []);

      // 停止输入 1.5s 后自动提交并切到预览
      const scheduleAutoPreview = (value: string) => {
        clearTimeout(autoTimer.current);
        if (value.trim()) {
          autoTimer.current = setTimeout(() => commit(value), 1500);
        }
      };

      useEffect(() => {
        if (mode !== "preview" || !block.props.formula.trim()) return;
        setHtml(renderKatex(block.props.formula));
      }, [mode, block.props.formula]);

      const commit = (value = draft) => {
        clearTimeout(autoTimer.current);
        editor.updateBlock(block, { props: { formula: value } });
        if (value.trim()) setMode("preview");
      };

      if (mode === "edit" && editable) {
        return (
          <div className="my-1 rounded-lg border border-outline-variant/30 bg-surface-container/40 overflow-hidden">
            <div className="flex items-center gap-2 px-3 py-1.5 border-b border-outline-variant/20 bg-surface-container/60">
              <span className="text-[11px] font-mono text-on-surface-variant/50 select-none">LaTeX</span>
              <span className="ml-auto text-[10px] text-on-surface-variant/40 select-none">停止输入后自动预览 · Esc 立即预览</span>
            </div>
            <CodeEditor
              language="latex"
              value={draft}
              autoFocus
              onChange={(val) => { setDraft(val); scheduleAutoPreview(val); }}
              onBlur={() => commit()}
              onEscape={() => commit()}
              placeholder={String.raw`e^{i\pi}+1=0`}
              minHeight="100px"
              dark={resolvedTheme === "dark"}
            />
          </div>
        );
      }

      return (
        <div
          className={[
            "my-1 py-3 px-4 text-center rounded-lg border border-outline-variant/20",
            editable ? "cursor-pointer hover:border-outline-variant/40 transition-colors" : "",
          ].join(" ")}
          onClick={() => {
            if (editable) { setDraft(block.props.formula); setMode("edit"); }
          }}
          title={editable ? "点击编辑" : undefined}
          // KaTeX 生成的 HTML 不含用户可控脚本，安全
          dangerouslySetInnerHTML={{ __html: html }}
        />
      );
    }, "math", (p) => p.block.props.formula),
  }
)();
