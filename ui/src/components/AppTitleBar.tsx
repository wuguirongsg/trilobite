import { useEffect, useRef, useState } from "react";
import {
  ArrowLeft,
  ArrowRight,
  ChevronDown,
  Cloud,
  CloudOff,
  CloudUpload,
  Cpu,
  Loader2,
  Minus,
  PanelLeft,
  PanelLeftClose,
  Search,
  Settings,
  Sparkles,
  Square,
  Timer,
  X,
} from "lucide-react";
import { getWindowMenu, type AppMenuAction, type AppMenuSection } from "../appMenu";
import { useT } from "../i18n";
import { useFileStore } from "../stores/fileStore";
import { useUiStore, type AppView } from "../stores/uiStore";
import { detectPlatformKind, type PlatformKind } from "../utils/platform";
import { api, type ActiveLlm, type ConversationLlmOverride, type LlmCatalogEntry } from "../lib/tauri";
import { formatCpuPct, formatLatencyMs, useStatusTelemetryStore } from "../stores/statusTelemetryStore";
import { useAgentStore } from "../stores/agentStore";
import { getConvIndexSync, refreshConvIndex } from "./agent/convStorage";
import SelfEvolutionIndicator, { selectSelfEvolutionPhase } from "./SelfEvolutionIndicator";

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
  if (view === "git") return t("nav.git");
  return t("nav.settings");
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
    setSettingsTab,
    sidebarPinned,
    toggleSidebarPinned,
    gitStatus,
    hasRemote,
    syncing,
    syncGit,
    openCommitDialog,
    openSearchPanel,
    toggleAgentPanel,
    goBack,
    goForward,
    canGoBack,
    canGoForward,
  } = useUiStore();
  const currentFilePath = useFileStore((s) => s.current?.relativePath);
  const [activeLlm, setActiveLlm] = useState<ActiveLlm | null>(null);
  const [llmCatalog, setLlmCatalog] = useState<LlmCatalogEntry[]>([]);
  const [llmMenuOpen, setLlmMenuOpen] = useState(false);
  const [convLlm, setConvLlm] = useState<ConversationLlmOverride | null>(null);
  const telemetry = useStatusTelemetryStore((s) => s.snapshot);
  const selfEvolutionPhase = useAgentStore(selectSelfEvolutionPhase);
  const selectedConversationId = useAgentStore((s) => s.selectedConversationId);
  const llmMenuRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    void api.getActiveLlm().then(setActiveLlm).catch(() => {});
  }, []);

  // 对话级模型目录（下拉数据源）：打开时刷新一次。
  useEffect(() => {
    if (!llmMenuOpen) return;
    void api.getLlmCatalog().then(setLlmCatalog).catch(() => setLlmCatalog([]));
  }, [llmMenuOpen]);

  // 当前对话的模型绑定：随选择对话与索引变更刷新（同步读取本地索引缓存）。
  useEffect(() => {
    const sync = () => {
      const meta = getConvIndexSync().find((c) => c.id === selectedConversationId);
      setConvLlm(meta?.llmOverride ?? null);
    };
    sync();
    void refreshConvIndex();
    window.addEventListener("tlb:conv-index-changed", sync);
    return () => window.removeEventListener("tlb:conv-index-changed", sync);
  }, [selectedConversationId]);

  useEffect(() => {
    if (!llmMenuOpen) return;
    const onDown = (e: PointerEvent) => {
      if (!llmMenuRef.current?.contains(e.target as Node)) setLlmMenuOpen(false);
    };
    window.addEventListener("pointerdown", onDown);
    return () => window.removeEventListener("pointerdown", onDown);
  }, [llmMenuOpen]);

  // 该对话生效的模型展示值：绑定优先，其次全局默认。
  const effectiveModel = convLlm?.model || activeLlm?.model || null;

  async function selectConversationLlm(entry: LlmCatalogEntry, model: string) {
    const id = selectedConversationId;
    if (!id) return;
    const override: ConversationLlmOverride = {
      provider: entry.provider,
      model,
      baseUrl: entry.profile?.base_url,
      reasoningEffort: entry.profile?.reasoning_effort,
      maxOutputTokens: entry.profile?.max_output_tokens,
      temperature: entry.profile?.temperature,
      contextWindowTokens: entry.profile?.context_window_tokens,
      updatedAt: Date.now(),
    };
    setConvLlm(override);
    setLlmMenuOpen(false);
    await api.setConvLlm(id, override).catch((e) => console.error("set_conv_llm failed:", e));
    void refreshConvIndex();
  }

  async function clearConversationLlm() {
    const id = selectedConversationId;
    if (!id) return;
    setConvLlm(null);
    setLlmMenuOpen(false);
    await api.setConvLlm(id, null).catch((e) => console.error("set_conv_llm failed:", e));
    void refreshConvIndex();
  }

  const openWorkspaceHome = () => {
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
    if (action === "open-workspace") openWorkspaceHome();
    else if (action === "open-gallery") setView("gallery");
    else if (action === "open-projects") setView("projects");
    else if (action === "open-agent") setView("agent");
    else if (action === "open-companion") {
      void import("@tauri-apps/api/core")
        .then(({ invoke }) => invoke("show_companion_control_window"))
        .catch((e) => console.error("show_companion_control_window failed:", e));
    }
    else if (action === "open-git") setView("git");
    else if (action === "open-settings") setView("settings");
    else if (action === "open-settings-about") {
      setSettingsTab("about");
      setView("settings");
    }
    else if (action === "search") openSearchPanel();
    else if (action === "toggle-agent-panel") toggleAgentPanel();
    else if (action === "minimize-window") void withCurrentWindow("minimize");
    else if (action === "toggle-maximize-window") void withCurrentWindow("toggleMaximize");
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
          title={sidebarPinned ? "收起侧栏面板" : "展开侧栏面板"}
          aria-label={sidebarPinned ? "收起侧栏面板" : "展开侧栏面板"}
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
        {selfEvolutionPhase ? (
          <SelfEvolutionIndicator label={t(`topbar.self_evolution_${selfEvolutionPhase}`)} />
        ) : view === "workspace" ? (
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
          <span className="app-titlebar-context">{viewLabel(view, t)}</span>
        )}
      </div>

      <div className="app-titlebar-actions">
        <div className="relative" ref={llmMenuRef}>
          <button
            type="button"
            className="flex items-center gap-1.5 px-2 py-1 bg-surface-container rounded-md border border-outline-variant/30 text-xs font-mono hover:border-primary/40 transition shadow-sm"
            onClick={() => setLlmMenuOpen((v) => !v)}
            title={t("topbar.llm_title")}
            aria-haspopup="menu"
            aria-expanded={llmMenuOpen}
          >
            <Sparkles size={13} className="text-primary shrink-0" />
            <span className="text-primary font-medium text-[11px] truncate max-w-[140px]">
              {effectiveModel || t("topbar.llm_unknown")}
            </span>
            {convLlm && (
              <span className="text-[9px] px-1 rounded bg-secondary/15 text-secondary border border-secondary/30">
                conv
              </span>
            )}
            <ChevronDown size={12} className="text-on-surface-variant/70 shrink-0" />
          </button>

          {llmMenuOpen && (
            <div
              role="menu"
              className="absolute right-0 top-full mt-1.5 z-50 min-w-[240px] max-h-[380px] overflow-y-auto rounded-md border border-outline-variant/40 bg-surface-container shadow-lg py-1"
            >
              <div className="px-2.5 py-1.5 text-[10px] uppercase tracking-wide text-on-surface-variant/60">
                {selectedConversationId ? t("topbar.llm_conv_scope") : t("topbar.llm_no_conv")}
              </div>
              {llmCatalog.length === 0 && (
                <div className="px-2.5 py-2 text-[11px] text-on-surface-variant/60">—</div>
              )}
              {llmCatalog.map((entry) => {
                const disabled = !entry.isLocal && !entry.apiKeyConfigured;
                const models = entry.models.length
                  ? entry.models
                  : entry.profile?.model
                    ? [entry.profile.model]
                    : [];
                return (
                  <div key={entry.provider} className="py-0.5">
                    <div className="px-2.5 py-0.5 text-[10px] font-mono text-on-surface-variant/70 flex items-center gap-1.5">
                      <span>{entry.provider}</span>
                      {disabled && (
                        <span className="text-[9px] text-error/80">{t("topbar.llm_no_key")}</span>
                      )}
                    </div>
                    {models.map((model) => {
                      const selected =
                        convLlm?.provider === entry.provider && convLlm?.model === model;
                      return (
                        <button
                          key={`${entry.provider}:${model}`}
                          type="button"
                          role="menuitemradio"
                          aria-checked={selected}
                          disabled={disabled}
                          className={`w-full text-left px-4 py-1.5 text-[11px] font-mono transition ${
                            disabled
                              ? "text-on-surface-variant/30 cursor-not-allowed"
                              : selected
                                ? "text-primary bg-primary/10"
                                : "text-on-surface hover:bg-surface-container-high"
                          }`}
                          onClick={() => !disabled && void selectConversationLlm(entry, model)}
                        >
                          {selected ? "✓ " : ""}
                          {model}
                        </button>
                      );
                    })}
                  </div>
                );
              })}
              {convLlm && (
                <button
                  type="button"
                  className="w-full text-left px-2.5 py-1.5 mt-1 text-[11px] font-mono text-on-surface-variant hover:bg-surface-container-high border-t border-outline-variant/30"
                  onClick={() => void clearConversationLlm()}
                >
                  {t("topbar.llm_clear")}
                </button>
              )}
            </div>
          )}
        </div>
        <div className="hidden xl:flex items-center gap-2.5 text-[11px] font-mono text-on-surface-variant/70">
          <span className="flex items-center gap-1" title={t("statusbar.latency")}>
            <Timer size={12} className="shrink-0" />
            <span className="text-on-surface">{formatLatencyMs(telemetry?.latency_ms)}</span>
          </span>
          <span className="flex items-center gap-1" title={t("statusbar.sidecar_cpu")}>
            <Cpu size={12} className="shrink-0" />
            <span className="text-on-surface">{formatCpuPct(telemetry?.sidecar_cpu_pct)}</span>
          </span>
        </div>

        <div className="flex items-center gap-0.5 border-l border-outline-variant/30 pl-2">
          <button className="app-titlebar-icon-btn" title={t("topbar.search")} onClick={openSearchPanel}>
            <Search size={15} />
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
