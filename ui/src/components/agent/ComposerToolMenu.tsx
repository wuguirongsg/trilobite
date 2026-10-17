import { AtSign, Globe, Paperclip, Plus } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import type { VisibleBrowserStatus } from "../../lib/visibleBrowser";

export type VisibleBrowserAction = "start" | "takeover" | "return" | "close";

export interface ComposerBrowserTool {
  status: VisibleBrowserStatus | null;
  busy: boolean;
  error: string;
  onControl: (action: VisibleBrowserAction) => void;
}

/**
 * 输入区「+」会话工具菜单（REQ-99）。
 *
 * 统一承载会话级工具：@ 引用文件、添加附件、可见浏览器。
 * 工具动作由调用方注入，本组件不耦合 AgentPanel 内部状态。
 * 后续新增会话级工具只需在此菜单追加一项。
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
  const [open, setOpen] = useState(false);
  const rootRef = useRef<HTMLDivElement | null>(null);
  const browserOpen = Boolean(browser.status?.open);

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
        title="添加工具"
        aria-label="添加工具"
        className="relative p-1.5 rounded-md text-on-surface-variant/50 hover:bg-surface-container hover:text-primary disabled:opacity-30 transition-colors"
      >
        <Plus size={14} />
        {browserOpen && (
          <span
            aria-label="浏览器运行中"
            className="absolute right-0.5 top-0.5 h-1.5 w-1.5 rounded-full bg-primary"
          />
        )}
      </button>

      {open && (
        <div
          role="menu"
          className="absolute bottom-full left-0 z-50 mb-1.5 w-60 rounded-lg border border-outline-variant/30 bg-surface-container-lowest p-1.5 shadow-lg"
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
            <span>引用文件 (@)</span>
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
            <span>添加附件</span>
          </button>

          <div className="my-1.5 border-t border-outline-variant/20" />

          <div className="px-2.5 pb-1 pt-0.5">
            <div className="flex items-center gap-2 text-xs text-on-surface">
              <Globe size={13} className="text-on-surface-variant" />
              <span className="font-medium">可见浏览器</span>
              <span className="ml-auto text-2xs text-on-surface-variant">
                {!browserOpen
                  ? "未打开"
                  : browser.status?.owner === "human"
                    ? "你正在操作"
                    : "Agent 可操作"}
              </span>
            </div>
            <div className="mt-1.5 flex flex-wrap gap-1.5">
              {!browserOpen ? (
                <button
                  type="button"
                  disabled={browser.busy || disabled}
                  onClick={() => browser.onControl("start")}
                  className="rounded-md border border-primary/25 bg-surface px-2 py-1 text-2xs text-primary hover:bg-primary/10 disabled:opacity-50"
                >
                  打开浏览器
                </button>
              ) : (
                <>
                  <button
                    type="button"
                    disabled={browser.busy}
                    onClick={() =>
                      browser.onControl(browser.status?.owner === "human" ? "return" : "takeover")
                    }
                    className="rounded-md border border-primary/25 bg-surface px-2 py-1 text-2xs text-primary hover:bg-primary/10 disabled:opacity-50"
                  >
                    {browser.status?.owner === "human" ? "交还给 Agent" : "我来操作"}
                  </button>
                  <button
                    type="button"
                    disabled={browser.busy}
                    onClick={() => browser.onControl("close")}
                    className="rounded-md px-2 py-1 text-2xs text-on-surface-variant hover:bg-surface-container disabled:opacity-50"
                  >
                    关闭浏览器
                  </button>
                </>
              )}
            </div>
            {browser.error && (
              <p role="alert" className="mt-1.5 text-2xs text-error">
                {browser.error}
              </p>
            )}
          </div>
        </div>
      )}
    </div>
  );
}

export default ComposerToolMenu;
