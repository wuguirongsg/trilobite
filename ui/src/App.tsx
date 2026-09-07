import { Component, type ReactNode, useCallback, useEffect, useRef, useState } from "react";
import { listen } from "@tauri-apps/api/event";
import type { AppMenuAction } from "./appMenu";
import { useNoteStore } from "./stores/noteStore";
import { migrateFromLocalStorage, refreshConvIndex } from "./components/agent/convStorage";
import { routeAppLink } from "./lib/noteLinkRouting";
import { api } from "./lib/tauri";
import { parseZimReferenceHref } from "./lib/zim";
import "./App.css";
import AgentPanel from "./components/AgentPanel";
import AgentPage from "./components/AgentPage";
import { CommitDialog } from "./components/CommitDialog";
import GalleryView from "./components/GalleryView";
import GitDashboard from "./components/GitDashboard";
import ProjectsPage from "./components/ProjectsPage";
import SearchPanel from "./components/SearchPanel";
import { FileWorkspace } from "./components/workspace/FileWorkspace";
import SettingsPage from "./components/SettingsPage";
import { startAppActionBridge } from "./lib/appActions";
import AppTitleBar from "./components/AppTitleBar";
import Sidebar from "./components/Sidebar";
import TopBar from "./components/TopBar";
import { BottomStatusBar } from "./components/BottomStatusBar";
import { useUiStore } from "./stores/uiStore";
import { useT } from "./i18n";

class ErrorBoundary extends Component<
  { children: ReactNode; fallback?: ReactNode },
  { error: Error | null }
> {
  state = { error: null };
  static getDerivedStateFromError(error: Error) {
    return { error };
  }
  render() {
    if (this.state.error) {
      return (
        this.props.fallback ?? (
          <div className="flex flex-col gap-3 p-6 font-sans text-sm text-error">
            <div><strong>渲染出错：</strong>{(this.state.error as Error).message}</div>
            <button
              type="button"
              onClick={() => window.location.reload()}
              className="w-fit rounded border border-error/40 px-3 py-1 text-sm text-error/80 hover:bg-error/5"
            >
              重新加载
            </button>
          </div>
        )
      );
    }
    return this.props.children;
  }
}

type StartupPhase = "deploying" | "starting" | "ready" | "failed";

function StartupGate() {
  const t = useT();
  const [phase, setPhase] = useState<StartupPhase>("deploying");
  const [error, setError] = useState("");

  const prepare = useCallback(async () => {
    setError("");
    setPhase("deploying");
    try {
      await api.prepareBundledRuntime();
      setPhase("starting");
      await api.startBundledSidecar();
      setPhase("ready");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
      setPhase("failed");
    }
  }, []);

  useEffect(() => { void prepare(); }, [prepare]);

  if (phase === "ready") return <MainApp />;

  if (phase === "failed") {
    return (
      <div className="flex h-screen items-center justify-center bg-background p-6 font-sans text-on-surface">
        <div className="w-full max-w-lg rounded-2xl border border-outline-variant/30 bg-surface p-8 shadow-lg">
          <p className="text-xl font-semibold">{t("startup.failed_title")}</p>
          <p className="mt-3 text-sm leading-6 text-on-surface-variant">{t("startup.failed_description")}</p>
          <pre className="mt-5 max-h-40 overflow-auto rounded-lg bg-error/10 p-3 text-xs leading-5 text-error whitespace-pre-wrap">{error}</pre>
          <button type="button" onClick={() => void prepare()} className="mt-6 rounded-lg bg-primary px-4 py-2 text-sm font-medium text-on-primary hover:opacity-90">{t("startup.retry")}</button>
        </div>
      </div>
    );
  }

  const starting = phase === "starting";
  return (
    <div className="flex h-screen items-center justify-center bg-background p-6 font-sans text-on-surface">
      <div className="w-full max-w-lg rounded-2xl border border-outline-variant/30 bg-surface p-8 shadow-lg">
        <p className="text-xl font-semibold">{t("startup.preparing_title")}</p>
        <p className="mt-3 text-sm leading-6 text-on-surface-variant">{t("startup.preparing_description")}</p>
        <ol className="mt-6 space-y-3 text-sm">
          <li className="flex gap-3"><span className="text-primary">✓</span><span>{t("startup.verify_manifest")}</span></li>
          <li className="flex gap-3"><span className={starting ? "text-primary" : "text-primary"}>{starting ? "✓" : "…"}</span><span>{t("startup.deploy_runtime")}</span></li>
          <li className="flex gap-3"><span className={starting ? "text-primary" : "text-on-surface-variant"}>{starting ? "…" : "○"}</span><span>{t("startup.start_agent")}</span></li>
        </ol>
        <p className="mt-6 text-xs text-on-surface-variant">{starting ? t("startup.starting_hint") : t("startup.deploying_hint")}</p>
      </div>
    </div>
  );
}

export default function App() {
  // 开发态使用源码 sidecar，不包含发行包的签名 runtime；仅发行构建需要首启部署。
  return import.meta.env.DEV ? <MainApp /> : <StartupGate />;
}

function MainApp() {
  const { view, agentPanelOpen, refreshGitStatus, refreshRemoteStatus, setView, searchPanelOpen, openSearchPanel, closeSearchPanel } = useUiStore();

  useEffect(() => {
    refreshGitStatus();
    refreshRemoteStatus();
    const id = setInterval(refreshGitStatus, 30_000);
    // 迁移旧 localStorage 对话历史到 vault 文件系统，然后加载索引缓存
    void migrateFromLocalStorage().then(() => refreshConvIndex());
    const stopBridge = startAppActionBridge();
    return () => {
      clearInterval(id);
      stopBridge();
    };
  }, []);

  // 全局链接路由：本地笔记在应用内打开，外部链接用系统浏览器
  const handledByWindowOpen = useRef<string | null>(null);

  const routeLink = (href: string) => {
    const kbRef = parseZimReferenceHref(href);
    if (kbRef) {
      setView("workspace");
      setTimeout(() => {
        window.dispatchEvent(new CustomEvent("inknote:open-kb-reference", { detail: kbRef }));
      }, 0);
      return;
    }
    const { notes, openNote } = useNoteStore.getState();
    routeAppLink({ href, notes, openNote, setView });
  };

  // 捕获阶段拦截所有 <a> 点击：在 WKWebView 原生导航决策之前阻止默认行为。
  // WKWebView 在 macOS 上可能在 JS 冒泡阶段之前就处理 target="_blank" 导航，
  // 捕获阶段的 preventDefault 确保原生层面不触发跳转。
  useEffect(() => {
    const prevent = (e: MouseEvent) => {
      const a = (e.target as HTMLElement).closest("a");
      if (!a) return;
      const href = a.getAttribute("href");
      if (href && !href.startsWith("#")) e.preventDefault();
    };
    document.addEventListener("click", prevent, true);
    return () => document.removeEventListener("click", prevent, true);
  }, []);

  // TipTap 的 Link 扩展在 ProseMirror handleClick 中直接调用 window.open(href, "_blank")，
  // 覆盖后由 routeLink 统一路由；handledByWindowOpen ref 标记已处理的 URL，
  // 避免下方 document click handler 再次触发。
  useEffect(() => {
    const original = window.open.bind(window);
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    (window as any).open = (url?: string | URL, target?: string, features?: string): Window | null => {
      if (typeof url === "string") {
        const { notes, openNote } = useNoteStore.getState();
        if (routeAppLink({ href: url, notes, openNote, setView })) {
          handledByWindowOpen.current = url;
          return null;
        }
      }
      if (url instanceof URL) {
        const { notes, openNote } = useNoteStore.getState();
        if (routeAppLink({ href: url.toString(), notes, openNote, setView })) {
          handledByWindowOpen.current = url.toString();
          return null;
        }
      }
      if (target === "_blank" && typeof url === "string") {
        return null;
      }
      return original(url as string, target, features);
    };
    return () => { window.open = original; };
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [setView]);

  useEffect(() => {
    const handler = (e: MouseEvent) => {
      const anchor = (e.target as HTMLElement).closest("a");
      if (!anchor) return;
      const href = anchor.getAttribute("href");
      if (!href || href.startsWith("#")) return;

      // TipTap 已通过 window.open 覆盖处理了此链接（外部链接 URL 完全一致时去重）
      if (handledByWindowOpen.current && handledByWindowOpen.current.includes(href)) {
        handledByWindowOpen.current = null;
        return;
      }

      routeLink(href);
    };
    document.addEventListener("click", handler);
    return () => document.removeEventListener("click", handler);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [setView]);

  useEffect(() => {
    if (!("__TAURI_INTERNALS__" in window)) return;
    const unlisten = listen<string>("inknote:route-link", (event) => {
      routeLink(event.payload);
    });
    return () => { void unlisten.then((f) => f()); };
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [setView]);

  // Cmd+K / Ctrl+K 唤起全文搜索面板（feat-028）
  useEffect(() => {
    const handler = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key === "k") {
        e.preventDefault();
        if (searchPanelOpen) closeSearchPanel(); else openSearchPanel();
      }
    };
    document.addEventListener("keydown", handler);
    return () => document.removeEventListener("keydown", handler);
  }, [searchPanelOpen, openSearchPanel, closeSearchPanel]);

  useEffect(() => {
    if (!("__TAURI_INTERNALS__" in window)) return;

    const runMenuAction = async (action: AppMenuAction) => {
      const ui = useUiStore.getState();
      const notes = useNoteStore.getState();
      if (action === "new-note") {
        notes.newNote();
        ui.setView("workspace");
      } else if (action === "new-folder") {
        window.dispatchEvent(new CustomEvent("inknote:new-folder-root"));
      } else if (action === "open-workspace") {
        notes.showWorkspaceHome();
        ui.setView("workspace");
      } else if (action === "open-gallery") ui.setView("gallery");
      else if (action === "open-agent") ui.setView("agent");
      else if (action === "open-capture") ui.setView("capture");
      else if (action === "quick-capture") {
        const { invoke } = await import("@tauri-apps/api/core");
        await invoke("show_quick_capture_window").catch(console.error);
      }
      else if (action === "open-git") ui.setView("git");
      else if (action === "open-settings") ui.setView("settings");
      else if (action === "search") ui.openSearchPanel();
      else if (action === "find-in-page") window.dispatchEvent(new CustomEvent("inknote:find-in-page"));
      else if (action === "commit") ui.openCommitDialog();
      else if (action === "sync") {
        if (!ui.hasRemote) ui.setView("settings");
        else if (ui.gitStatus && ui.gitStatus.staged + ui.gitStatus.modified + ui.gitStatus.untracked > 0) {
          ui.openCommitDialog();
        } else {
          await ui.syncGit().catch(console.error);
        }
      } else if (action === "toggle-right-panel") ui.toggleRightPanel();
      else if (action === "toggle-agent-panel") ui.toggleAgentPanel();
    };

    let unlisten: (() => void) | undefined;
    listen<AppMenuAction>("app-menu-action", (event) => {
      void runMenuAction(event.payload);
    }).then((fn) => { unlisten = fn; }).catch(console.error);
    return () => unlisten?.();
  }, []);

  return (
    <div className="app-shell h-screen overflow-hidden bg-background text-on-surface font-sans flex flex-col">
      <ErrorBoundary>
        <AppTitleBar />
      </ErrorBoundary>

      <div className="flex flex-1 min-h-0 overflow-hidden relative">
        <ErrorBoundary>
          <Sidebar />
        </ErrorBoundary>

        <main className="flex-1 flex flex-col overflow-hidden min-w-0 relative">
          <ErrorBoundary>
            <TopBar />
          </ErrorBoundary>
          <div className="flex-1 overflow-hidden">
            <ErrorBoundary>
              {view === "workspace" ? (
                <FileWorkspace />
              ) : view === "gallery" ? (
                <GalleryView />
              ) : view === "projects" ? (
                <ProjectsPage />
              ) : view === "agent" ? (
                <AgentPanel fullPage />
              ) : view === "capture" ? (
                <AgentPage />
              ) : view === "git" ? (
                <GitDashboard />
              ) : (
                <SettingsPage />
              )}
            </ErrorBoundary>
          </div>
        </main>

        {view === "workspace" && agentPanelOpen && (
          <ErrorBoundary>
            <AgentPanel />
          </ErrorBoundary>
        )}
      </div>

      <ErrorBoundary>
        <BottomStatusBar />
      </ErrorBoundary>

      {/* 全局弹窗 */}
      <CommitDialog />
      <SearchPanel open={searchPanelOpen} onClose={closeSearchPanel} />
    </div>
  );
}
