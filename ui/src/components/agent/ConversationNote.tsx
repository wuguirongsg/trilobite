import { Send, StickyNote, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { useT } from "../../i18n";
import { getConvNoteSync, updateConvNote } from "./convStorage";

/**
 * 会话备注（便利贴）。
 *
 * 定位：用户手写的会话级便签——对话进行到一半时记下「后续要做什么」以防遗忘。
 * - 仅用户可写；Agent 无写备注工具，也不默认进入模型上下文。
 * - 按 conversation_id 绑定，随会话生命周期增删。
 * - 默认收起为一个 chip（📌 备注 (n)），点击展开可编辑卡片；失焦/ESC 自动保存。
 */
export function ConversationNote({
  conversationId,
  onContinueWithNote,
  flush = false,
  popover = false,
  className = "",
}: {
  conversationId: string;
  onContinueWithNote?: (note: string) => void;
  flush?: boolean;
  /** 工具栏内使用：展开卡片以弹层形式向上浮出，不占用输入区高度。 */
  popover?: boolean;
  className?: string;
}) {
  const t = useT();
  const [expanded, setExpanded] = useState(false);
  const [text, setText] = useState(() => getConvNoteSync(conversationId));
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  // 避免切换会话时把上一会话的草稿写进新会话。
  const savedRef = useRef(text);

  // 切换会话时同步为该会话的备注。
  useEffect(() => {
    const next = getConvNoteSync(conversationId);
    setText(next);
    savedRef.current = next;
    setExpanded(false);
  }, [conversationId]);

  useEffect(() => {
    if (expanded) {
      setTimeout(() => textareaRef.current?.focus(), 0);
    }
  }, [expanded]);

  const hasNote = text.trim().length > 0;
  const charCount = text.trim().length;

  async function persist(next: string) {
    if (next === savedRef.current) return;
    savedRef.current = next;
    await updateConvNote(conversationId, next);
  }

  function handleBlur() {
    void persist(text);
  }

  function handleKeyDown(e: React.KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key === "Escape") {
      e.preventDefault();
      void persist(text);
      setExpanded(false);
    }
  }

  async function handleClear(e: React.MouseEvent) {
    e.stopPropagation();
    setText("");
    await persist("");
  }

  return (
    <div className={["flex flex-col items-end", flush ? "" : "mb-2", popover ? "relative" : "", className].filter(Boolean).join(" ")}>
      <div className="flex flex-wrap gap-1.5 items-center">
        <button
          type="button"
          onClick={() => setExpanded((v) => !v)}
          className={`flex items-center gap-1 px-1.5 py-0.5 rounded-full text-2xs font-mono font-medium transition-colors ${
            hasNote
              ? "bg-amber-500/15 text-amber-600 hover:bg-amber-500/25"
              : "bg-surface-container text-on-surface-variant/50 hover:bg-surface-container-high"
          }`}
          title={t("agent.note.toggle")}
        >
          <StickyNote size={11} />
          <span>{t("agent.note.chip")}</span>
          {hasNote && <span className="font-bold">({charCount})</span>}
        </button>
      </div>

      {expanded && (
        <div
          className={
            popover
              ? "absolute bottom-full right-0 z-50 mb-1.5 w-72 rounded-lg border border-amber-500/30 bg-surface-container-lowest p-2 shadow-lg"
              : "mt-1.5 w-full rounded-lg border border-amber-500/30 bg-amber-500/5 p-2"
          }
        >
          <div className="flex items-center justify-between mb-1">
            <span className="text-2xs font-mono text-amber-600/70">{t("agent.note.label")}</span>
            {hasNote && (
              <button
                type="button"
                onClick={handleClear}
                className="flex items-center gap-0.5 text-2xs text-on-surface-variant/50 hover:text-error transition-colors"
                title={t("agent.note.clear")}
              >
                <X size={10} />
                {t("agent.note.clear")}
              </button>
            )}
          </div>
          <textarea
            ref={textareaRef}
            value={text}
            onChange={(e) => setText(e.target.value)}
            onBlur={handleBlur}
            onKeyDown={handleKeyDown}
            rows={3}
            placeholder={t("agent.note.placeholder")}
            className="w-full resize-none bg-transparent text-xs text-on-surface outline-none placeholder:text-on-surface-variant/40 leading-relaxed"
          />
          <div className="flex items-center justify-between mt-1.5">
            <span className="text-2xs text-on-surface-variant/40 font-mono">
              {t("agent.note.hint")}
            </span>
            {hasNote && onContinueWithNote && (
              <button
                type="button"
                onClick={() => {
                  void persist(text);
                  onContinueWithNote(text.trim());
                  setExpanded(false);
                }}
                className="flex items-center gap-1 px-2 py-0.5 rounded bg-amber-500/20 text-amber-700 text-2xs font-mono font-medium hover:bg-amber-500/30 transition-colors"
                title={t("agent.note.continue_hint")}
              >
                <Send size={10} />
                {t("agent.note.continue")}
              </button>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
