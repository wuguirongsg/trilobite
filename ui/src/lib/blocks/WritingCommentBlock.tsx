import { createReactBlockSpec } from "@blocknote/react";
import { useEffect, useRef } from "react";
import { withBlockError } from "./BlockErrorBoundary";

export const WRITING_COMMENT_BLOCK_TYPE = "writingComment" as const;

export const WritingCommentBlock = createReactBlockSpec(
  {
    type: "writingComment" as const,
    propSchema: {
      text: { default: "" },
    },
    content: "none",
  },
  {
    render: withBlockError(({ block, editor }) => {
      const text = block.props.text ?? "";
      const textareaRef = useRef<HTMLTextAreaElement>(null);

      // eslint-disable-next-line @typescript-eslint/no-explicit-any
      const editable = (editor as any).isEditable !== false;

      useEffect(() => {
        const el = textareaRef.current;
        if (!el || document.activeElement === el) return;
        if (el.value !== text) el.value = text;
      }, [text]);

      const save = () => {
        const el = textareaRef.current;
        if (!el) return;
        const next = el.value;
        if (next !== block.props.text) {
          editor.updateBlock(block, { props: { text: next } });
        }
      };

      const autoResize = () => {
        const el = textareaRef.current;
        if (!el) return;
        el.style.height = "auto";
        el.style.height = `${el.scrollHeight}px`;
      };

      useEffect(() => {
        autoResize();
      }, [text]);

      return (
        <div className="writing-comment-block w-full">
          <div className="mb-1.5 flex items-center gap-1.5 select-none">
            <span className="text-[10px] font-medium tracking-wide text-primary/80">
              写作注释
            </span>
            <span className="text-[10px] text-primary/45">· 不出现在导出正文中</span>
          </div>
          <textarea
            ref={textareaRef}
            readOnly={!editable}
            defaultValue={text}
            rows={2}
            placeholder="写这一段想表达什么、还缺什么材料…"
            className="writing-comment-input w-full resize-none bg-transparent text-sm italic leading-relaxed text-primary outline-none placeholder:text-primary/40"
            onInput={autoResize}
            onBlur={save}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey) {
                e.stopPropagation();
              }
            }}
          />
        </div>
      );
    }, WRITING_COMMENT_BLOCK_TYPE, (p) => p.block.props.text),
  },
)();
