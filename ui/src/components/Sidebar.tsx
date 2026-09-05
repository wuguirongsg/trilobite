import {
  Bot,
  Clock,
  GitCommit,
  LayoutGrid,
  Loader2,
  PenLine,
  RefreshCw,
  Rows3,
  UploadCloud,
} from "lucide-react";
import { useEffect, useState } from "react";
import { listen } from "@tauri-apps/api/event";
import { useFileStore } from "../stores/fileStore";
import { useUiStore, type AppView } from "../stores/uiStore";
import { useT, type I18nKey } from "../i18n";
import { FileTree } from "./workspace/FileTree";
import { VaultSwitcher } from "./sidebar/VaultSwitcher";

const NAV: { id: AppView; labelKey: I18nKey; icon: React.ElementType }[] = [
  { id: "workspace", labelKey: "nav.workspace", icon: PenLine },
  { id: "gallery", labelKey: "nav.gallery", icon: LayoutGrid },
  { id: "projects", labelKey: "nav.projects", icon: Rows3 },
  { id: "agent", labelKey: "nav.agent", icon: Bot },
  { id: "git", labelKey: "nav.git", icon: Clock },
];

export default function Sidebar() {
  const t = useT();
  const { view, setView, sidebarPinned } = useUiStore();
  const [sidebarHovered, setSidebarHovered] = useState(false);
  const sidebarExpanded = sidebarPinned || sidebarHovered;

  useEffect(() => {
    if (sidebarPinned) setSidebarHovered(false);
  }, [sidebarPinned]);

  useEffect(() => {
    if (sidebarPinned) return;
    const onMouseMove = (e: MouseEvent) => {
      setSidebarHovered((expanded) => {
        if (e.clientX <= 14) return true;
        if (e.clientX > 260) return false;
        return expanded;
      });
    };
    document.addEventListener("mousemove", onMouseMove);
    return () => document.removeEventListener("mousemove", onMouseMove);
  }, [sidebarPinned]);

  const {
    gitStatus,
    refreshGitStatus,
    hasRemote,
    refreshRemoteStatus,
    openCommitDialog,
    syncGit,
    syncing,
  } = useUiStore();
  const { refreshExpanded, resetVault, loadDir } = useFileStore();
  const [syncMsg, setSyncMsg] = useState<{ ok: boolean; text: string } | null>(null);

  const pendingCount = gitStatus
    ? gitStatus.staged + gitStatus.modified + gitStatus.untracked
    : 0;

  useEffect(() => {
    refreshGitStatus();
    refreshRemoteStatus();

    const onVaultChanged = () => {
      resetVault();
      void loadDir("");
    };
    window.addEventListener("inknote:vault-changed", onVaultChanged);

    let unlisten: (() => void) | undefined;
    listen("inknote:git-committed", () => { void refreshGitStatus(); })
      .then((fn) => { unlisten = fn; })
      .catch(console.error);

    return () => {
      window.removeEventListener("inknote:vault-changed", onVaultChanged);
      unlisten?.();
    };
  }, [loadDir, refreshGitStatus, refreshRemoteStatus, resetVault]);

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

  return (
    <aside
      className={`glass-pane flex flex-col bg-surface-container-low border-r border-outline-variant/20 h-full transition-transform duration-200 ease-out${
        sidebarPinned
          ? " w-[260px] flex-shrink-0"
          : " w-[260px] absolute left-0 top-0 z-[100] shadow-xl"
      }`}
      style={{ transform: sidebarExpanded ? undefined : "translateX(-100%)" }}
      onMouseLeave={() => !sidebarPinned && setSidebarHovered(false)}
    >
      <nav className="px-3 pt-5 space-y-0.5 flex-shrink-0">
        {NAV.map(({ id, labelKey, icon: Icon }) => (
          <button
            key={id}
            onClick={() => setView(id)}
            className={`relative flex items-center gap-2.5 w-full px-3 py-2 rounded-lg text-left transition-all duration-150 ${
              view === id
                ? "text-primary"
                : "text-on-surface-variant hover:bg-surface-container"
            }`}
            style={view === id ? { backgroundColor: "color-mix(in srgb, var(--ink-primary) 10%, transparent)" } : undefined}
          >
            {view === id && (
              <span className="absolute left-0 inset-y-1.5 w-[3px] rounded-full bg-primary" />
            )}
            <Icon
              size={15}
              className={view === id ? "text-primary" : "text-on-surface-variant/50"}
            />
            <span className={`text-sm ${view === id ? "font-medium" : ""}`}>{t(labelKey)}</span>
          </button>
        ))}
      </nav>

      <div className="mx-4 my-3 h-px bg-outline-variant/20 flex-shrink-0" />

      <div className="flex-1 overflow-hidden flex flex-col min-h-0">
        <div className="px-4 mb-2 flex items-center justify-between flex-shrink-0">
          <span className="text-2xs uppercase tracking-widest text-on-surface-variant font-bold">
            {t("sidebar.files")}
          </span>
          <div className="flex items-center gap-0.5">
            <button
              onClick={() => openCommitDialog()}
              className={`relative p-1.5 rounded transition-colors ${
                pendingCount > 0
                  ? "text-primary hover:bg-primary/10"
                  : "text-on-surface-variant/50 hover:bg-surface-container hover:text-on-surface"
              }`}
              title={pendingCount > 0 ? `${pendingCount} 个文件待提交` : "提交"}
            >
              <GitCommit size={13} />
              {pendingCount > 0 && (
                <span className="absolute -top-0.5 -right-0.5 w-3.5 h-3.5 rounded-full bg-primary text-on-primary text-[8px] font-bold flex items-center justify-center leading-none">
                  {pendingCount > 9 ? "9+" : pendingCount}
                </span>
              )}
            </button>
            {hasRemote && (
              <button
                onClick={handleSync}
                disabled={syncing}
                className="p-1.5 rounded hover:bg-surface-container text-on-surface-variant/50 hover:text-primary disabled:opacity-40 transition-colors"
                title="同步到远端（fetch + merge + push）"
              >
                {syncing ? <Loader2 size={13} className="animate-spin" /> : <UploadCloud size={13} />}
              </button>
            )}
            <button
              onClick={handleRefresh}
              className="p-1.5 rounded hover:bg-surface-container text-on-surface-variant/50 hover:text-on-surface transition-colors"
              title={t("workspace_fs.refresh")}
            >
              <RefreshCw size={13} />
            </button>
          </div>
        </div>

        {syncMsg && (
          <div className={`mx-3 mb-2 px-2.5 py-1.5 rounded-lg text-2xs ${syncMsg.ok ? "bg-primary/10 text-primary" : "bg-error/10 text-error"}`}>
            {syncMsg.text}
          </div>
        )}

        <FileTree />
      </div>

      <div className="p-3 border-t border-outline-variant/20 flex-shrink-0">
        <VaultSwitcher placement="up" />
      </div>
    </aside>
  );
}
