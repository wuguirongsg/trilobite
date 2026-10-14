import {
  FolderTree,
  GitCommit,
  Loader2,
  MessageCircle,
  Plus,
  RefreshCw,
  UploadCloud,
} from "lucide-react";
import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { listen } from "@tauri-apps/api/event";
import { useFileStore } from "../stores/fileStore";
import { useUiStore } from "../stores/uiStore";
import { useT } from "../i18n";
import { FileTree } from "./workspace/FileTree";
import { ChangedFilesList } from "./sidebar/ChangedFilesList";
import { NavRail } from "./sidebar/NavRail";
import { ProjectSwitcher } from "./sidebar/ProjectSwitcher";
import { currentWorkspaceProjectId, useWorkspaceProjectId } from "../lib/workspaceProject";
import { HistoryPanel } from "./agent/HistoryPanel";
import { startNewConversation } from "./agent/conversationActions";
import {
  NAV_RAIL_WIDTH,
  SIDEBAR_WIDTH_KEY,
  clampSidebarWidth,
  persistNumber,
  readSidebarWidth,
  sidebarPanelContent,
} from "./sidebar/sidebarLayout";

/**
 * 面板标题栏（REQ-72）：面板一次只放一个列表，因此不再有折叠/分栏。
 */
function PanelHeader({
  title,
  icon,
  actions,
}: {
  title: string;
  icon: ReactNode;
  actions?: ReactNode;
}) {
  return (
    <div className="px-2.5 h-9 flex items-center justify-between text-xs font-mono tracking-wider text-on-surface-variant border-b border-outline-variant flex-shrink-0">
      <div className="flex min-w-0 flex-1 items-center gap-1 px-1">
        {icon}
        <span className="truncate font-bold text-on-surface">{title}</span>
      </div>
      {actions ? <div className="flex items-center gap-0.5 text-on-surface-variant">{actions}</div> : null}
    </div>
  );
}

export default function Sidebar() {
  const t = useT();
  const { view, sidebarPinned } = useUiStore();
  const panelContent = sidebarPanelContent(view);

  const [sidebarHovered, setSidebarHovered] = useState(false);
  const draggingRef = useRef(false);

  // 面板宽度（不含图标栏）；图标栏宽度固定，不参与拖拽。
  const [width, setWidth] = useState(readSidebarWidth);
  const [showChangedFiles, setShowChangedFiles] = useState(false);

  // REQ-81：图标栏常驻，固定/悬停只决定面板是否在图标栏旁展开。
  // 未固定时面板浮在内容之上（不挤压主区），固定时与图标栏并排占位。
  const panelVisible = Boolean(panelContent) && (sidebarPinned || sidebarHovered);
  const panelFloating = panelVisible && !sidebarPinned;
  const asideWidth = NAV_RAIL_WIDTH + (panelVisible && !panelFloating ? width : 0);

  useEffect(() => {
    if (sidebarPinned) setSidebarHovered(false);
  }, [sidebarPinned]);

  const {
    gitStatus,
    refreshGitStatus,
    hasRemote,
    refreshRemoteStatus,
    syncGit,
    syncing,
  } = useUiStore();
  const { refreshExpanded } = useFileStore();
  const workspaceProjectId = useWorkspaceProjectId();
  const [syncMsg, setSyncMsg] = useState<{ ok: boolean; text: string } | null>(null);

  const pendingCount = gitStatus
    ? gitStatus.staged + gitStatus.modified + gitStatus.untracked
    : 0;

  useEffect(() => {
    refreshGitStatus();
    refreshRemoteStatus();

    const onVaultChanged = () => {
      // 刷新用户选择的浏览项目，不跟随聊天绑定。
      void useFileStore
        .getState()
        .setProject(currentWorkspaceProjectId(), { force: true });
    };
    window.addEventListener("tlb:vault-changed", onVaultChanged);

    let unlisten: (() => void) | undefined;
    listen("tlb:git-committed", () => { void refreshGitStatus(); })
      .then((fn) => { unlisten = fn; })
      .catch(console.error);

    return () => {
      window.removeEventListener("tlb:vault-changed", onVaultChanged);
      unlisten?.();
    };
  }, [refreshGitStatus, refreshRemoteStatus]);

  useEffect(() => {
    setShowChangedFiles(false);
    useUiStore.getState().closeGitDiff();
    useUiStore.setState({ gitStatus: null, hasRemote: false });
    void refreshGitStatus();
    void refreshRemoteStatus();
  }, [workspaceProjectId, refreshGitStatus, refreshRemoteStatus]);

  const handleSync = async () => {
    try {
      const result = await syncGit();
      setSyncMsg({ ok: true, text: result.message });
    } catch (e) {
      setSyncMsg({ ok: false, text: String(e) });
    } finally {
      setTimeout(() => setSyncMsg(null), 4000);
    }
  };

  const handleRefresh = () => {
    const expanded = Object.keys(useFileStore.getState().childrenByDir).filter(Boolean);
    void refreshExpanded(expanded);
    void refreshGitStatus();
  };

  const onWidthDragStart = useCallback((event: React.PointerEvent<HTMLDivElement>) => {
    event.preventDefault();
    draggingRef.current = true;
    const startX = event.clientX;
    const startWidth = width;

    const onMove = (moveEvent: PointerEvent) => {
      setWidth(clampSidebarWidth(startWidth + (moveEvent.clientX - startX)));
    };
    const onUp = (upEvent: PointerEvent) => {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      document.body.style.cursor = "";
      document.body.style.userSelect = "";
      draggingRef.current = false;
      const finalWidth = clampSidebarWidth(startWidth + (upEvent.clientX - startX));
      setWidth(finalWidth);
      persistNumber(SIDEBAR_WIDTH_KEY, finalWidth);
    };

    document.body.style.cursor = "col-resize";
    document.body.style.userSelect = "none";
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
  }, [width]);

  return (
    <aside
      className="glass-pane relative z-30 flex h-full flex-shrink-0 bg-surface-container-low border-r border-outline-variant/20"
      style={{ width: asideWidth }}
      onMouseEnter={() => {
        if (!sidebarPinned) setSidebarHovered(true);
      }}
      onMouseLeave={() => {
        if (!sidebarPinned && !draggingRef.current) setSidebarHovered(false);
      }}
    >
      <NavRail pendingCount={pendingCount} />

      {panelContent && panelVisible ? (
        <div
          className={
            panelFloating
              ? "absolute left-full top-0 z-[100] flex min-w-0 min-h-0 flex-col border-r border-outline-variant bg-surface-container-low p-2 shadow-xl"
              : "relative flex min-w-0 flex-1 flex-col min-h-0 p-2"
          }
          style={panelFloating ? { width } : undefined}
        >
          {panelContent === "files" && (
            <div className="relative z-10 mb-2 flex-shrink-0">
              <ProjectSwitcher />
            </div>
          )}
          <div className="flex min-h-0 flex-1 flex-col overflow-hidden rounded-xl border border-outline-variant bg-surface shadow-sm">
          {panelContent === "chats" ? (
            <>
              <PanelHeader
                title={t("sidebar.chats")}
                icon={<MessageCircle size={14} className="text-primary" />}
                actions={(
                  <button
                    type="button"
                    onClick={() => void startNewConversation(t)}
                    className="p-1 rounded hover:bg-surface-container text-on-surface-variant/60 hover:text-on-surface transition-colors"
                    title={t("agent.new_chat")}
                    aria-label={t("agent.new_chat")}
                  >
                    <Plus size={14} />
                  </button>
                )}
              />
              <div className="min-h-0 flex-1 overflow-y-auto">
                <HistoryPanel />
              </div>
            </>
          ) : (
            <>
              <PanelHeader
                title={t("sidebar.files")}
                icon={<FolderTree size={14} className="text-primary" />}
                actions={(
                  <>
                    <button
                      onClick={() => {
                        if (showChangedFiles) {
                          setShowChangedFiles(false);
                          return;
                        }
                        setShowChangedFiles(true);
                        // 打开"更改"列表时刷新一次，避免用到过期的文件列表
                        void refreshGitStatus();
                      }}
                      className={`relative p-1 rounded transition-colors ${
                        pendingCount > 0
                          ? "text-primary hover:bg-primary/10"
                          : "text-on-surface-variant/60 hover:text-on-surface"
                      }`}
                      title={pendingCount > 0 ? t("sidebar.pending_files", { n: pendingCount }) : t("sidebar.commit")}
                    >
                      <GitCommit size={14} />
                      {pendingCount > 0 && (
                        <span className="absolute -top-0.5 -right-0.5 w-3.5 h-3.5 rounded-full bg-primary text-on-primary text-[9px] font-bold flex items-center justify-center leading-none">
                          {pendingCount > 9 ? "9+" : pendingCount}
                        </span>
                      )}
                    </button>
                    {hasRemote && (
                      <button
                        onClick={handleSync}
                        disabled={syncing}
                        className="p-1 rounded hover:bg-surface-container text-on-surface-variant/60 hover:text-primary disabled:opacity-40 transition-colors"
                        title={t("sidebar.sync_remote")}
                      >
                        {syncing ? <Loader2 size={14} className="animate-spin" /> : <UploadCloud size={14} />}
                      </button>
                    )}
                    <button
                      onClick={handleRefresh}
                      className="p-1 rounded hover:bg-surface-container text-on-surface-variant/60 hover:text-on-surface transition-colors"
                      title={t("workspace_fs.refresh")}
                    >
                      <RefreshCw size={14} />
                    </button>
                  </>
                )}
              />

              <div className="min-h-0 flex-1 flex flex-col overflow-hidden">
                {syncMsg && (
                  <div className={`mx-3 my-2 px-2.5 py-1.5 rounded-lg text-xs flex-shrink-0 ${syncMsg.ok ? "bg-primary/10 text-primary" : "bg-error/10 text-error"}`}>
                    {syncMsg.text}
                  </div>
                )}
                {showChangedFiles ? (
                  <ChangedFilesList onBack={() => setShowChangedFiles(false)} />
                ) : (
                  <FileTree key={workspaceProjectId} />
                )}
              </div>
            </>
          )}
          </div>

          {sidebarPinned ? (
            <div
              role="separator"
              aria-orientation="vertical"
              aria-label={t("sidebar.resize")}
              onPointerDown={onWidthDragStart}
              className="absolute right-0 top-0 bottom-0 z-20 w-1.5 translate-x-1/2 cursor-col-resize group"
            >
              <div className="ml-auto h-full w-px bg-transparent transition-colors group-hover:bg-primary/35 group-active:bg-primary/55" />
            </div>
          ) : null}
        </div>
      ) : null}
    </aside>
  );
}
