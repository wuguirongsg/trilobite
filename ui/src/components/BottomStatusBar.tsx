import { useEffect } from "react";
import { useT } from "../i18n";
import { deriveAutonomyPresentation } from "../lib/autonomy";
import { useUiStore } from "../stores/uiStore";
import { useAgentStore } from "../stores/agentStore";
import { useAutonomyStore } from "../stores/autonomyStore";
import { useFileStore } from "../stores/fileStore";

export function BottomStatusBar() {
  const t = useT();
  const gitStatus = useUiStore((s) => s.gitStatus);
  const view = useUiStore((s) => s.view);
  const setView = useUiStore((s) => s.setView);
  const openAutonomyPanel = useUiStore((s) => s.openAutonomyPanel);
  const streaming = useAgentStore((s) => Boolean(s.activeRunByConversation[s.selectedConversationId]));
  const autonomySnapshot = useAutonomyStore((s) => s.snapshot);
  const refreshAutonomy = useAutonomyStore((s) => s.refresh);
  const currentFile = useFileStore((s) => s.current);

  const branchName = gitStatus?.branch || "main";
  const fileExt = currentFile?.relativePath.split(".").pop()?.toUpperCase() || "MD";
  const autonomy = deriveAutonomyPresentation(autonomySnapshot);
  const autonomyLabel = autonomy.status === "offline"
    ? "OFFLINE"
    : autonomy.status === "observing"
      ? "OBSERVING"
      : autonomy.status === "paused"
        ? "PAUSED"
        : autonomy.status === "waiting"
          ? "WAITING"
          : autonomy.status === "exploring"
            ? `EXPLORING ${autonomy.count}`
            : autonomy.status === "attention"
              ? `NEEDS ATTENTION ${autonomy.count}`
              : `CANDIDATES ${autonomy.count}`;

  useEffect(() => {
    void refreshAutonomy();
    const timer = window.setInterval(() => void refreshAutonomy(), 30_000);
    return () => window.clearInterval(timer);
  }, [refreshAutonomy]);

  async function handleOpenAutonomy() {
    if (view !== "workspace") await setView("workspace");
    openAutonomyPanel();
  }

  return (
    <footer className="h-6 bg-surface-container-lowest/90 border-t border-outline-variant/20 flex items-center justify-between px-3 text-[11px] font-mono text-on-surface-variant/70 z-30 select-none flex-shrink-0">
      <div className="flex items-center space-x-4">
        <div className="flex items-center space-x-1.5 text-primary">
          <span className="w-1.5 h-1.5 rounded-full bg-primary animate-pulse" />
          <span className="font-semibold">EVO_CORE: 0 ERRORS</span>
        </div>
        <div className="flex items-center space-x-1">
          <span className="text-on-surface-variant/40">BRANCH:</span>
          <span className="text-on-surface">{branchName}</span>
        </div>
        <div className="flex items-center space-x-1">
          <span className="text-on-surface-variant/40">ENCODING:</span>
          <span className="text-on-surface">UTF-8</span>
        </div>
        {currentFile && (
          <div className="hidden sm:flex items-center space-x-1">
            <span className="text-on-surface-variant/40">SYNTAX:</span>
            <span className="text-on-surface">{fileExt}</span>
          </div>
        )}
      </div>
      <div className="flex items-center space-x-4">
        <div className="hidden md:flex items-center space-x-1">
          <span className="text-on-surface-variant/40">MEMORY:</span>
          <span className="text-on-surface">412 MB</span>
        </div>
        <div className="hidden sm:flex items-center space-x-1">
          <span className="text-on-surface-variant/40">STATE:</span>
          <span className={streaming ? "text-primary animate-pulse font-bold" : "text-on-surface"}>
            {streaming ? "REASONING..." : "IDLE"}
          </span>
        </div>
        <button
          type="button"
          onClick={() => void handleOpenAutonomy()}
          title={t("autonomy.open_center")}
          className={`flex items-center space-x-1.5 rounded px-1 transition-colors hover:bg-secondary/10 ${autonomy.status === "offline" ? "text-on-surface-variant/45" : "text-secondary"}`}
        >
          <span className={`w-1.5 h-1.5 rounded-full ${autonomy.status === "offline" ? "bg-on-surface-variant/30" : "bg-secondary animate-pulse"}`} />
          <span className="font-semibold">AUTONOMY: {autonomyLabel}</span>
        </button>
      </div>
    </footer>
  );
}
