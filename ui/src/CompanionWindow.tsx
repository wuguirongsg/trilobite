import { invoke } from "@tauri-apps/api/core";
import { Bot, Plus, X } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import AgentPanel from "./components/AgentPanel";
import InnerAbView from "./components/companion/InnerAbView";
import CompanionWorkspace from "./components/companion/CompanionWorkspace";
import { refreshConvIndex } from "./components/agent/convStorage";
import { startNewConversation } from "./components/agent/conversationActions";
import { HistoryPanel } from "./components/agent/HistoryPanel";
import { useAgentStore } from "./stores/agentStore";
import { useT } from "./i18n";

async function closeWindow() {
  await invoke("hide_companion_control_window");
}

import { SettingsVoiceTab } from "./components/settings/SettingsVoiceTab";

type CompanionTab = "workspace" | "chat" | "loop" | "voice";

/** 独立伙伴窗口；新三方工作台与旧伙伴会话分开保留。 */
export default function CompanionWindow() {
  const t = useT();
  const [tab, setTab] = useState<CompanionTab>("workspace");
  const selectedConversationId = useAgentStore((s) => s.selectedConversationId);
  // 自驱循环需要一个稳定的会话标识；无选中会话时用窗口级固定 id 兜底。
  const loopSessionId = useMemo(
    () => selectedConversationId || "companion:inner-loop",
    [selectedConversationId],
  );
  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") void closeWindow();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  useEffect(() => {
    const open = () => setTab("voice");
    window.addEventListener("voice-open-settings", open);
    return () => window.removeEventListener("voice-open-settings", open);
  }, []);

  useEffect(() => {
    void refreshConvIndex();
  }, []);

  return (
    <main className="flex h-screen min-w-0 flex-col overflow-hidden bg-background text-on-surface">
      <header
        className="companion-window__header flex h-12 shrink-0 items-center gap-3 border-b border-outline-variant/30 bg-surface px-4 select-none"
        data-tauri-drag-region
      >
        <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-primary text-on-primary pointer-events-none">
          <Bot size={16} />
        </span>
        <div className="companion-window__title min-w-0 pointer-events-none">
          <h1 className="text-sm font-semibold">伙伴智能体</h1>
          <p className="text-2xs text-on-surface-variant">独立对话空间</p>
        </div>
        <nav className="companion-window__nav ml-4 flex items-center gap-1" data-tauri-drag-region="false">
          <button
            type="button"
            onClick={() => setTab("workspace")}
            className={`rounded-md px-2.5 py-1 text-xs transition-colors ${
              tab === "workspace"
                ? "bg-primary/10 font-medium text-primary"
                : "text-on-surface-variant hover:bg-surface-container"
            }`}
          >
            三方对话
          </button>
          <button
            type="button"
            onClick={() => setTab("chat")}
            className={`rounded-md px-2.5 py-1 text-xs transition-colors ${
              tab === "chat"
                ? "bg-primary/10 font-medium text-primary"
                : "text-on-surface-variant hover:bg-surface-container"
            }`}
          >
            旧版对话
          </button>
          <button
            type="button"
            onClick={() => setTab("loop")}
            className={`rounded-md px-2.5 py-1 text-xs transition-colors ${
              tab === "loop"
                ? "bg-primary/10 font-medium text-primary"
                : "text-on-surface-variant hover:bg-surface-container"
            }`}
          >
            自驱轨迹
          </button>
          <button type="button" onClick={() => setTab("voice")} className={`rounded-md px-2.5 py-1 text-xs ${tab === "voice" ? "bg-primary/10 text-primary" : "text-on-surface-variant"}`}>语音设置</button>
        </nav>
        <span className="companion-window__badge ml-auto rounded-full border border-primary/20 bg-primary/10 px-2 py-1 text-2xs font-medium text-primary pointer-events-none">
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

      {tab === "workspace" ? <div className="min-h-0 flex-1"><CompanionWorkspace /></div> : <div className="flex min-h-0 flex-1">
        <aside className="flex w-64 shrink-0 flex-col border-r border-outline-variant/30 bg-surface-container-low">
          <div className="flex items-center justify-between border-b border-outline-variant/25 px-3 py-2.5">
            <span className="text-xs font-semibold text-on-surface-variant">伙伴对话</span>
            <button
              type="button"
              onClick={() => void startNewConversation(t)}
              className="rounded-md p-1.5 text-primary transition-colors hover:bg-primary/10"
              title="新建伙伴对话"
              aria-label="新建伙伴对话"
            >
              <Plus size={15} />
            </button>
          </div>
          <div className="min-h-0 flex-1 overflow-y-auto pt-2">
            <HistoryPanel excludeBConversations />
          </div>
        </aside>
        {tab === "chat" ? (
          <AgentPanel fullPage />
        ) : tab === "voice" ? (
          <div className="min-w-0 flex-1 overflow-y-auto p-6"><SettingsVoiceTab /></div>
        ) : (
          <div className="min-w-0 flex-1">
            <InnerAbView sessionId={loopSessionId} contextScope={{}} />
          </div>
        )}
      </div>}
    </main>
  );
}
