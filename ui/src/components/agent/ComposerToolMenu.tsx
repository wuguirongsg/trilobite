import { AtSign, Globe, Paperclip, Plus } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { useT } from "../../i18n";

export interface ComposerBrowserTool {
  /** 当前对话的可见浏览器是否已打开。 */
  open: boolean;
  busy: boolean;
  onStart: () => void;
}

/**
 * 输入区「+」菜单（REQ-99）：只负责「添加」与「启动」。
 *
 * 已运行的会话级应用不在菜单里操作，统一在输入框上方的会话应用条（SessionAppsBar）里操作。
 * 后续新增会话级工具：启动类入口加在这里，运行中的控制放到会话应用条。
 */
export function ComposerToolMenu({
  disabled,
  onMention,
  onAttach,
  browser,
}: {
  disabled?: boolean;
  onMention: () => void;
  onAttach: () => void;
  browser: ComposerBrowserTool;
}) {
  const t = useT();
  const [open, setOpen] = useState(false);
  const rootRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!open) return;
    const onPointerDown = (event: PointerEvent) => {
      if (!rootRef.current?.contains(event.target as Node)) setOpen(false);
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") setOpen(false);
    };
    window.addEventListener("pointerdown", onPointerDown);
    window.addEventListener("keydown", onKeyDown);
    return () => {
      window.removeEventListener("pointerdown", onPointerDown);
      window.removeEventListener("keydown", onKeyDown);
    };
  }, [open]);

  const itemClass =
    "flex w-full items-center gap-2 rounded-md px-2.5 py-1.5 text-left text-xs text-on-surface hover:bg-surface-container disabled:opacity-40";

  return (
    <div ref={rootRef} className="relative">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        disabled={disabled}
        aria-haspopup="menu"
        aria-expanded={open}
        title={t("agent.composer.add_tool")}
        aria-label={t("agent.composer.add_tool")}
        className="p-1.5 rounded-md text-on-surface-variant/50 hover:bg-surface-container hover:text-primary disabled:opacity-30 transition-colors"
      >
        <Plus size={14} />
      </button>

      {open && (
        <div
          role="menu"
          className="absolute bottom-full left-0 z-50 mb-1.5 w-56 rounded-lg border border-outline-variant/30 bg-surface-container-lowest p-1.5 shadow-lg"
        >
          <button
            type="button"
            role="menuitem"
            className={itemClass}
            disabled={disabled}
            onClick={() => {
              setOpen(false);
              onMention();
            }}
          >
            <AtSign size={13} className="text-on-surface-variant" />
            <span>{t("agent.composer.mention_file")}</span>
          </button>
          <button
            type="button"
            role="menuitem"
            className={itemClass}
            disabled={disabled}
            onClick={() => {
              setOpen(false);
              onAttach();
            }}
          >
            <Paperclip size={13} className="text-on-surface-variant" />
            <span>{t("agent.composer.add_attachment")}</span>
          </button>

          {!browser.open && (
            <>
              <div className="my-1.5 border-t border-outline-variant/20" />
              <button
                type="button"
                role="menuitem"
                className={itemClass}
                disabled={browser.busy || disabled}
                onClick={() => {
                  setOpen(false);
                  browser.onStart();
                }}
              >
                <Globe size={13} className="text-on-surface-variant" />
                <span>{t("agent.composer.open_browser")}</span>
              </button>
            </>
          )}
        </div>
      )}
    </div>
  );
}

export default ComposerToolMenu;
