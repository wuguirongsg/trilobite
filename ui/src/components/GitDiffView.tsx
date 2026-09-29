import { DiffEditor } from "@monaco-editor/react";
import { useEffect, useState } from "react";
import { X } from "lucide-react";
import "../lib/monacoEnv";
import { monacoLanguage } from "../lib/fileKind";
import { api } from "../lib/tauri";
import { useWorkspaceProjectId } from "../lib/workspaceProject";
import type { GitFileDiff } from "../types";
import { useThemeStore } from "../stores/themeStore";
import { useUiStore } from "../stores/uiStore";
import {
  resolveMonacoTheme,
  useEditorPrefsStore,
} from "../stores/editorPrefsStore";
import { useT } from "../i18n";

/**
 * 主区域的单文件 git diff 对比视图（HEAD vs 工作区）。
 * 由 uiStore.gitDiffPath 驱动，关闭时恢复之前的主视图。
 */
export function GitDiffView() {
  const t = useT();
  const path = useUiStore((s) => s.gitDiffPath);
  const closeDiff = useUiStore((s) => s.closeGitDiff);
  // REQ-63：diff 也要取「当前选中对话的绑定项目」的仓库状态。
  const projectId = useWorkspaceProjectId();
  const resolved = useThemeStore((s) => s.resolved);
  const prefs = useEditorPrefsStore();
  const monacoTheme = resolveMonacoTheme(prefs.theme, resolved);

  const [diff, setDiff] = useState<GitFileDiff | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!path) {
      setDiff(null);
      setError(null);
      return;
    }
    let cancelled = false;
    setDiff(null);
    setError(null);
    api
      .gitDiffFile(path, projectId)
      .then((d) => {
        if (!cancelled) setDiff(d);
      })
      .catch((e) => {
        if (!cancelled) setError(String(e));
      });
    return () => {
      cancelled = true;
    };
  }, [path, projectId]);

  if (!path) return null;

  const oldText = diff?.binary ? undefined : (diff?.old_content ?? "");
  const newText = diff?.binary ? undefined : (diff?.new_content ?? "");

  return (
    <div className="absolute inset-0 z-30 flex flex-col bg-surface">
      <div className="h-9 flex-shrink-0 flex items-center justify-between px-3 border-b border-outline-variant/40 bg-surface-container-low">
        <div className="flex items-center gap-2 min-w-0">
          <span
            className={`text-[11px] font-mono font-bold px-1 rounded ${
              diff?.status === "added"
                ? "text-primary bg-primary/15"
                : diff?.status === "deleted"
                  ? "text-error bg-error/10"
                  : "text-secondary bg-secondary/10"
            }`}
          >
            {diff?.status === "added"
              ? "+"
              : diff?.status === "deleted"
                ? "-"
                : "~"}
          </span>
          <span className="text-sm font-mono truncate">{path}</span>
          {diff?.binary && (
            <span className="text-xs text-on-surface-variant">
              {t("git.diff_binary")}
            </span>
          )}
        </div>
        <button
          type="button"
          onClick={closeDiff}
          className="p-1 rounded hover:bg-surface-container text-on-surface-variant hover:text-on-surface transition-colors"
          title={t("git.diff_close")}
        >
          <X size={16} />
        </button>
      </div>
      <div className="flex-1 min-h-0">
        {error ? (
          <div className="h-full flex items-center justify-center text-sm text-error">
            {error}
          </div>
        ) : diff === null ? (
          <div className="h-full flex items-center justify-center text-sm text-on-surface-variant">
            <span className="animate-pulse">…</span>
          </div>
        ) : (
          <DiffEditor
            key={path}
            height="100%"
            language={monacoLanguage(path)}
            original={oldText ?? ""}
            modified={newText ?? ""}
            theme={monacoTheme}
            options={{
              readOnly: true,
              renderSideBySide: true,
              minimap: { enabled: false },
              fontSize: prefs.fontSize,
              fontFamily: prefs.fontFamily,
              scrollBeyondLastLine: false,
              automaticLayout: true,
              renderOverviewRuler: false,
            }}
          />
        )}
      </div>
    </div>
  );
}
