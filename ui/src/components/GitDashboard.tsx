import {
  Cloud,
  CloudOff,
  CloudUpload,
  Clock,
  Download,
  GitBranch,
  GitMerge,
  Loader2,
  RefreshCw,
  Upload,
  User,
} from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "../lib/tauri";
import { currentWorkspaceProjectId, useWorkspaceProjectId } from "../lib/workspaceProject";
import type { GitCommit, GitFileStatus } from "../types";
import { useUiStore } from "../stores/uiStore";
import { useT } from "../i18n";
import { ProjectSwitcher } from "./sidebar/ProjectSwitcher";

function useFormatTime() {
  const t = useT();
  return (timestamp: number): string => {
    const diff = Math.floor(Date.now() / 1000) - timestamp;
    if (diff < 60) return t("git.just_now");
    if (diff < 3600) return t("git.minutes_ago", { n: Math.floor(diff / 60) });
    if (diff < 86400) return t("git.hours_ago", { n: Math.floor(diff / 3600) });
    if (diff < 86400 * 2) return t("git.yesterday");
    if (diff < 86400 * 7) return t("git.days_ago", { n: Math.floor(diff / 86400) });
    const d = new Date(timestamp * 1000);
    return `${d.getMonth() + 1}/${d.getDate()}`;
  };
}

function fileStatusIcon(status: GitFileStatus["status"]): string {
  if (status === "added") return "+";
  if (status === "deleted") return "-";
  return "~";
}

function fileStatusColor(status: GitFileStatus["status"]): string {
  if (status === "added") return "text-primary";
  if (status === "deleted") return "text-error";
  return "text-secondary";
}

export default function GitDashboard() {
  const t = useT();
  const formatTime = useFormatTime();
  const PAGE = 10;
  const { gitStatus, refreshGitStatus, hasRemote, syncing, syncGit, openCommitDialog, setSettingsTab, setView } = useUiStore();
  const [commits, setCommits] = useState<GitCommit[]>([]);
  const [hasMore, setHasMore] = useState(false);
  const [loadingMore, setLoadingMore] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  // Git 与文件树使用用户选择的浏览项目。
  const projectId = useWorkspaceProjectId();

  const loadPage = async (offset: number, replace: boolean) => {
    if (!projectId) {
      setCommits([]);
      setHasMore(false);
      return;
    }
    try {
      if (replace) setLoadError(null);
      const page = await api.gitLog(PAGE + 1, offset, projectId);
      if (currentWorkspaceProjectId() !== projectId) return;
      const more = page.length > PAGE;
      const slice = page.slice(0, PAGE);
      setCommits((prev) => (replace ? slice : [...prev, ...slice]));
      setHasMore(more);
    } catch (e) {
      if (currentWorkspaceProjectId() !== projectId) return;
      setLoadError(String(e));
      console.error("gitLog failed:", e);
    }
  };

  const refresh = async () => {
    refreshGitStatus();
    await loadPage(0, true);
  };

  const loadMore = async () => {
    setLoadingMore(true);
    await loadPage(commits.length, false);
    setLoadingMore(false);
  };

  useEffect(() => {
    setCommits([]);
    setHasMore(false);
    setLoadError(null);
    refresh();
  }, [projectId]);

  if (projectId === null) {
    return (
      <div className="h-full overflow-y-auto bg-background">
        <div className="max-w-[880px] mx-auto px-8 py-10">
          <div className="relative z-10 mb-6 max-w-sm"><ProjectSwitcher /></div>
          <div className="font-medium text-on-surface">{t("workspace_fs.unbound_title")}</div>
          <p className="mt-1 text-xs text-on-surface-variant leading-relaxed">
            {t("workspace_fs.unbound_hint")}
          </p>
        </div>
      </div>
    );
  }

  const pendingCount = gitStatus
    ? gitStatus.staged + gitStatus.modified + gitStatus.untracked
    : 0;
  const isClean = gitStatus !== null && pendingCount === 0;
  const files = gitStatus?.files ?? [];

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

  // 顶部标题栏的云同步入口已迁移到此处（Git 视图）。
  const handleSync = async () => {
    if (!hasRemote) {
      setSettingsTab("git");
      setView("settings");
      return;
    }
    if (pendingCount > 0) {
      openCommitDialog();
      return;
    }
    if (!syncing) await syncGit().catch((e) => console.error("gitSync failed:", e));
  };

  return (
    <div className="h-full overflow-y-auto bg-background">
      <div className="max-w-[880px] mx-auto px-8 py-10 space-y-10">
        <div className="relative z-10 max-w-sm"><ProjectSwitcher /></div>
        {loadError ? <p role="alert" className="text-sm text-error">{loadError}</p> : <>
        {/* Active branch */}
        <section>
          <p className="text-2xs uppercase tracking-[0.15em] text-on-surface-variant/40 font-bold mb-4">
            {t("git.active_branch")}
          </p>
          <div className="flex items-center gap-3 flex-wrap">
            <div className="flex items-center gap-2 px-4 py-2 bg-surface-container-lowest border border-outline-variant/20 shadow-[0_6px_18px_rgba(26,28,27,0.03)] rounded-lg">
              <GitBranch size={14} className="text-on-surface-variant/60" />
              <span className="text-sm font-medium text-on-surface">
                {gitStatus?.branch ?? "main"}
              </span>
            </div>
            <div
              className={`flex items-center gap-1.5 px-3 py-2 rounded-lg text-xs font-medium border ${
                isClean
                  ? "bg-primary/10 text-primary border-primary/20"
                  : "bg-surface-container text-on-surface-variant border-outline-variant/20"
              }`}
            >
              <div
                className={`w-1.5 h-1.5 rounded-full ${isClean ? "bg-primary" : "bg-on-surface-variant/40"}`}
              />
              {gitStatus === null
                ? t("git.detecting")
                : isClean
                  ? t("git.workspace_clean")
                  : t("git.files_pending", { n: pendingCount })}
            </div>

            {/* Action buttons matching design */}
            <div className="ml-auto flex items-center gap-2">
              <button
                disabled
                className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-outline-variant text-xs font-medium text-on-surface-variant/50 cursor-not-allowed opacity-60"
                title={t("git.fetch")}
              >
                <Download size={12} />
                {t("git.fetch")}
              </button>
              <button
                disabled
                className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-outline-variant text-xs font-medium text-on-surface-variant/50 cursor-not-allowed opacity-60"
                title={t("git.merge")}
              >
                <GitMerge size={12} />
                {t("git.merge")}
              </button>
              <button
                onClick={refresh}
                className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-outline-variant text-xs font-medium text-on-surface-variant hover:bg-surface-container transition-colors"
              >
                <RefreshCw size={12} />
                {t("git.refresh")}
              </button>
              <button
                onClick={handleSync}
                disabled={syncing}
                title={syncTitle}
                className={`flex items-center gap-1.5 px-3 py-1.5 rounded-lg border text-xs font-medium transition-colors disabled:opacity-60 ${
                  synced
                    ? "bg-primary/10 text-primary border-primary/20"
                    : "border-outline-variant text-on-surface-variant hover:bg-surface-container"
                }`}
              >
                {syncing
                  ? <Loader2 size={12} className="animate-spin" />
                  : !hasRemote
                    ? <CloudOff size={12} />
                    : synced
                      ? <Cloud size={12} />
                      : <CloudUpload size={12} />}
                {t("git.sync")}
              </button>
            </div>
          </div>
        </section>

        {/* Commit history */}
        <section>
          <h2 className="text-xl font-semibold text-on-surface mb-6">
            Commit History
          </h2>
          {commits.length === 0 ? (
            <p className="text-xs text-on-surface-variant/40">{t("git.no_commits")}</p>
          ) : (
            <div className="space-y-0">
              {commits.map((commit, i) => (
                <div key={commit.hash} className="flex items-start gap-4">
                  {/* Timeline dot + line */}
                  <div className="flex flex-col items-center flex-shrink-0 pt-1">
                    <div
                      className={`w-4 h-4 rounded-full border-2 flex items-center justify-center ${
                        i === 0
                          ? "border-primary bg-primary/20"
                          : "border-outline-variant bg-surface-container-lowest"
                      }`}
                    >
                      {i === 0 && (
                        <div className="w-2 h-2 rounded-full bg-primary" />
                      )}
                    </div>
                    {i < commits.length - 1 && (
                      <div className="w-px h-10 bg-outline-variant/30 mt-0.5" />
                    )}
                  </div>
                  {/* Content */}
                  <div className="pb-6 flex-1 min-w-0">
                    <p className="text-sm font-medium text-on-surface leading-snug">
                      {commit.message}
                    </p>
                    <div className="flex items-center gap-3 mt-1.5">
                      <span className="flex items-center gap-1 text-xs text-on-surface-variant/50">
                        <User size={11} className="opacity-60" />
                        {commit.author}
                      </span>
                      <span className="flex items-center gap-1 text-xs text-on-surface-variant/30">
                        <Clock size={11} className="opacity-60" />
                        {formatTime(commit.timestamp)}
                      </span>
                      <code className="text-2xs font-mono bg-surface-container px-1.5 py-0.5 rounded text-on-surface-variant/50">
                        {commit.hash}
                      </code>
                    </div>
                  </div>
                </div>
              ))}
              {hasMore && (
                <button
                  onClick={loadMore}
                  disabled={loadingMore}
                  className="mt-4 ml-8 text-xs text-on-surface-variant/50 hover:text-on-surface-variant disabled:opacity-40 transition-colors flex items-center gap-1.5"
                >
                  <span className="w-4 h-px bg-outline-variant/40" />
                  {loadingMore ? "…" : t("git.load_more")}
                  <span className="w-4 h-px bg-outline-variant/40" />
                </button>
              )}
            </div>
          )}
        </section>

        {/* Bottom panels */}
        <div className="grid grid-cols-2 gap-4">
          {/* Staged changes */}
          <div className="bg-surface-container-lowest border border-outline-variant/20 shadow-[0_8px_24px_rgba(26,28,27,0.035)] rounded-lg p-6">
            <div className="flex items-center justify-between mb-4">
              <p className="text-2xs uppercase tracking-[0.15em] text-on-surface-variant/40 font-bold">
                {t("git.staged_changes")}
              </p>
              {pendingCount > 0 && (
                <span className="text-2xs font-bold bg-surface-container px-2 py-0.5 rounded text-on-surface-variant">
                  {t("git.files_count", { n: pendingCount })}
                </span>
              )}
            </div>

            {pendingCount === 0 ? (
              <p className="text-xs text-on-surface-variant/40">
                {t("git.no_changes")}
              </p>
            ) : files.length > 0 ? (
              <div className="space-y-2">
                {files.slice(0, 8).map((f) => (
                  <div key={f.path} className="flex items-center justify-between gap-2">
                    <span className={`flex items-center gap-1.5 text-xs font-mono ${fileStatusColor(f.status)}`}>
                      <span className="text-2xs font-bold w-3 text-center">
                        {fileStatusIcon(f.status)}
                      </span>
                      <span className="text-on-surface-variant truncate max-w-[140px]">
                        {f.path.split("/").pop()}
                      </span>
                    </span>
                    <span className={`text-2xs font-mono ${fileStatusColor(f.status)}`}>
                      {f.status === "added" ? "+1" : f.status === "deleted" ? "-1" : "~"}
                    </span>
                  </div>
                ))}
                {files.length > 8 && (
                  <p className="text-2xs text-on-surface-variant/30 mt-1">
                    +{files.length - 8} more
                  </p>
                )}
              </div>
            ) : (
              <div className="space-y-2.5">
                {gitStatus && gitStatus.staged > 0 && (
                  <div className="flex items-center justify-between">
                    <span className="text-xs text-on-surface-variant">{t("git.staged_file")}</span>
                    <span className="text-xs font-mono text-primary">+{gitStatus.staged}</span>
                  </div>
                )}
                {gitStatus && gitStatus.modified > 0 && (
                  <div className="flex items-center justify-between">
                    <span className="text-xs text-on-surface-variant">{t("git.modified_file")}</span>
                    <span className="text-xs font-mono text-secondary">~{gitStatus.modified}</span>
                  </div>
                )}
                {gitStatus && gitStatus.untracked > 0 && (
                  <div className="flex items-center justify-between">
                    <span className="text-xs text-on-surface-variant">{t("git.added")}</span>
                    <span className="text-xs font-mono text-on-surface-variant/50">+{gitStatus.untracked}</span>
                  </div>
                )}
              </div>
            )}
          </div>

          {/* Remote sync */}
          <div className="bg-surface-container-lowest border border-outline-variant/20 shadow-[0_8px_24px_rgba(26,28,27,0.035)] rounded-lg p-6">
            <p className="text-2xs uppercase tracking-[0.15em] text-on-surface-variant/40 font-bold mb-4">
              {t("git.remote_sync")}
            </p>
            {gitStatus && gitStatus.ahead > 0 ? (
              <>
                <p className="text-xs text-on-surface leading-relaxed">
                  {t("git.ahead_desc", { branch: gitStatus.branch, n: gitStatus.ahead })}
                </p>
                <div className="mt-4">
                  <div className="flex justify-between text-2xs text-on-surface-variant/30 mb-1.5">
                    <span>Local</span>
                    <span>Origin</span>
                  </div>
                  <div className="h-1.5 bg-surface-container rounded-full overflow-hidden">
                    <div
                      className="h-full bg-secondary rounded-full"
                      style={{ width: "65%" }}
                    />
                  </div>
                </div>
              </>
            ) : (
              <div className="flex items-center gap-2 text-sm text-primary">
                <div className="w-2 h-2 rounded-full bg-primary" />
                {t("git.synced")}
              </div>
            )}
          </div>
        </div>

        {/* Push bar */}
        {gitStatus && gitStatus.ahead > 0 && (
          <div className="border-t border-outline-variant/30 pt-6 flex items-center justify-between">
            <div className="flex items-center gap-2 text-xs text-on-surface-variant/50">
              <Upload size={13} />
              {t("git.commits_ready", { n: gitStatus.ahead })}
            </div>
            <button className="flex items-center gap-2 px-6 py-3 bg-primary hover:bg-primary/90 text-on-primary rounded-xl text-sm font-medium shadow-sm transition-colors">
              {t("git.sync_push")}
              <Upload size={14} />
            </button>
          </div>
        )}
        </>}
      </div>
    </div>
  );
}
