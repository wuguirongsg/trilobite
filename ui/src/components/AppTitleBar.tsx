import { AgentMascotIcon } from "./AgentMascotIcon";
import { useCompanionActivity } from "./companion/useCompanionActivity";
import { useEffect, useRef, useState } from "react";
import {
  ArrowLeft,
  ArrowRight,
  Boxes,
  Cpu,
  Globe,
  Inbox,
  LoaderCircle,
  Minus,
  PanelLeft,
  PanelLeftClose,
  Search,
  Square,
  SquareTerminal,
  Timer,
  X,
} from "lucide-react";
import { getWindowMenu, type AppMenuAction, type AppMenuSection } from "../appMenu";
import { browserClient } from "./browser/browserClient";
import { openTerminalWorkspace } from "../lib/terminalWorkspace";
import { inboxOverview } from "./inbox/inboxClient";
import { useLocale, useT } from "../i18n";
import { useFileStore } from "../stores/fileStore";
import { useUiStore, type AppView } from "../stores/uiStore";
import { detectPlatformKind, type PlatformKind } from "../utils/platform";
import { formatCpuPct, formatLatencyMs, useStatusTelemetryStore } from "../stores/statusTelemetryStore";
import { useAgentStore } from "../stores/agentStore";
import { APP_BADGE_LABEL, APP_NAME } from "../lib/branding";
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
  if (view === "inbox") return t("nav.inbox");
  return t("nav.settings");
}

export default function AppTitleBar() {
  const t = useT();
  const locale = useLocale();
  const [platform] = useState<PlatformKind>(() => detectPlatformKind());
  const [openMenu, setOpenMenu] = useState<string | null>(null);
  const rootRef = useRef<HTMLDivElement | null>(null);
  // 「应用」下拉面板：打开独立的协作浏览器和终端窗口。
  const [appsOpen, setAppsOpen] = useState(false);
  const [appError, setAppError] = useState("");
  const [openingApp, setOpeningApp] = useState<"browser" | "terminal" | null>(null);
  const appsRef = useRef<HTMLDivElement | null>(null);
  const appsButtonRef = useRef<HTMLButtonElement | null>(null);
  // 「伙伴智能体」入口（REQ-VOICE-FD-2）：改为右键/菜单触发，避免误触直接开窗。
  const [companionOpen, setCompanionOpen] = useState(false);
  const companionRef = useRef<HTMLDivElement | null>(null);
  const companionActive = useCompanionActivity();
  const companionLabel = `${t("menu.companion")} · ${t(companionActive ? "agent.processing" : "statusbar.idle")}`;
  const menu = getWindowMenu(platform, t);
  const showWindowControls = platform !== "macos";

  const {
    view,
    setView,
    setSettingsTab,
    sidebarPinned,
    toggleSidebarPinned,
    openSearchPanel,
    toggleAgentPanel,
    goBack,
    goForward,
    canGoBack,
    canGoForward,
  } = useUiStore();
  const currentFilePath = useFileStore((s) => s.current?.relativePath);
  const telemetry = useStatusTelemetryStore((s) => s.snapshot);
  const selfEvolutionPhase = useAgentStore(selectSelfEvolutionPhase);

  // 待办角标：只统计 action 类（不处理事情就停在那的），info 不催人。
  const [inboxBadge, setInboxBadge] = useState(0);

  useEffect(() => {
    let alive = true;
    const refresh = () => {
      void inboxOverview("open", "", 1)
        .then((res) => {
          if (alive) setInboxBadge(res.counts?.badge ?? 0);
        })
        .catch(() => {});
    };
    refresh();
    // 角标只决定「要不要点进去看」，60 秒一次足够，不必高频轮询。
    const timer = window.setInterval(refresh, 60_000);
    return () => {
      alive = false;
      window.clearInterval(timer);
    };
  }, [view]);

  const openWorkspaceHome = () => {
    setView("workspace");
  };

  useEffect(() => {
    const handlePointerDown = (event: PointerEvent) => {
      if (!rootRef.current?.contains(event.target as Node)) setOpenMenu(null);
    };
    window.addEventListener("pointerdown", handlePointerDown);
    return () => window.removeEventListener("pointerdown", handlePointerDown);
  }, []);

  useEffect(() => {
    if (!appsOpen) return;
    const onPointerDown = (event: PointerEvent) => {
      if (!appsRef.current?.contains(event.target as Node)) setAppsOpen(false);
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setAppsOpen(false);
        appsButtonRef.current?.focus();
      }
    };
    const focusFrame = requestAnimationFrame(() => appsRef.current?.querySelector<HTMLButtonElement>("[role='menuitem']")?.focus());
    window.addEventListener("pointerdown", onPointerDown);
    window.addEventListener("keydown", onKeyDown);
    return () => {
      window.removeEventListener("pointerdown", onPointerDown);
      window.removeEventListener("keydown", onKeyDown);
      cancelAnimationFrame(focusFrame);
    };
  }, [appsOpen]);

  useEffect(() => {
    if (!companionOpen) return;
    const onPointerDown = (event: PointerEvent) => {
      if (!companionRef.current?.contains(event.target as Node)) setCompanionOpen(false);
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") setCompanionOpen(false);
    };
    window.addEventListener("pointerdown", onPointerDown);
    window.addEventListener("keydown", onKeyDown);
    return () => {
      window.removeEventListener("pointerdown", onPointerDown);
      window.removeEventListener("keydown", onKeyDown);
    };
  }, [companionOpen]);

  const openHostBrowser = () => {
    if (openingApp) return;
    setAppError("");
    setOpeningApp("browser");
    browserClient
      .open(locale)
      .then((outcome) => {
        if (outcome.backend === "webkit-fallback") {
          // Keep the menu open: the fallback window looks like the old
          // prototype, so the visible reason must stay on screen.
          setAppError(t("topbar.tbrowser_fallback"));
          return;
        }
        setAppsOpen(false);
      })
      .catch((reason) => setAppError(String(reason)))
      .finally(() => setOpeningApp(null));
  };

  const openHostTerminal = () => {
    if (openingApp) return;
    setAppError("");
    setOpeningApp("terminal");
    void openTerminalWorkspace()
      .then(() => setAppsOpen(false))
      .catch((reason) => {
        setAppError(String(reason));
        setAppsOpen(true);
      })
      .finally(() => setOpeningApp(null));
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
          title={sidebarPinned ? t("topbar.sidebar_collapse") : t("topbar.sidebar_expand")}
          aria-label={sidebarPinned ? t("topbar.sidebar_collapse") : t("topbar.sidebar_expand")}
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
            {APP_NAME}
            <span className="text-primary text-[10px] ml-1.5 px-1.5 py-0.2 rounded bg-primary/10 border border-primary/30 font-mono font-semibold">
              {APP_BADGE_LABEL}
            </span>
          </span>
        </button>

        <div className="flex items-center gap-0.5 mx-1 app-titlebar-nav-buttons">
          <button
            type="button"
            className="app-titlebar-icon-btn nav-back"
            disabled={!canGoBack()}
            onClick={goBack}
            title={t("topbar.back")}
            aria-label={t("topbar.back")}
          >
            <ArrowLeft size={14} />
          </button>
          <button
            type="button"
            className="app-titlebar-icon-btn nav-forward"
            disabled={!canGoForward()}
            onClick={goForward}
            title={t("topbar.forward")}
            aria-label={t("topbar.forward")}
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
            <span className="ml-2.5 text-[10px] px-1.5 py-0.5 rounded bg-secondary/10 text-secondary border border-secondary/30 font-medium tracking-tight">
              AUTONOMOUS
            </span>
          </div>
        ) : (
          <span className="app-titlebar-context">{viewLabel(view, t)}</span>
        )}
      </div>

      <div className="app-titlebar-actions">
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
          <div ref={appsRef} className="relative">
            <button
              ref={appsButtonRef}
              className="app-titlebar-icon-btn"
              title={t("topbar.apps")}
              aria-label={t("topbar.apps")}
              aria-haspopup="menu"
              aria-expanded={appsOpen}
              onClick={() => {
                setAppError("");
                setAppsOpen((value) => !value);
              }}
            >
              <Boxes size={15} />
            </button>
            {appsOpen && (
              <div
                role="menu"
                aria-label={t("topbar.apps")}
                className="app-launcher absolute right-0 top-full z-50 mt-2 w-72 max-w-[calc(100vw-24px)] rounded-2xl border border-outline-variant/25 bg-surface-container-lowest p-3 text-left shadow-xl"
                onKeyDown={(event) => {
                  const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[event.key];
                  if (step === undefined && event.key !== "Home" && event.key !== "End") return;
                  event.preventDefault();
                  const items = Array.from(event.currentTarget.querySelectorAll<HTMLButtonElement>("[role='menuitem']:not(:disabled)"));
                  if (!items.length) return;
                  const current = items.indexOf(document.activeElement as HTMLButtonElement);
                  const next = event.key === "Home" ? 0 : event.key === "End" ? items.length - 1 : (Math.max(0, current) + (step ?? 0) + items.length) % items.length;
                  items[next]?.focus();
                }}
              >
                <div className="px-1 pb-3 pt-0.5 text-xs font-semibold text-on-surface">{t("topbar.apps")}</div>
                <div className="grid grid-cols-2 gap-2">
                  <button
                    type="button"
                    role="menuitem"
                    onClick={openHostBrowser}
                    disabled={openingApp !== null}
                    aria-busy={openingApp === "browser"}
                    className="app-launcher-tile group flex min-h-28 flex-col items-center justify-center gap-2.5 rounded-xl bg-surface-container-low px-2 py-3 text-center text-xs font-medium leading-5 text-on-surface transition-colors hover:bg-secondary/10 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-secondary disabled:cursor-wait"
                  >
                    <span className="flex h-12 w-12 items-center justify-center rounded-xl bg-secondary/10 text-secondary transition-colors group-hover:bg-secondary/20">
                      {openingApp === "browser" ? <LoaderCircle size={25} className="animate-spin motion-reduce:animate-none" /> : <Globe size={25} strokeWidth={1.6} />}
                    </span>
                    <span>{t("topbar.browser")}</span>
                  </button>
                  <button
                    type="button"
                    role="menuitem"
                    onClick={openHostTerminal}
                    disabled={openingApp !== null}
                    aria-busy={openingApp === "terminal"}
                    className="app-launcher-tile group flex min-h-28 flex-col items-center justify-center gap-2.5 rounded-xl bg-surface-container-low px-2 py-3 text-center text-xs font-medium leading-5 text-on-surface transition-colors hover:bg-primary/10 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary disabled:cursor-wait"
                  >
                    <span className="flex h-12 w-12 items-center justify-center rounded-xl bg-primary/10 text-primary transition-colors group-hover:bg-primary/20">
                      {openingApp === "terminal" ? <LoaderCircle size={25} className="animate-spin motion-reduce:animate-none" /> : <SquareTerminal size={25} strokeWidth={1.6} />}
                    </span>
                    <span>{t("topbar.terminal")}</span>
                  </button>
                </div>
                {appError && (
                  <p role="alert" className="px-2.5 pt-1 text-2xs text-error">{appError}</p>
                )}
              </div>
            )}
          </div>
          <button
            className="app-titlebar-icon-btn relative"
            title={inboxBadge > 0 ? t("inbox.badge_title", { n: inboxBadge }) : t("nav.inbox")}
            aria-label={t("nav.inbox")}
            aria-current={view === "inbox" ? "page" : undefined}
            onClick={() => void setView("inbox")}
          >
            <Inbox size={15} />
            {inboxBadge > 0 && (
              <span className="absolute -right-0.5 -top-0.5 flex h-3.5 min-w-3.5 items-center justify-center rounded-full bg-primary px-0.5 text-[9px] font-bold leading-none text-on-primary">
                {inboxBadge > 9 ? "9+" : inboxBadge}
              </span>
            )}
          </button>
          <button className="app-titlebar-icon-btn" title={t("topbar.search")} onClick={openSearchPanel}>
            <Search size={15} />
          </button>
          <div ref={companionRef} className="relative">
            <button
              className="app-titlebar-icon-btn"
              title={companionLabel}
              aria-label={companionLabel}
              aria-haspopup="menu"
              aria-expanded={companionOpen}
              onClick={() => setCompanionOpen((value) => !value)}
              onContextMenu={(event) => {
                event.preventDefault();
                setCompanionOpen(true);
              }}
              onKeyDown={(event) => {
                if (event.key === "ContextMenu" || (event.shiftKey && event.key === "F10")) {
                  event.preventDefault();
                  setCompanionOpen(true);
                }
              }}
            >
              <AgentMascotIcon
                variant="companion"
                size={24}
                active={companionActive}
                className="titlebar-companion-mascot"
              />
            </button>
            {companionOpen && (
              <div
                role="menu"
                aria-label={t("menu.companion")}
                className="absolute right-0 top-full z-50 mt-1.5 w-56 rounded-lg border border-outline-variant/30 bg-surface-container-lowest p-1.5 text-left shadow-lg"
              >
                <div className="px-2.5 pb-1 pt-0.5 text-2xs font-medium text-on-surface-variant">
                  {t("menu.companion")}
                </div>
                <button
                  type="button"
                  role="menuitem"
                  onClick={() => {
                    setCompanionOpen(false);
                    runAction("open-companion");
                  }}
                  className="flex w-full items-center gap-2 rounded-md px-2.5 py-1.5 text-xs text-on-surface hover:bg-surface-container"
                >
                  <AgentMascotIcon variant="companion" size={20} />
                  <span>{t("menu.companion")}</span>
                </button>
              </div>
            )}
          </div>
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
