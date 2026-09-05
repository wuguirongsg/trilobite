import {
  Bot,
  Clock,
  FolderTree,
  GitBranch,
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
      <span className="text-[10px] text-primary font-mono uppercase bg-primary/15 px-1 rounded font-bold">
        Act
      </span>
    ),
  },
  {
    id: "gallery",
    labelKey: "nav.gallery",
    icon: LayoutGrid,
    iconColor: "text-secondary",
    badge: () => <span className="text-[10px] font-mono text-on-surface-variant/60">08</span>,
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
      <span className="text-[10px] text-secondary bg-secondary/10 px-1.5 py-0.5 rounded border border-secondary/30 font-mono font-bold">
        {count > 0 ? `+${count}` : "clean"}
      </span>
    ),
  },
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
      <nav className="p-2.5 space-y-1 flex-shrink-0 border-b border-outline-variant/30">
        {NAV.map(({ id, labelKey, icon: Icon, iconColor, badge }) => {
          const isActive = view === id;
          return (
            <button
              key={id}
              onClick={() => setView(id)}
              className={`w-full flex items-center justify-between px-3 py-1.5 rounded text-xs font-medium transition-all group ${
                isActive
                  ? "bg-surface-container border border-primary/40 text-on-surface shadow-sm font-semibold glow-green-sm"
                  : "text-on-surface-variant hover:bg-surface-container/60 hover:text-on-surface border border-transparent"
              }`}
            >
              <div className="flex items-center space-x-2">
                <Icon
                  size={14}
                  className={isActive ? "text-primary drop-shadow-[0_0_5px_rgba(0,255,157,0.5)]" : (iconColor ?? "text-on-surface-variant/60")}
                />
                <span className="tracking-wide">{t(labelKey)}</span>
              </div>
              {badge ? badge(pendingCount) : null}
            </button>
          );
        })}
      </nav>

      <div className="flex-1 overflow-hidden flex flex-col min-h-0">
        <div className="px-3 py-2 flex items-center justify-between text-[11px] font-mono tracking-wider text-on-surface-variant/70 border-b border-outline-variant/30 flex-shrink-0">
          <div className="flex items-center space-x-1.5">
            <FolderTree size={13} className="text-primary" />
            <span className="font-bold text-on-surface">{t("sidebar.files")}</span>
          </div>
          <div className="flex items-center space-x-1 text-on-surface-variant/70">
            <button
              onClick={() => openCommitDialog()}
              className={`relative p-1 rounded transition-colors ${
                pendingCount > 0
                  ? "text-primary hover:bg-primary/10"
                  : "text-on-surface-variant/60 hover:text-on-surface"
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
                className="p-1 rounded hover:bg-surface-container text-on-surface-variant/60 hover:text-primary disabled:opacity-40 transition-colors"
                title="同步到远端（fetch + merge + push）"
              >
                {syncing ? <Loader2 size={13} className="animate-spin" /> : <UploadCloud size={13} />}
              </button>
            )}
            <button
              onClick={handleRefresh}
              className="p-1 rounded hover:bg-surface-container text-on-surface-variant/60 hover:text-on-surface transition-colors"
              title={t("workspace_fs.refresh")}
            >
              <RefreshCw size={13} />
            </button>
          </div>
        </div>

        {syncMsg && (
          <div className={`mx-3 my-2 px-2.5 py-1.5 rounded-lg text-2xs ${syncMsg.ok ? "bg-primary/10 text-primary" : "bg-error/10 text-error"}`}>
            {syncMsg.text}
          </div>
        )}

        <FileTree />
      </div>

      <div className="p-2.5 bg-surface-container-low border-t border-outline-variant/30 flex items-center justify-between text-xs font-mono flex-shrink-0">
        <div className="flex items-center space-x-2 text-on-surface-variant/70">
          <GitBranch size={13} className="text-primary" />
          <span className="text-on-surface font-medium">trilobite</span>
          <span className="text-[10px] text-secondary bg-secondary/10 px-1 py-0.5 rounded border border-secondary/30 font-bold">
            main
          </span>
        </div>
        <VaultSwitcher placement="up" />
      </div>
    </aside>
  );
}
