import { marked } from "marked";
import jsyaml from "js-yaml";
import {
  ChevronRight,
  Clock,
  Eye,
  FileWarning,
  GitCommitHorizontal,
  GitCompare,
  Loader2,
  X,
} from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { api } from "../lib/tauri";
import type { NoteCommitInfo } from "../types";
import { NoteBlockViewer } from "./NoteBlockViewer";

interface Props {
  noteId: string | null;
}

function formatTimestamp(ts: number): string {
  return new Date(ts * 1000).toLocaleString("zh-CN", {
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function stripFrontMatter(raw: string): string {
  if (!raw.startsWith("---")) return raw;
  const bodyStart = raw.indexOf("\n---\n", 3);
  return bodyStart !== -1 ? raw.slice(bodyStart + 5).trim() : raw;
}

function extractBlocknoteContent(raw: string): string | null {
  if (!raw.startsWith("---")) return null;
  const end = raw.indexOf("\n---\n", 3);
  if (end === -1) return null;
  const yamlStr = raw.slice(3, end).trim();
  try {
    const fm = jsyaml.load(yamlStr) as Record<string, unknown>;
    const val = fm?.blocknote_content;
    return typeof val === "string" && val.trim().startsWith("[") ? val : null;
  } catch {
    return null;
  }
}

function RenderedContent({ markdown, className }: { markdown: string; className?: string }) {
  const html = useMemo(() => {
    const parsed = marked.parse(markdown, { async: false });
    return typeof parsed === "string" ? parsed : "";
  }, [markdown]);

  return (
    <div
      className={`history-rendered ${className ?? ""}`}
      dangerouslySetInnerHTML={{ __html: html }}
    />
  );
}

export default function HistoryTab({ noteId }: Props) {
  const [commits, setCommits] = useState<NoteCommitInfo[] | null>(null);
  const [fetchError, setFetchError] = useState("");
  const [expandedHash, setExpandedHash] = useState<string | null>(null);
  const [viewContent, setViewContent] = useState<{
    current: string;
    previous?: string;
  } | null>(null);
  const [viewBlocknoteContent, setViewBlocknoteContent] = useState<string | null>(null);
  const [viewTitle, setViewTitle] = useState("");
  const [viewLoading, setViewLoading] = useState(false);
  const [viewMode, setViewMode] = useState<"single" | "compare">("single");

  useEffect(() => {
    if (!noteId) {
      setCommits([]);
      return;
    }
    api
      .getNoteGitLog(noteId)
      .then(setCommits)
      .catch((e) => {
        setFetchError(String(e));
        setCommits([]);
      });
  }, [noteId]);

  const openModal = (title: string, mode: "single" | "compare") => {
    setViewTitle(title);
    setViewContent(null);
    setViewBlocknoteContent(null);
    setViewLoading(true);
    setViewMode(mode);
  };

  const handleView = async (commit: NoteCommitInfo) => {
    if (!noteId) return;
    openModal(commit.message, "single");
    try {
      const raw = await api.getNoteContentAtCommit(noteId, commit.hash);
      const bn = extractBlocknoteContent(raw);
      if (bn) {
        setViewBlocknoteContent(bn);
        setViewContent(null);
      } else {
        setViewBlocknoteContent(null);
        setViewContent({ current: stripFrontMatter(raw) });
      }
    } catch (e) {
      setViewContent({ current: `读取失败：${e}` });
    } finally {
      setViewLoading(false);
    }
  };

  const handleCompare = async (commit: NoteCommitInfo, index: number) => {
    if (!noteId || !commits || index >= commits.length - 1) return;
    const prevCommit = commits[index + 1];
    openModal(`${commit.short_hash} ← ${prevCommit.short_hash}`, "compare");
    try {
      const [current, previous] = await Promise.all([
        api.getNoteContentAtCommit(noteId, commit.hash),
        api.getNoteContentAtCommit(noteId, prevCommit.hash),
      ]);
      setViewContent({
        current: stripFrontMatter(current),
        previous: stripFrontMatter(previous),
      });
    } catch (e) {
      setViewContent({ current: `读取失败：${e}` });
    } finally {
      setViewLoading(false);
    }
  };

  const closeModal = () => {
    setViewContent(null);
    setViewBlocknoteContent(null);
  };

  const isModalOpen = viewContent !== null || viewBlocknoteContent !== null;

  if (!noteId) {
    return (
      <div className="p-3 text-xs text-on-surface-variant/40">
        <Clock size={14} className="mb-2 opacity-40" />
        打开笔记后查看版本历史
      </div>
    );
  }

  if (!commits) {
    return (
      <div className="flex items-center justify-center p-4">
        <Loader2 size={14} className="animate-spin text-on-surface-variant/40" />
      </div>
    );
  }

  if (commits.length === 0) {
    return (
      <div className="p-3 text-xs text-on-surface-variant/30">
        {fetchError ? `读取失败：${fetchError}` : "暂无 git 提交记录"}
      </div>
    );
  }

  const plainCount = commits.filter((c) => c.is_plaintext).length;

  return (
    <>
      <div className="flex-1 flex flex-col min-h-0">
        <div className="flex-shrink-0 border-b border-outline-variant/15 px-3 py-3">
          <div className="flex items-center gap-2">
            <div className="flex h-7 w-7 items-center justify-center rounded-lg bg-primary/10 text-primary">
              <GitCommitHorizontal size={14} />
            </div>
            <div className="min-w-0">
              <p className="text-xs font-medium text-on-surface">版本历史</p>
              <p className="text-2xs text-on-surface-variant/45">
                共 {commits.length} 次提交
              </p>
            </div>
          </div>

          {plainCount > 0 && (
            <div className="mt-2.5 flex items-start gap-2 rounded-lg border border-amber-500/20 bg-amber-500/[0.07] px-2.5 py-2">
              <FileWarning size={13} className="mt-0.5 flex-shrink-0 text-amber-500" />
              <p className="text-2xs leading-4 text-amber-700 dark:text-amber-300">
                {plainCount} 个版本包含未加密明文
              </p>
            </div>
          )}
        </div>

        <div className="flex-1 space-y-2 overflow-y-auto p-2.5">
          {commits.map((c, i) => (
            <div
              key={c.hash}
              className={`overflow-hidden rounded-xl border transition-colors ${
                expandedHash === c.hash
                  ? "border-primary/25 bg-primary/[0.035]"
                  : "border-outline-variant/15 bg-surface/55 hover:border-outline-variant/30 hover:bg-surface"
              }`}
            >
              <button
                onClick={() =>
                  setExpandedHash((prev) => (prev === c.hash ? null : c.hash))
                }
                className="w-full px-3 py-2.5 text-left"
              >
                <div className="flex items-start gap-2">
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-1.5">
                      {i === 0 && (
                        <span className="flex-shrink-0 rounded bg-primary/10 px-1.5 py-0.5 text-[9px] font-medium text-primary">
                          最新
                        </span>
                      )}
                      {c.is_plaintext && (
                        <span className="flex-shrink-0 rounded bg-amber-500/10 px-1.5 py-0.5 text-[9px] font-medium text-amber-600 dark:text-amber-400">
                          明文
                        </span>
                      )}
                    </div>
                    <p className="mt-1 line-clamp-2 break-words text-[11px] font-medium leading-4 text-on-surface/80">
                      {c.message}
                    </p>
                  </div>
                  <ChevronRight
                    size={13}
                    className={`mt-1 flex-shrink-0 text-on-surface-variant/30 transition-transform ${
                      expandedHash === c.hash ? "rotate-90 text-primary/60" : ""
                    }`}
                  />
                </div>

                <div className="mt-2 flex items-center gap-2 text-[10px] text-on-surface-variant/40">
                  <span className="font-mono">{c.short_hash}</span>
                  <span className="h-0.5 w-0.5 rounded-full bg-current opacity-70" />
                  <span className="truncate">
                    {formatTimestamp(c.timestamp)}
                  </span>
                </div>
              </button>

              {expandedHash === c.hash && (
                <div className="flex gap-2 border-t border-outline-variant/10 px-3 py-2">
                  <button
                    onClick={(e) => {
                      e.stopPropagation();
                      handleView(c);
                    }}
                    className="flex flex-1 items-center justify-center gap-1.5 rounded-md bg-surface-container px-2 py-1.5 text-2xs text-on-surface-variant/70 transition-colors hover:bg-primary/10 hover:text-primary"
                  >
                    <Eye size={11} />
                    查看版本
                  </button>
                  {i < commits.length - 1 && (
                    <button
                      onClick={(e) => {
                        e.stopPropagation();
                        handleCompare(c, i);
                      }}
                      className="flex flex-1 items-center justify-center gap-1.5 rounded-md bg-surface-container px-2 py-1.5 text-2xs text-on-surface-variant/70 transition-colors hover:bg-primary/10 hover:text-primary"
                    >
                      <GitCompare size={11} />
                      对比上版
                    </button>
                  )}
                </div>
              )}
            </div>
          ))}
        </div>
      </div>

      {isModalOpen && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 backdrop-blur-sm"
          onClick={(e) => {
            if (e.target === e.currentTarget) closeModal();
          }}
        >
          <div className="bg-surface-container rounded-2xl shadow-2xl w-[720px] max-h-[80vh] flex flex-col">
            <div className="flex items-center justify-between px-5 py-3 border-b border-outline-variant/20 flex-shrink-0">
              <div className="min-w-0">
                <p className="text-sm font-semibold text-on-surface truncate">
                  {viewTitle}
                </p>
              </div>
              <button
                onClick={closeModal}
                className="p-1.5 rounded-lg text-on-surface-variant/50 hover:bg-surface-container-high flex-shrink-0"
              >
                <X size={15} />
              </button>
            </div>

            <div className="flex-1 overflow-y-auto p-5">
              {viewLoading ? (
                <div className="flex items-center gap-2 text-xs text-on-surface-variant/50">
                  <Loader2 size={14} className="animate-spin" />
                  加载中…
                </div>
              ) : viewBlocknoteContent ? (
                // 有 blocknote_content → 用只读 BlockNote 精确还原所有自定义块
                <NoteBlockViewer blocknoteContent={viewBlocknoteContent} />
              ) : viewMode === "compare" && viewContent?.previous != null ? (
                <div className="flex flex-col gap-6">
                  <div>
                    <div className="text-2xs text-on-surface-variant/40 font-medium mb-2 uppercase tracking-wider">
                      上一版本
                    </div>
                    <div className="border border-outline-variant/15 rounded-xl p-4">
                      <RenderedContent
                        markdown={viewContent.previous}
                        className="history-old"
                      />
                    </div>
                  </div>
                  <div>
                    <div className="text-2xs text-primary/70 font-medium mb-2 uppercase tracking-wider">
                      当前版本
                    </div>
                    <div className="border border-primary/20 rounded-xl p-4 bg-primary/[0.02]">
                      <RenderedContent markdown={viewContent.current} />
                    </div>
                  </div>
                </div>
              ) : viewContent ? (
                <RenderedContent markdown={viewContent.current} />
              ) : null}
            </div>
          </div>
        </div>
      )}
    </>
  );
}
