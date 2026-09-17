import { useEffect } from "react";
import { CircleAlert, Eye, FileCode, GitBranch, Loader2, MemoryStick } from "lucide-react";
import { useT, type I18nKey, type TFunction } from "../i18n";
import { deriveAutonomyPresentation, type AutonomyStatus } from "../lib/autonomy";
import { useUiStore } from "../stores/uiStore";
import { useAgentStore } from "../stores/agentStore";
import { useAutonomyStore } from "../stores/autonomyStore";
import { useFileStore } from "../stores/fileStore";
import { formatMemoryMb, useStatusTelemetryStore } from "../stores/statusTelemetryStore";

const AUTONOMY_LABEL: Record<AutonomyStatus, I18nKey> = {
  offline: "statusbar.autonomy_offline",
  observing: "statusbar.autonomy_observing",
  paused: "statusbar.autonomy_paused",
  waiting: "statusbar.autonomy_waiting",
  exploring: "statusbar.autonomy_exploring",
  attention: "statusbar.autonomy_attention",
  candidates: "statusbar.autonomy_candidates",
};

export function BottomStatusBarView({
  t,
  branchName,
  fileExt,
  encoding,
  errorCount,
  memoryMb,
  streaming,
  autonomyStatus,
  autonomyLabel,
  onOpenAutonomy,
}: {
  t: TFunction;
  branchName: string;
  fileExt: string | null;
  encoding: string;
  errorCount: number;
  memoryMb: number | null;
  streaming: boolean;
  autonomyStatus: AutonomyStatus;
  autonomyLabel: string;
  onOpenAutonomy: () => void;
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
        <button
          type="button"
          onClick={onOpenAutonomy}
          title={`${t("autonomy.open_center")} · ${autonomyLabel}`}
          className={`flex items-center gap-1 rounded px-1 transition-colors hover:bg-secondary/10 ${autonomyStatus === "offline" ? "text-on-surface-variant/45" : "text-secondary"}`}
        >
          <Eye size={12} className="shrink-0" />
          <span className="font-semibold">{autonomyLabel}</span>
        </button>
      </div>
    </footer>
  );
}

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
  const telemetry = useStatusTelemetryStore((s) => s.snapshot);
  const refreshTelemetry = useStatusTelemetryStore((s) => s.refresh);
  const filePath = currentFile?.absolutePath ?? null;

  const branchName = gitStatus?.branch || "main";
  const fileExt = currentFile?.relativePath.split(".").pop()?.toUpperCase() || null;
  const autonomy = deriveAutonomyPresentation(autonomySnapshot);
  const autonomyLabel = t(AUTONOMY_LABEL[autonomy.status], { n: autonomy.count });
  const encoding = telemetry?.encoding || "UTF-8";
  const errorCount = telemetry?.error_count ?? 0;
  const memoryMb = telemetry?.memory_mb ?? null;

  useEffect(() => {
    void refreshAutonomy();
    const timer = window.setInterval(() => void refreshAutonomy(), 30_000);
    return () => window.clearInterval(timer);
  }, [refreshAutonomy]);

  useEffect(() => {
    void refreshTelemetry(filePath);
    const timer = window.setInterval(() => void refreshTelemetry(filePath), 5_000);
    return () => window.clearInterval(timer);
  }, [filePath, refreshTelemetry]);

  async function handleOpenAutonomy() {
    if (view !== "workspace") await setView("workspace");
    openAutonomyPanel();
  }

  return (
    <BottomStatusBarView
      t={t}
      branchName={branchName}
      fileExt={fileExt}
      encoding={encoding}
      errorCount={errorCount}
      memoryMb={memoryMb}
      streaming={streaming}
      autonomyStatus={autonomy.status}
      autonomyLabel={autonomyLabel}
      onOpenAutonomy={() => void handleOpenAutonomy()}
    />
  );
}