import {
  Bot,
  ChevronDown,
  Clock,
  FolderTree,
  GitBranch,
  GitCommit,
  LayoutGrid,
  Loader2,
  MessageCircle,
  PenLine,
  Plus,
  RefreshCw,
  Rows3,
  UploadCloud,
} from "lucide-react";
import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { listen } from "@tauri-apps/api/event";
import { useFileStore } from "../stores/fileStore";
import { useUiStore, type AppView } from "../stores/uiStore";
import { useT, type I18nKey } from "../i18n";
import { FileTree } from "./workspace/FileTree";
import { ChangedFilesList } from "./sidebar/ChangedFilesList";
import { VaultSwitcher } from "./sidebar/VaultSwitcher";
import { currentWorkspaceProjectId, useWorkspaceProjectId } from "../lib/workspaceProject";
import { HistoryPanel } from "./agent/HistoryPanel";
import { startNewConversation } from "./agent/conversationActions";
import {
  CHATS_COLLAPSED_KEY,
  CHATS_PANE_MIN_HEIGHT,
  CHATS_RATIO_KEY,
  FILES_COLLAPSED_KEY,
  FILES_PANE_MIN_HEIGHT,
  SIDEBAR_WIDTH_KEY,
  chatsRatioFromPointer,
  persistBool,
  persistNumber,
  readChatsRatio,
  readSidebarWidth,
  readStoredBool,
  sectionFlexStyle,
  clampSidebarWidth,
} from "./sidebar/sidebarLayout";

const NAV: {
  id: AppView;
  labelKey: I18nKey;
  icon: React.ElementType;
  iconColor?: string;
  badge?: (pendingCount: number) => React.ReactNode;
}[] = [
  {
    id: "workspace",
    labelKey: "nav.workspace",
    icon: PenLine,
    badge: () => (
      <span className="text-[11px] text-primary font-mono uppercase bg-primary/15 px-1 rounded font-bold">
        Act
      </span>
    ),
  },
  {
    id: "gallery",
    labelKey: "nav.gallery",
    icon: LayoutGrid,
    iconColor: "text-secondary",
    badge: () => <span className="text-[11px] font-mono text-on-surface-variant/60">08</span>,
  },
  {
    id: "projects",
    labelKey: "nav.projects",
    icon: Rows3,
    iconColor: "text-tertiary",
  },
  {
    id: "agent",
    labelKey: "nav.agent",
    icon: Bot,
    iconColor: "text-purple-400",
    badge: () => <span className="w-1.5 h-1.5 rounded-full bg-purple-500 animate-ping inline-block mr-1" />,
  },
  {
    id: "git",
    labelKey: "nav.git",
    icon: Clock,
    iconColor: "text-primary",
    badge: (count) => (
      <span className="text-[11px] text-secondary bg-secondary/10 px-1.5 py-0.5 rounded border border-secondary/30 font-mono font-bold">
        {count > 0 ? `+${count}` : "clean"}
      </span>
    ),
  },
];

function SectionHeader({
  title,
  icon,
  collapsed,
  onToggle,
  actions,
}: {
  title: string;
  icon: ReactNode;
  collapsed: boolean;
  onToggle: () => void;
  actions?: ReactNode;
}) {
  return (
    <div className="px-2 h-8 flex items-center justify-between text-xs font-mono tracking-wider text-on-surface-variant/70 border-b border-outline-variant/30 flex-shrink-0">
      <button
        type="button"
        onClick={onToggle}
        className="flex min-w-0 flex-1 items-center gap-1 rounded-sm px-1 py-0.5 text-left hover:bg-surface-container/70"
        aria-expanded={!collapsed}
      >
        <ChevronDown
          size={13}
          className={`flex-shrink-0 text-on-surface-variant/50 transition-transform ${collapsed ? "-rotate-90" : ""}`}
        />
        {icon}
        <span className="truncate font-bold text-on-surface">{title}</span>
      </button>
      {actions ? <div className="flex items-center gap-0.5 text-on-surface-variant/70">{actions}</div> : null}
    </div>
  );
}

export default function Sidebar() {
  const t = useT();
  const { view, setView, sidebarPinned } = useUiStore();
  const [sidebarHovered, setSidebarHovered] = useState(false);
  const sidebarExpanded = sidebarPinned || sidebarHovered;
  const draggingRef = useRef(false);

  const [width, setWidth] = useState(readSidebarWidth);
  const [chatsCollapsed, setChatsCollapsed] = useState(() => readStoredBool(CHATS_COLLAPSED_KEY, false));
  const [filesCollapsed, setFilesCollapsed] = useState(() => readStoredBool(FILES_COLLAPSED_KEY, false));
  const [showChangedFiles, setShowChangedFiles] = useState(false);
  const [chatsRatio, setChatsRatio] = useState(readChatsRatio);
  const explorerRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (sidebarPinned) setSidebarHovered(false);
  }, [sidebarPinned]);

  useEffect(() => {
    if (sidebarPinned) return;
    const onMouseMove = (e: MouseEvent) => {
      if (draggingRef.current) return;
      setSidebarHovered((expanded) => {
        if (e.clientX <= 14) return true;
        if (e.clientX > width + 8) return false;
        return expanded;
      });
    };
    document.addEventListener("mousemove", onMouseMove);
    return () => document.removeEventListener("mousemove", onMouseMove);
  }, [sidebarPinned, width]);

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
      // REQ-63：面板根由「当前选中对话的绑定项目」决定；这里只重新拉取该根，
      // 不回落任何项目（未绑定对话保持空态）。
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
    void useFileStore.getState().setProject(workspaceProjectId);
  }, [workspaceProjectId]);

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

  const onSplitDragStart = useCallback((event: React.PointerEvent<HTMLDivElement>) => {
    event.preventDefault();
    draggingRef.current = true;
    const el = explorerRef.current;
    if (!el) return;

    const onMove = (moveEvent: PointerEvent) => {
      const rect = el.getBoundingClientRect();
      setChatsRatio(chatsRatioFromPointer(moveEvent.clientY, rect.top, rect.height));
    };
    const onUp = (upEvent: PointerEvent) => {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      document.body.style.cursor = "";
      document.body.style.userSelect = "";
      draggingRef.current = false;
      const rect = el.getBoundingClientRect();
      const ratio = chatsRatioFromPointer(upEvent.clientY, rect.top, rect.height);
      setChatsRatio(ratio);
      persistNumber(CHATS_RATIO_KEY, ratio);
    };

    document.body.style.cursor = "row-resize";
    document.body.style.userSelect = "none";
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
  }, []);

  const toggleChats = () => {
    setChatsCollapsed((current) => {
      const next = !current;
      persistBool(CHATS_COLLAPSED_KEY, next);
      return next;
    });
  };

  const toggleFiles = () => {
    setFilesCollapsed((current) => {
      const next = !current;
      persistBool(FILES_COLLAPSED_KEY, next);
      return next;
    });
  };

  const bothOpen = !chatsCollapsed && !filesCollapsed;
  const chatsFlex = bothOpen
    ? sectionFlexStyle(chatsRatio, CHATS_PANE_MIN_HEIGHT)
    : { flexGrow: 1, flexShrink: 1, flexBasis: 0, minHeight: CHATS_PANE_MIN_HEIGHT };
  const filesFlex = bothOpen
    ? sectionFlexStyle(1 - chatsRatio, FILES_PANE_MIN_HEIGHT)
    : { flexGrow: 1, flexShrink: 1, flexBasis: 0, minHeight: FILES_PANE_MIN_HEIGHT };

  return (
    <aside
      className={`glass-pane relative flex flex-col bg-surface-container-low border-r border-outline-variant/20 h-full transition-transform duration-200 ease-out${
        sidebarPinned ? " flex-shrink-0" : " absolute left-0 top-0 z-[100] shadow-xl"
      }`}
      style={{ width, transform: sidebarExpanded ? undefined : "translateX(-100%)" }}
      onMouseLeave={() => {
        if (!sidebarPinned && !draggingRef.current) setSidebarHovered(false);
      }}
    >
      <div className="relative flex min-h-0 flex-1 flex-col">
      <nav className="p-2.5 space-y-1 flex-shrink-0 border-b border-outline-variant/30">
        {NAV.map(({ id, labelKey, icon: Icon, iconColor, badge }) => {
          const isActive = view === id;
          return (
            <button
              key={id}
              onClick={() => setView(id)}
              className={`w-full flex items-center justify-between px-3 py-1.5 rounded text-sm font-medium transition-all group ${
                isActive
                  ? "bg-surface-container border border-primary/40 text-on-surface shadow-sm font-semibold glow-green-sm"
                  : "text-on-surface-variant hover:bg-surface-container/60 hover:text-on-surface border border-transparent"
              }`}
            >
              <div className="flex items-center space-x-2">
                <Icon
                  size={16}
                  className={isActive ? "text-primary drop-shadow-[0_0_5px_rgba(0,255,157,0.5)]" : (iconColor ?? "text-on-surface-variant/60")}
                />
                <span className="tracking-wide">{t(labelKey)}</span>
              </div>
              {badge ? badge(pendingCount) : null}
            </button>
          );
        })}
      </nav>

      <div ref={explorerRef} className="flex-1 overflow-hidden flex flex-col min-h-0">
        <SectionHeader
          title={t("sidebar.chats")}
          icon={<MessageCircle size={14} className="text-primary" />}
          collapsed={chatsCollapsed}
          onToggle={toggleChats}
          actions={(
            <button
              type="button"
              onClick={() => {
                if (chatsCollapsed) {
                  setChatsCollapsed(false);
                  persistBool(CHATS_COLLAPSED_KEY, false);
                }
                void startNewConversation(t);
              }}
              className="p-1 rounded hover:bg-surface-container text-on-surface-variant/60 hover:text-on-surface transition-colors"
              title={t("agent.new_chat")}
            >
              <Plus size={14} />
            </button>
          )}
        />
        <div
          className={`min-h-0 overflow-y-auto ${chatsCollapsed ? "hidden" : ""}`}
          style={chatsCollapsed ? undefined : chatsFlex}
        >
          <HistoryPanel />
        </div>

        {bothOpen && (
          <div
            role="separator"
            aria-orientation="horizontal"
            aria-label={t("sidebar.resize_sections")}
            onPointerDown={onSplitDragStart}
            className="h-1.5 flex-shrink-0 cursor-row-resize group flex items-center"
          >
            <div className="h-px w-full bg-outline-variant/25 group-hover:bg-primary/40 group-active:bg-primary/55" />
          </div>
        )}

        <SectionHeader
          title={t("sidebar.files")}
          icon={<FolderTree size={14} className="text-primary" />}
          collapsed={filesCollapsed}
          onToggle={toggleFiles}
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
                title={pendingCount > 0 ? `${pendingCount} 个文件待提交` : "提交"}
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
                  title="同步到远端（fetch + merge + push）"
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

        <div
          className={`min-h-0 overflow-hidden ${filesCollapsed ? "hidden" : "flex flex-col"}`}
          style={filesCollapsed ? undefined : filesFlex}
        >
          {syncMsg && (
            <div className={`mx-3 my-2 px-2.5 py-1.5 rounded-lg text-xs flex-shrink-0 ${syncMsg.ok ? "bg-primary/10 text-primary" : "bg-error/10 text-error"}`}>
              {syncMsg.text}
            </div>
          )}
          {showChangedFiles ? (
            <ChangedFilesList onBack={() => setShowChangedFiles(false)} />
          ) : (
            <FileTree />
          )}
        </div>
      </div>

      <div
        role="separator"
        aria-orientation="vertical"
        aria-label={t("sidebar.resize")}
        onPointerDown={onWidthDragStart}
        className="absolute right-0 top-0 bottom-0 z-20 w-1.5 translate-x-1/2 cursor-col-resize group"
      >
        <div className="ml-auto h-full w-px bg-transparent transition-colors group-hover:bg-primary/35 group-active:bg-primary/55" />
      </div>
      </div>

      <div className="relative z-30 overflow-visible p-2.5 bg-surface-container-low border-t border-outline-variant/30 flex items-center justify-between text-sm font-mono flex-shrink-0">
        <div className="flex items-center space-x-2 text-on-surface-variant/70">
          <GitBranch size={14} className="text-primary" />
          <span className="text-on-surface font-medium">trilobite</span>
          <span className="text-[11px] text-secondary bg-secondary/10 px-1 py-0.5 rounded border border-secondary/30 font-bold">
            main
          </span>
        </div>
        <VaultSwitcher placement="up" />
      </div>
    </aside>
  );
}
