import { invoke } from "@tauri-apps/api/core";
import { Bot, X } from "lucide-react";
import { useEffect } from "react";
import CompanionWorkspace from "./components/companion/CompanionWorkspace";

async function closeWindow() {
  await invoke("hide_companion_control_window");
}

/** 独立伙伴窗口只呈现新的三方对话工作台。 */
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
        className="companion-window__header flex h-12 shrink-0 items-center gap-3 border-b border-outline-variant/30 bg-surface px-4 select-none"
        data-tauri-drag-region
      >
        <span className="companion-window__brand-mark pointer-events-none">
          <Bot size={15} />
        </span>
        <div className="companion-window__title min-w-0 pointer-events-none">
          <h1 className="text-sm font-semibold">Trilobite 协作工作台</h1>
        </div>
        <span className="companion-window__mode pointer-events-none">B ↔ A 协作</span>
        <button
          type="button"
          onClick={() => void closeWindow()}
          className="ml-auto rounded-md p-1.5 text-on-surface-variant transition-colors hover:bg-surface-container hover:text-on-surface"
          aria-label="关闭伙伴窗口"
        >
          <X size={16} />
        </button>
      </header>
      <div className="min-h-0 flex-1"><CompanionWorkspace /></div>
    </main>
  );
}
