import { useEffect } from "react";
import { CircleAlert, FileCode, GitBranch, Loader2, MemoryStick } from "lucide-react";
import { useT, type TFunction } from "../i18n";
import { useUiStore } from "../stores/uiStore";
import { useAgentStore } from "../stores/agentStore";
import { useFileStore } from "../stores/fileStore";
import { formatMemoryMb, useStatusTelemetryStore } from "../stores/statusTelemetryStore";
import { useMcpSummary, type McpSummary } from "./mcp/useMcpSummary";

export function BottomStatusBarView({
  t,
  branchName,
  fileExt,
  encoding,
  errorCount,
  memoryMb,
  streaming,
  mcpSummary = null,
  onOpenMcp,
}: {
  t: TFunction;
  branchName: string;
  fileExt: string | null;
  encoding: string;
  errorCount: number;
  memoryMb: number | null;
  streaming: boolean;
  mcpSummary?: McpSummary | null;
  onOpenMcp?: () => void;
}) {
  return (
    <footer className="h-6 bg-surface-container-lowest/90 border-t border-outline-variant/20 flex items-center justify-between px-3 text-[11px] font-mono text-on-surface-variant/70 z-30 select-none flex-shrink-0">
      <div className="flex items-center gap-3">
        <span className="flex items-center gap-1" title={t("statusbar.branch")}>
          <GitBranch size={12} className="shrink-0" />
          <span className="text-on-surface">{branchName}</span>
        </span>
        <span className="hidden sm:flex items-center gap-1" title={t("statusbar.encoding")}>
          <span className="text-on-surface">{encoding}</span>
        </span>
        {fileExt && (
          <span className="hidden sm:flex items-center gap-1" title={t("statusbar.syntax")}>
            <FileCode size={12} className="shrink-0" />
            <span className="text-on-surface">{fileExt}</span>
          </span>
        )}
        <span
          className={`flex items-center gap-1 ${errorCount > 0 ? "text-error" : ""}`}
          title={t("statusbar.errors")}
        >
          <CircleAlert size={12} className="shrink-0" />
          <span className="text-on-surface">{errorCount}</span>
        </span>
      </div>
      <div className="flex items-center gap-3">
        {mcpSummary && mcpSummary.total > 0 && (
          <button
            type="button"
            onClick={onOpenMcp}
            title={t("mcp.badge_title")}
            className="flex items-center gap-1 hover:text-on-surface"
          >
            <span className={`w-1.5 h-1.5 rounded-full ${mcpSummary.connected > 0 ? "bg-emerald-500" : "bg-on-surface-variant/50"}`} />
            <span className="text-on-surface">
              {t("mcp.badge_summary", { connected: mcpSummary.connected, total: mcpSummary.total })}
            </span>
          </button>
        )}
        <span className="hidden md:flex items-center gap-1" title={t("statusbar.memory")}>
          <MemoryStick size={12} className="shrink-0" />
          <span className="text-on-surface">{formatMemoryMb(memoryMb)}</span>
        </span>
        <span
          className={`hidden sm:flex items-center gap-1${streaming ? " text-primary" : ""}`}
          title={streaming ? t("statusbar.reasoning") : t("statusbar.idle")}
        >
          {streaming ? (
            <Loader2 size={12} className="shrink-0 animate-spin" />
          ) : (
            <span className="w-1.5 h-1.5 rounded-full bg-on-surface-variant/50" />
          )}
          <span className={streaming ? "animate-pulse font-semibold" : "text-on-surface"}>
            {streaming ? t("statusbar.reasoning") : t("statusbar.idle")}
          </span>
        </span>
      </div>
    </footer>
  );
}

export function BottomStatusBar() {
  const t = useT();
  const gitStatus = useUiStore((s) => s.gitStatus);
  const streaming = useAgentStore((s) => Boolean(s.activeRunByConversation[s.selectedConversationId]));
  const currentFile = useFileStore((s) => s.current);
  const telemetry = useStatusTelemetryStore((s) => s.snapshot);
  const mcpSummary = useMcpSummary();
  const refreshTelemetry = useStatusTelemetryStore((s) => s.refresh);
  const filePath = currentFile?.absolutePath ?? null;

  const branchName = gitStatus?.branch || "main";
  const fileExt = currentFile?.relativePath.split(".").pop()?.toUpperCase() || null;
  const encoding = telemetry?.encoding || "UTF-8";
  const errorCount = telemetry?.error_count ?? 0;
  const memoryMb = telemetry?.memory_mb ?? null;

  useEffect(() => {
    void refreshTelemetry(filePath);
    const timer = window.setInterval(() => void refreshTelemetry(filePath), 5_000);
    return () => window.clearInterval(timer);
  }, [filePath, refreshTelemetry]);

  return (
    <BottomStatusBarView
      t={t}
      branchName={branchName}
      fileExt={fileExt}
      encoding={encoding}
      errorCount={errorCount}
      memoryMb={memoryMb}
      streaming={streaming}
      mcpSummary={mcpSummary}
      onOpenMcp={() => {
        const ui = useUiStore.getState();
        ui.setSettingsTab("mcp");
        void ui.setView("settings");
      }}
    />
  );
}
