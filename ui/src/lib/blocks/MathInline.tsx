import "katex/dist/katex.min.css";
import { createReactInlineContentSpec } from "@blocknote/react";
import katex from "katex";
import { useCallback, useEffect, useRef, useState, type MouseEvent } from "react";

function renderKatexInline(formula: string): string {
  return katex.renderToString(formula, {
    displayMode: false,
    throwOnError: false,
    errorColor: "var(--color-error, #c62828)",
    output: "html",
  });
}

export const MathInline = createReactInlineContentSpec(
  {
    type: "mathInline" as const,
    propSchema: {
      formula: { default: "" },
    },
    content: "none",
  },
  {
    render: ({ inlineContent, updateInlineContent, editor }) => {
      const formula = inlineContent.props.formula;
      // eslint-disable-next-line @typescript-eslint/no-explicit-any
      const editable = (editor as any).isEditable !== false;
      const isEmpty = !formula.trim();
      const [editing, setEditing] = useState(isEmpty && editable);
      const [draft, setDraft] = useState(formula);
      const inputRef = useRef<HTMLInputElement>(null);
      const skipBlurCommitRef = useRef(false);

      useEffect(() => {
        if (!editing) setDraft(formula);
      }, [formula, editing]);

      useEffect(() => {
        if (!editing) return;
        inputRef.current?.focus();
        inputRef.current?.select();
      }, [editing]);

      const exitEditing = useCallback(() => {
        setEditing(false);
      }, []);

      const cancel = useCallback(() => {
        setDraft(formula);
        exitEditing();
      }, [exitEditing, formula]);

      const commit = useCallback((value = draft) => {
        const trimmed = value.trim();
        if (!trimmed) {
          cancel();
          return;
        }
        skipBlurCommitRef.current = true;
        updateInlineContent({ type: "mathInline", props: { formula: trimmed } });
        exitEditing();
      }, [cancel, draft, exitEditing, updateInlineContent]);

      useEffect(() => {
        if (!editing) return;
        const input = inputRef.current;
        if (!input) return;

        const onKeyDown = (event: KeyboardEvent) => {
          if (event.key === "Enter") {
            event.preventDefault();
            event.stopPropagation();
            event.stopImmediatePropagation();
            commit(input.value);
          } else if (event.key === "Escape") {
            event.preventDefault();
            event.stopPropagation();
            event.stopImmediatePropagation();
            skipBlurCommitRef.current = true;
            cancel();
          }
        };

        input.addEventListener("keydown", onKeyDown, true);
        return () => input.removeEventListener("keydown", onKeyDown, true);
      }, [cancel, commit, editing]);

      const startEditing = useCallback((event: MouseEvent) => {
        if (!editable) return;
        event.preventDefault();
        event.stopPropagation();
        setDraft(formula);
        setEditing(true);
      }, [editable, formula]);

      if (editing && editable) {
        return (
          <span className="inline-flex items-baseline align-baseline">
            <input
              ref={inputRef}
              type="text"
              value={draft}
              onChange={(event) => setDraft(event.target.value)}
              onBlur={() => {
                if (skipBlurCommitRef.current) {
                  skipBlurCommitRef.current = false;
                  return;
                }
                commit();
              }}
              onMouseDown={(event) => event.stopPropagation()}
              onClick={(event) => event.stopPropagation()}
              className="font-mono text-[0.9em] leading-none px-1 py-0.5 rounded border border-outline-variant/40 bg-surface-container/60 min-w-[3ch] max-w-[40ch] align-baseline"
              placeholder="LaTeX"
              spellCheck={false}
              aria-label="行内 LaTeX 公式"
            />
          </span>
        );
      }

      if (isEmpty) {
        return (
          <span
            className="text-on-surface-variant/40 font-mono text-[0.9em] cursor-pointer"
            title={editable ? "点击编辑" : undefined}
            onMouseDown={startEditing}
          >
            $&thinsp;$
          </span>
        );
      }

      const html = renderKatexInline(formula);
      return (
        <span
          className={[
            "inline [&_.katex]:text-[1em] align-baseline",
            editable ? "cursor-pointer hover:bg-surface-container/50 rounded px-0.5 transition-colors" : "",
          ].join(" ")}
          title={editable ? `点击编辑 · $${formula}$` : `$${formula}$`}
          onMouseDown={startEditing}
          // KaTeX 生成的 HTML 不含用户可控脚本
          dangerouslySetInnerHTML={{ __html: html }}
        />
      );
    },
    toExternalHTML: ({ inlineContent }) => (
      <span>${inlineContent.props.formula}$</span>
    ),
  }
);
