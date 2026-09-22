import { invoke } from "@tauri-apps/api/core";
import { Bot, MessageCircle, Sparkles, X } from "lucide-react";
import { useEffect } from "react";

async function closeWindow() {
  await invoke("hide_companion_control_window");
}

/** 独立伙伴窗口的壳层；对话数据与 ReAct 在后续切片接入。 */
export default function CompanionWindow() {
  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") void closeWindow();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  return (
    <main className="flex h-screen min-w-0 flex-col overflow-hidden bg-background text-on-surface">
      <header
        className="flex h-12 shrink-0 items-center gap-3 border-b border-outline-variant/30 bg-surface px-4 select-none"
        data-tauri-drag-region
      >
        <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-primary text-on-primary pointer-events-none">
          <Bot size={16} />
        </span>
        <div className="min-w-0 pointer-events-none">
          <h1 className="text-sm font-semibold">伙伴智能体</h1>
          <p className="text-2xs text-on-surface-variant">独立对话空间</p>
        </div>
        <span className="ml-auto rounded-full border border-primary/20 bg-primary/10 px-2 py-1 text-2xs font-medium text-primary pointer-events-none">
          MVP
        </span>
        <button
          type="button"
          onClick={() => void closeWindow()}
          className="rounded-md p-1.5 text-on-surface-variant transition-colors hover:bg-surface-container hover:text-on-surface"
          aria-label="关闭伙伴窗口"
        >
          <X size={16} />
        </button>
      </header>

      <section className="flex min-h-0 flex-1 items-center justify-center p-6">
        <div className="w-full max-w-xl rounded-2xl border border-outline-variant/30 bg-surface p-7 shadow-sm">
          <div className="flex items-start gap-4">
            <span className="mt-0.5 flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-primary/10 text-primary">
              <Sparkles size={20} />
            </span>
            <div>
              <h2 className="text-base font-semibold">伙伴窗口已就绪</h2>
              <p className="mt-2 text-sm leading-6 text-on-surface-variant">
                这是独立于 Research Agent 的对话入口。下一步会接入专属会话列表、消息持久化和完整 ReAct 执行。
              </p>
            </div>
          </div>
          <div className="mt-6 flex items-center gap-2 rounded-xl border border-outline-variant/25 bg-surface-container-low px-4 py-3 text-sm text-on-surface-variant">
            <MessageCircle size={16} className="shrink-0 text-primary" />
            当前切片只验证窗口与生命周期，不会伪装成已可执行的对话。
          </div>
        </div>
      </section>
    </main>
  );
}
