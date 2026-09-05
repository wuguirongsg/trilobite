import { useEffect, useRef, useState } from "react";
import {
  ArrowLeft,
  ArrowRight,
  Cloud,
  CloudOff,
  CloudUpload,
  Globe,
  Loader2,
  Minus,
  PanelLeft,
  PanelLeftClose,
  PenLine,
  Plus,
  Search,
  Settings,
  Square,
  X,
} from "lucide-react";
import { getWindowMenu, type AppMenuAction, type AppMenuSection } from "../appMenu";
import { useT } from "../i18n";
import { useNoteStore } from "../stores/noteStore";
import { useFileStore } from "../stores/fileStore";
import { useUiStore, type AppView } from "../stores/uiStore";
import { detectPlatformKind, type PlatformKind } from "../utils/platform";
import { api, type ActiveLlm } from "../lib/tauri";

async function withCurrentWindow(action: "minimize" | "toggleMaximize" | "close" | "startDragging" | "hide") {
  try {
    const { getCurrentWindow } = await import("@tauri-apps/api/window");
    const appWindow = getCurrentWindow();
    if (action === "minimize") await appWindow.minimize();
    if (action === "toggleMaximize") await appWindow.toggleMaximize();
    if (action === "close") await appWindow.close();
    if (action === "startDragging") await appWindow.startDragging();
    if (action === "hide") await appWindow.hide();
  } catch (error) {
    console.warn(`Window control failed: ${action}`, error);
  }
}

function viewLabel(view: AppView, t: ReturnType<typeof useT>) {
  if (view === "workspace") return t("nav.workspace");
  if (view === "gallery") return t("nav.gallery");
  if (view === "projects") return t("nav.projects");
  if (view === "agent") return t("nav.agent");
  if (view === "capture") return t("nav.capture");
  if (view === "git") return t("nav.git");
  return t("nav.settings");
}

function NoteTitleTabs({
  label,
}: {
  label: string;
}) {
  const {
    noteTabs,
    activeNoteTabId,
    openNote,
    closeNoteTab,
    newNote,
  } = useNoteStore();
  const { setView } = useUiStore();

  if (noteTabs.length === 0) {
    return <span className="app-titlebar-context">{label}</span>;
  }

  return (
    <div className="app-titlebar-tabs" role="tablist" aria-label="打开的笔记">
      <div className="app-titlebar-tabs-scroll">
        {noteTabs.map((tab) => {
          const active = tab.id === activeNoteTabId;
          return (
            <div
              key={tab.id}
              className={`app-titlebar-tab${active ? " active" : ""}`}
              role="tab"
              aria-selected={active}
            >
              <button
                type="button"
                className="app-titlebar-tab-main"
                title={tab.title || "无标题"}
                onClick={() => {
                  setView("workspace");
                  if (tab.noteId) void openNote(tab.noteId);
                }}
              >
                {tab.noteType === "handwriting" && <PenLine size={12} className="app-titlebar-tab-icon" />}
                <span className="app-titlebar-tab-title">{tab.title || "无标题"}</span>
              </button>
              <button
                type="button"
                className="app-titlebar-tab-close"
                aria-label={`关闭 ${tab.title || "无标题"}`}
                title="关闭标签"
                onClick={(event) => {
                  event.stopPropagation();
                  closeNoteTab(tab.id);
                }}
              >
                <X size={12} />
              </button>
            </div>
          );
        })}
      </div>
      <button
        type="button"
        className="app-titlebar-tab-new"
        title="新建笔记"
        aria-label="新建笔记"
        onClick={() => {
          newNote();
          setView("workspace");
        }}
      >
        <Plus size={16} />
      </button>
    </div>
  );
}

export default function AppTitleBar() {
  const t = useT();
  const [platform] = useState<PlatformKind>(() => detectPlatformKind());
  const [openMenu, setOpenMenu] = useState<string | null>(null);
  const rootRef = useRef<HTMLDivElement | null>(null);
  const menu = getWindowMenu(platform, t);
  const showWindowControls = platform !== "macos";

  const {
    view,
    setView,
    sidebarPinned,
    toggleSidebarPinned,
    gitStatus,
    hasRemote,
    syncing,
    syncGit,
    openCommitDialog,
    openSearchPanel,
    toggleAgentPanel,
    toggleRightPanel,
    goBack,
    goForward,
    canGoBack,
    canGoForward,
  } = useUiStore();
  const { newNote, showWorkspaceHome } = useNoteStore();
  const currentFilePath = useFileStore((s) => s.current?.relativePath);
  const [activeLlm, setActiveLlm] = useState<ActiveLlm | null>(null);

  useEffect(() => {
    void api.getActiveLlm().then(setActiveLlm).catch(() => {});
  }, []);

  const openWorkspaceHome = () => {
    showWorkspaceHome();
    setView("workspace");
  };

  const pendingCount = gitStatus
    ? gitStatus.staged + gitStatus.modified + gitStatus.untracked
    : 0;
  const synced = hasRemote && gitStatus !== null && pendingCount === 0 && gitStatus.ahead === 0;
  const syncTitle = !hasRemote
    ? t("topbar.sync_no_remote")
    : gitStatus === null
      ? t("topbar.sync_reading")
      : pendingCount > 0
        ? t("topbar.sync_pending_commit", { n: pendingCount })
        : gitStatus.ahead > 0
          ? t("topbar.sync_pending_push", { n: gitStatus.ahead })
          : t("topbar.sync_local_clean");

  useEffect(() => {
    const handlePointerDown = (event: PointerEvent) => {
      if (!rootRef.current?.contains(event.target as Node)) setOpenMenu(null);
    };
    window.addEventListener("pointerdown", handlePointerDown);
    return () => window.removeEventListener("pointerdown", handlePointerDown);
  }, []);

  const handleCloudClick = async () => {
    if (!hasRemote) {
      const url = new URL(window.location.href);
      url.searchParams.set("tab", "git");
      window.history.replaceState({}, "", url);
      setView("settings");
      return;
    }
    if (pendingCount > 0) {
      openCommitDialog();
      return;
    }
    if (!syncing) await syncGit().catch((e) => console.error("gitSync failed:", e));
  };

  const runAction = (action: AppMenuAction) => {
    setOpenMenu(null);
    if (action === "new-note") {
      newNote();
      setView("workspace");
    } else if (action === "new-folder") {
      window.dispatchEvent(new CustomEvent("inknote:new-folder-root"));
    } else if (action === "open-workspace") openWorkspaceHome();
    else if (action === "open-gallery") setView("gallery");
    else if (action === "open-agent") setView("agent");
    else if (action === "open-capture") setView("capture");
    else if (action === "quick-capture") {
      void import("@tauri-apps/api/core")
        .then(({ invoke }) => invoke("show_quick_capture_window"))
        .catch((e) => console.error("show_quick_capture_window failed:", e));
    }
    else if (action === "open-git") setView("git");
    else if (action === "open-settings") setView("settings");
    else if (action === "search") openSearchPanel();
    else if (action === "find-in-page") window.dispatchEvent(new CustomEvent("inknote:find-in-page"));
    else if (action === "toggle-right-panel") toggleRightPanel();
    else if (action === "toggle-agent-panel") toggleAgentPanel();
    else if (action === "commit") openCommitDialog();
    else if (action === "sync") void handleCloudClick();
    else if (action === "hide-window") void withCurrentWindow("hide");
    else if (action === "quit") void withCurrentWindow("close");
  };

  const handleMouseDown = (e: React.MouseEvent) => {
    const target = e.target as Element;
    if (target.closest("button, input, a, [role='button']")) return;
    void withCurrentWindow("startDragging");
  };

  const handleDoubleClick = (e: React.MouseEvent) => {
    const target = e.target as Element;
    if (target.closest("button, input, a, [role='button']")) return;
    void withCurrentWindow("toggleMaximize");
  };

  return (
    <div
      ref={rootRef}
      className={`app-titlebar app-titlebar-${platform}`}
      onMouseDown={handleMouseDown}
      onDoubleClick={handleDoubleClick}
    >
      <div className="app-titlebar-left">
        <button
          className="app-titlebar-icon-btn app-titlebar-sidebar-toggle"
          title={sidebarPinned ? "收起侧边栏" : "展开侧边栏"}
          aria-label={sidebarPinned ? "收起侧边栏" : "展开侧边栏"}
          onClick={toggleSidebarPinned}
        >
          {sidebarPinned ? <PanelLeftClose size={16} /> : <PanelLeft size={16} />}
        </button>

        <button
          className="app-titlebar-brand group"
          title={t("nav.workspace")}
          aria-label={t("nav.workspace")}
          onClick={openWorkspaceHome}
        >
          <div className="w-5 h-5 flex items-center justify-center relative flex-shrink-0">
            <svg
              className="w-4.5 h-4.5 drop-shadow-[0_0_5px_rgba(0,255,157,0.8)]"
              fill="none"
              viewBox="0 0 48 48"
              xmlns="http://www.w3.org/2000/svg"
            >
              <defs>
                <linearGradient id="cyberGrad" x1="0%" x2="100%" y1="0%" y2="100%">
                  <stop offset="0%" stopColor="#00FF9D" />
                  <stop offset="100%" stopColor="#00C8FF" />
                </linearGradient>
              </defs>
              <path
                d="M24 4 C14 4 8 11 8 19 C8 24 11 28 14 31 L14 42 L18 44 L20 38 L24 42 L28 38 L30 44 L34 42 L34 31 C37 28 40 24 40 19 C40 11 34 4 24 4 Z"
                fill="rgba(0, 255, 157, 0.12)"
                stroke="url(#cyberGrad)"
                strokeLinecap="round"
                strokeLinejoin="round"
                strokeWidth="2.5"
              />
              <path d="M12 18 Q24 14 36 18" stroke="#00FF9D" strokeLinecap="round" strokeWidth="2" />
              <path d="M14 24 Q24 20 34 24" stroke="#00E5FF" strokeDasharray="3 2" strokeLinecap="round" strokeWidth="2" />
              <path d="M16 30 Q24 26 32 30" stroke="#00FF9D" strokeLinecap="round" strokeWidth="2" />
              <line stroke="#00FF9D" strokeLinecap="round" strokeWidth="2" x1="24" x2="24" y1="9" y2="36" />
              <circle cx="24" cy="14" fill="#00FF9D" r="2" />
              <circle cx="24" cy="22" fill="#00E5FF" r="1.6" />
            </svg>
          </div>
          <span className="font-display tracking-wider font-semibold text-xs text-on-surface uppercase flex items-center">
            Trilobite
            <span className="text-primary text-[10px] ml-1.5 px-1.5 py-0.2 rounded bg-primary/10 border border-primary/30 font-mono font-semibold">
              OS 0.4.2
            </span>
          </span>
        </button>

        <div className="flex items-center gap-0.5 mx-1 app-titlebar-nav-buttons">
          <button
            type="button"
            className="app-titlebar-icon-btn nav-back"
            disabled={!canGoBack()}
            onClick={goBack}
            title="后退"
            aria-label="后退"
          >
            <ArrowLeft size={14} />
          </button>
          <button
            type="button"
            className="app-titlebar-icon-btn nav-forward"
            disabled={!canGoForward()}
            onClick={goForward}
            title="前进"
            aria-label="前进"
          >
            <ArrowRight size={14} />
          </button>
        </div>

        {menu.length > 0 && (
          <nav className="app-titlebar-menu" aria-label={t("menu.aria")}>
            {menu.map((section: AppMenuSection) => (
              <div key={section.label} className="app-titlebar-menu-root">
                <button
                  className={`app-titlebar-menu-btn${openMenu === section.label ? " active" : ""}`}
                  onClick={() => setOpenMenu((value) => value === section.label ? null : section.label)}
                >
                  {section.label}
                </button>
                {openMenu === section.label && (
                  <div className="app-titlebar-menu-popover">
                    {section.items.map((item) => (
                      <button
                        key={`${section.label}-${item.label}`}
                        className="app-titlebar-menu-item"
                        disabled={!item.action}
                        onClick={() => item.action && runAction(item.action)}
                      >
                        <span>{item.label}</span>
                        {item.shortcut && <kbd>{item.shortcut}</kbd>}
                      </button>
                    ))}
                  </div>
                )}
              </div>
            ))}
          </nav>
        )}
      </div>

      <div className="app-titlebar-center">
        {view === "workspace" ? (
          <div className="flex items-center bg-surface-container-low/90 px-3.5 py-1 rounded-md border border-outline-variant/30 shadow-sm font-mono text-xs">
            <span className="w-2 h-2 rounded-full bg-primary animate-cyber-pulse mr-2 shadow-[0_0_6px_var(--ink-primary)]"></span>
            <span className="text-on-surface-variant/70 text-[11px]">WORKSPACE //</span>
            <span className="text-on-surface font-medium ml-1.5 truncate max-w-[200px]">
              {currentFilePath ? currentFilePath.split("/").pop() : "AGENTS.md"}
            </span>
            <span className="ml-2.5 text-[9px] px-1.5 py-0.5 rounded bg-secondary/10 text-secondary border border-secondary/30 font-medium tracking-tight">
              AUTONOMOUS
            </span>
          </div>
        ) : (
          <NoteTitleTabs label={viewLabel(view, t)} />
        )}
      </div>

      <div className="app-titlebar-actions">
        {/* Neural Sidecar Engine Pill */}
        <div
          className="flex items-center space-x-2 px-2.5 py-1 bg-surface-container rounded-md border border-outline-variant/30 text-xs font-mono cursor-pointer hover:border-primary/40 transition shadow-sm"
          onClick={() => setView("agent")}
          title="点击打开智能体监控"
        >
          <span className="w-1.5 h-1.5 rounded-full bg-primary animate-ping inline-block"></span>
          <span className="text-on-surface-variant/70 text-[11px]">LLM:</span>
          <span className="text-primary font-medium text-[11px] flex items-center gap-1 truncate max-w-[130px]">
            {activeLlm?.model || "deepseek-v4-flash"}
            <span className="w-1.5 h-1.5 rounded-full bg-secondary"></span>
          </span>
        </div>

        {/* System Telemetry Metrics */}
        <div className="hidden xl:flex items-center space-x-3 text-[11px] text-on-surface-variant/60 border-l border-outline-variant/30 pl-3 font-mono">
          <div className="flex items-center space-x-1">
            <span className="text-secondary font-semibold">4ms</span>
            <span>LATENCY</span>
          </div>
          <div className="flex items-center space-x-1">
            <span className="text-tertiary font-semibold">12.4%</span>
            <span>SIDECAR</span>
          </div>
        </div>

        <div className="flex items-center gap-0.5 border-l border-outline-variant/30 pl-2">
          <button className="app-titlebar-icon-btn" title={t("topbar.search")} onClick={openSearchPanel}>
            <Search size={15} />
          </button>
          <button className="app-titlebar-icon-btn" title={t("topbar.capture_btn")} onClick={() => setView("capture")}>
            <Globe size={15} />
          </button>
          <button className="app-titlebar-icon-btn" title={t("topbar.settings_btn")} onClick={() => setView("settings")}>
            <Settings size={15} />
          </button>
          <button
            className={`app-titlebar-icon-btn${synced ? " synced" : ""}`}
            title={syncTitle}
            disabled={syncing}
            onClick={handleCloudClick}
          >
            {syncing
              ? <Loader2 size={15} className="animate-spin" />
              : !hasRemote
                ? <CloudOff size={15} />
              : synced
                  ? <Cloud size={15} />
                  : <CloudUpload size={15} />}
          </button>
        </div>
      </div>

      {showWindowControls && (
        <div className="app-window-controls">
          <button aria-label="Minimize" onClick={() => void withCurrentWindow("minimize")}><Minus size={12} /></button>
          <button aria-label="Maximize" onClick={() => void withCurrentWindow("toggleMaximize")}><Square size={10} /></button>
          <button aria-label="Close" className="close" onClick={() => void withCurrentWindow("close")}><X size={13} /></button>
        </div>
      )}

    </div>
  );
}
