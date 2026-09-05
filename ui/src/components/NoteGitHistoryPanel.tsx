import { AlertTriangle, ChevronDown, ChevronRight, Eye, ShieldCheck, Trash2, X } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "../lib/tauri";
import type { NoteCommitInfo } from "../types";

interface Props {
  noteId: string;
  onPurged?: () => void;
}

function formatTimestamp(ts: number): string {
  return new Date(ts * 1000).toLocaleString("zh-CN", {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export default function NoteGitHistoryPanel({ noteId, onPurged }: Props) {
  const [commits, setCommits] = useState<NoteCommitInfo[] | null>(null);
  const [fetchError, setFetchError] = useState("");
  const [expanded, setExpanded] = useState(false);
  const [viewingCommit, setViewingCommit] = useState<{ hash: string; message: string } | null>(null);
  const [viewContent, setViewContent] = useState<string | null>(null);
  const [viewLoading, setViewLoading] = useState(false);
  const [purgeConfirm, setPurgeConfirm] = useState(false);
  const [purging, setPurging] = useState(false);
  const [purgeError, setPurgeError] = useState("");
  const [forcePushNeeded, setForcePushNeeded] = useState(false);
  const [forcePushing, setForcePushing] = useState(false);
  const [forcePushError, setForcePushError] = useState("");

  useEffect(() => {
    api.getNoteGitLog(noteId)
      .then(setCommits)
      .catch((e) => { setFetchError(String(e)); setCommits([]); });
  }, [noteId]);

  const plaintextCommits = commits?.filter((c) => c.is_plaintext) ?? [];

  const handleViewCommit = async (commit: NoteCommitInfo) => {
    setViewingCommit({ hash: commit.hash, message: commit.message });
    setViewContent(null);
    setViewLoading(true);
    try {
      // 取原始文件内容，跳过 YAML front matter，只展示正文
      const raw = await api.getNoteContentAtCommit(noteId, commit.hash);
      const bodyStart = raw.indexOf("\n---\n", raw.startsWith("---") ? 3 : 0);
      const body = bodyStart !== -1 ? raw.slice(bodyStart + 5).trim() : raw;
      setViewContent(body);
    } catch (e) {
      setViewContent(`读取失败：${e}`);
    } finally {
      setViewLoading(false);
    }
  };

  const handlePurge = async () => {
    setPurging(true);
    setPurgeError("");
    try {
      await api.purgeNoteGitHistory(noteId);
      setPurgeConfirm(false);
      setCommits(null);
      api.getNoteGitLog(noteId).then(setCommits).catch(() => setCommits([]));
      // 自动尝试 force push，让远端也清除旧历史
      setForcePushNeeded(true);
      setForcePushError("");
      try {
        await api.gitForcePush();
        setForcePushNeeded(false);
      } catch (_) {
        // force push 失败（无远端/无凭证），保留提示让用户手动处理
      }
      onPurged?.();
    } catch (e) {
      setPurgeError(String(e));
    } finally {
      setPurging(false);
    }
  };

  const handleForcePush = async () => {
    setForcePushing(true);
    setForcePushError("");
    try {
      await api.gitForcePush();
      setForcePushNeeded(false);
    } catch (e) {
      setForcePushError(String(e));
    } finally {
      setForcePushing(false);
    }
  };

  if (!commits) {
    return (
      <div className="text-xs text-on-surface-variant/40 mt-4">
        正在检查 git 历史…
      </div>
    );
  }

  if (commits.length === 0) {
    return (
      <div className="mt-4 text-xs text-on-surface-variant/30">
        {fetchError
          ? `Git 历史读取失败：${fetchError}`
          : "暂无 git 提交记录"}
      </div>
    );
  }

  const hasRisk = plaintextCommits.length > 0;

  return (
    <>
      <div className="mt-6 w-full max-w-sm mx-auto">
        {/* 折叠头 */}
        <button
          onClick={() => setExpanded((v) => !v)}
          className="w-full flex items-center gap-2 text-xs text-on-surface-variant/60 hover:text-on-surface transition-colors"
        >
          {expanded ? <ChevronDown size={13} /> : <ChevronRight size={13} />}
          {hasRisk ? (
            <AlertTriangle size={13} className="text-amber-500 flex-shrink-0" />
          ) : (
            <ShieldCheck size={13} className="text-primary flex-shrink-0" />
          )}
          <span>
            Git 历史 · {commits.length} 次提交
            {hasRisk && (
              <span className="ml-1 text-amber-500 font-medium">
                （{plaintextCommits.length} 次含明文）
              </span>
            )}
          </span>
        </button>

        {expanded && (
          <div className="mt-2 border border-outline-variant/20 rounded-xl overflow-hidden">
            <div className="max-h-48 overflow-y-auto">
              {commits.map((c) => (
                <div
                  key={c.hash}
                  className="flex items-center gap-2 px-3 py-2 border-b border-outline-variant/10 last:border-none text-xs"
                >
                  <span className="font-mono text-on-surface-variant/40 w-12 flex-shrink-0">
                    {c.short_hash}
                  </span>
                  <span className="flex-1 truncate text-on-surface/80">{c.message}</span>
                  <span className="text-on-surface-variant/40 flex-shrink-0 hidden sm:block">
                    {formatTimestamp(c.timestamp)}
                  </span>
                  {c.is_plaintext ? (
                    <>
                      <span className="text-amber-500 text-[10px] font-medium flex-shrink-0">明文⚠️</span>
                      <button
                        onClick={() => handleViewCommit(c)}
                        className="flex-shrink-0 p-1 rounded hover:bg-surface-container text-on-surface-variant/50 hover:text-on-surface"
                        title="查看明文内容"
                      >
                        <Eye size={12} />
                      </button>
                    </>
                  ) : (
                    <span className="text-primary/60 text-[10px] font-medium flex-shrink-0">已加密✓</span>
                  )}
                </div>
              ))}
            </div>

            {/* 清除历史按钮 */}
            {hasRisk && !purgeConfirm && (
              <div className="px-3 py-2 bg-amber-500/5 border-t border-amber-500/10">
                <button
                  onClick={() => setPurgeConfirm(true)}
                  className="flex items-center gap-1.5 text-xs text-amber-600 hover:text-red-500 transition-colors"
                >
                  <Trash2 size={12} />
                  清除所有明文历史记录
                </button>
              </div>
            )}

            {/* Force push 提示：purge 后远端还有旧历史 */}
            {forcePushNeeded && (
              <div className="px-3 py-3 bg-red-500/8 border-t border-red-500/15 space-y-1.5">
                <p className="text-xs text-red-600 font-medium">⚠️ 远端仍保留旧历史</p>
                <p className="text-[11px] text-on-surface-variant/60 leading-relaxed">
                  本地已清除，但 origin 未更新。若不 force push，下次同步会把旧提交重新拉回。
                </p>
                {forcePushError && (
                  <p className="text-[11px] text-red-400">{forcePushError}</p>
                )}
                <button
                  onClick={handleForcePush}
                  disabled={forcePushing}
                  className="mt-1 px-3 py-1.5 text-xs rounded-lg bg-red-500 text-white font-medium disabled:opacity-50 hover:bg-red-600 transition-colors"
                >
                  {forcePushing ? "推送中…" : "立即 Force Push"}
                </button>
              </div>
            )}

            {/* 确认弹出 */}
            {purgeConfirm && (
              <div className="px-3 py-3 bg-red-500/5 border-t border-red-500/10 space-y-2">
                <p className="text-xs text-on-surface/80 font-medium">
                  ⚠️ 此操作不可逆，将重写所有 commit hash
                </p>
                <p className="text-xs text-on-surface-variant/60">
                  如有远端仓库，操作后需手动 force push。确认继续？
                </p>
                {purgeError && (
                  <p className="text-xs text-red-400">{purgeError}</p>
                )}
                <div className="flex gap-2">
                  <button
                    onClick={() => { setPurgeConfirm(false); setPurgeError(""); }}
                    className="px-3 py-1.5 text-xs rounded-lg text-on-surface-variant/70 hover:bg-surface-container transition-colors"
                  >
                    取消
                  </button>
                  <button
                    onClick={handlePurge}
                    disabled={purging}
                    className="px-3 py-1.5 text-xs rounded-lg bg-red-500 text-white font-medium disabled:opacity-50 hover:bg-red-600 transition-colors"
                  >
                    {purging ? "清除中…" : "确认清除"}
                  </button>
                </div>
              </div>
            )}
          </div>
        )}
      </div>

      {/* 明文内容查看 Modal */}
      {viewingCommit && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 backdrop-blur-sm"
          onClick={(e) => { if (e.target === e.currentTarget) setViewingCommit(null); }}
        >
          <div className="bg-surface-container rounded-2xl shadow-2xl w-[600px] max-h-[70vh] flex flex-col">
            <div className="flex items-center justify-between px-5 py-4 border-b border-outline-variant/20">
              <div>
                <p className="text-sm font-semibold text-on-surface">{viewingCommit.message}</p>
                <p className="text-xs text-on-surface-variant/50 mt-0.5 font-mono">{viewingCommit.hash.slice(0, 7)}</p>
              </div>
              <button
                onClick={() => setViewingCommit(null)}
                className="p-1.5 rounded-lg text-on-surface-variant/50 hover:bg-surface-container-high"
              >
                <X size={15} />
              </button>
            </div>
            <div className="flex-1 overflow-y-auto p-5">
              {viewLoading ? (
                <p className="text-xs text-on-surface-variant/50">加载中…</p>
              ) : (
                <pre className="text-xs text-on-surface/80 whitespace-pre-wrap font-mono leading-relaxed">
                  {viewContent}
                </pre>
              )}
            </div>
          </div>
        </div>
      )}
    </>
  );
}
