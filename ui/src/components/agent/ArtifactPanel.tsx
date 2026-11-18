import { ChevronDown, FolderOpen, Shapes } from "lucide-react";
import { useState } from "react";
import { useT } from "../../i18n";
import { DiffStat, FileDiffView } from "./DiffView";
import type { FileDisplay, StreamBlock } from "./types";

// ── 本轮产物面板（变更文件清单 + 就地 diff + 工作区对比） ──────────
//
// 数据全部来自工具卡的 `display.files`（仅前端可见，不进 LLM 上下文）：
// 一轮里所有写文件工具的增删行与 hunk 都能本地聚合出来，不额外调用模型。
// 面板属于「结果」，不参与过程折叠。

/** 默认先列几个文件，其余收在「再显示 N 个文件」里。 */
const DEFAULT_VISIBLE = 4;

export interface FileChange extends FileDisplay {
  /** 本轮对该文件的写入次数（>1 时 ± 行是累加值） */
  writes: number;
}

/**
 * 把消息块里的文件改动聚合成面板数据。
 *
 * 同一文件被多次写入时：± 行累加（近似「这一轮改了多少」），hunk 取最后一次写入
 * （只有最后一次的 hunk 对应当前文件状态），`created` 以首次写入为准。
 */
export function collectFileChanges(blocks: StreamBlock[]): FileChange[] {
  const byPath = new Map<string, FileChange>();
  for (const block of blocks) {
    if (block.type !== "tool") continue;
    const files = block.tool.display?.files;
    if (!files || files.length === 0) continue;
    for (const file of files) {
      if (!file.path) continue;
      const prev = byPath.get(file.path);
      if (!prev) {
        byPath.set(file.path, { ...file, writes: 1 });
        continue;
      }
      byPath.set(file.path, {
        ...prev,
        added: prev.added + file.added,
        removed: prev.removed + file.removed,
        hunks: file.hunks,
        truncated: file.truncated,
        omitted_hunks: file.omitted_hunks,
        omitted_lines: file.omitted_lines,
        full_cover: file.full_cover,
        created: Boolean(prev.created),
        writes: prev.writes + 1,
      });
    }
  }
  return [...byPath.values()];
}

/**
 * 切到工作区并打开该文件的 HEAD↔工作区对比视图（复用既有 GitDiffView）。
 *
 * 产物路径属于「对话绑定的项目」，而 Files / Git 默认按「用户浏览项目」解析，
 * 两者不同时按浏览项目取 diff 会报 `file not found`。这里把对话项目显式传给 diff
 * 视图，并把浏览项目切过去，让文件树、Git 状态与对比内容保持一致。
 * 用动态 import 与消息里引用 chip 的写法保持一致，避免与 uiStore 形成循环依赖。
 */
export async function openDiffInWorkspace(file: FileDisplay): Promise<void> {
  const [{ useUiStore }, { useFileStore }, { currentConversationProjectId }] =
    await Promise.all([
      import("../../stores/uiStore"),
      import("../../stores/fileStore"),
      import("../../lib/workspaceProject"),
    ]);
  const ui = useUiStore.getState();
  const chatProjectId = currentConversationProjectId();
  // 先记返回视图（此刻还在对话里，关掉 diff 能回到 Agent），再切视图。
  // 同时带上本轮 hunk：文件若已提交，HEAD↔工作区没有差异，靠它兜底仍能看到本轮改动。
  ui.openGitDiff(file.path, chatProjectId, file);
  if (chatProjectId && chatProjectId !== useFileStore.getState().projectId) {
    try {
      await useFileStore.getState().setProject(chatProjectId);
    } catch {
      // 切换浏览项目失败不阻断：diff 已按对话项目解析，内容仍然正确。
    }
  }
  await ui.setView("workspace");
}

export function ArtifactPanel({ changes }: { changes: FileChange[] }) {
  const t = useT();
  const [expandedPath, setExpandedPath] = useState<string | null>(null);
  const [showAll, setShowAll] = useState(false);

  if (changes.length === 0) return null;

  const visible = showAll ? changes : changes.slice(0, DEFAULT_VISIBLE);
  const hidden = changes.length - visible.length;
  const totals = changes.reduce(
    (acc, file) => ({ added: acc.added + file.added, removed: acc.removed + file.removed }),
    { added: 0, removed: 0 },
  );

  return (
    <section
      className="w-full rounded-lg border border-outline-variant/40 bg-surface overflow-hidden shadow-sm"
      aria-label={t("agent.artifacts.label")}
    >
      <header className="flex items-center gap-2 px-3 py-2 bg-surface-container/40 border-b border-outline-variant/30 text-xs">
        <Shapes size={13} className="shrink-0 text-secondary" />
        <span className="font-semibold text-on-surface">
          {t("agent.artifacts.title", { count: changes.length })}
        </span>
        <span className="font-mono text-[10px]">
          <span className="text-primary">+{totals.added}</span>
          {totals.removed > 0 && <span className="text-error ml-1">-{totals.removed}</span>}
        </span>
      </header>

      <ul className="divide-y divide-outline-variant/15">
        {visible.map((file) => {
          const expanded = expandedPath === file.path;
          return (
            <li key={file.path}>
              <div className="flex items-center gap-2 px-3 py-1.5 hover:bg-surface-container/40">
                <button
                  type="button"
                  onClick={() => setExpandedPath(expanded ? null : file.path)}
                  aria-label={t("agent.artifacts.toggle_file")}
                  aria-expanded={expanded}
                  className="flex-1 min-w-0 flex items-center gap-2 text-left"
                >
                  <ChevronDown
                    size={12}
                    className={`shrink-0 text-on-surface-variant/50 transition-transform ${expanded ? "rotate-180" : ""}`}
                  />
                  <span
                    className="min-w-0 truncate font-mono text-[11px] text-on-surface"
                    title={file.path}
                  >
                    {file.path}
                  </span>
                </button>
                {file.created && (
                  <span className="shrink-0 rounded-full border border-primary/30 bg-primary/10 px-1.5 py-0.5 text-[10px] text-primary">
                    {t("agent.artifacts.created")}
                  </span>
                )}
                {file.writes > 1 && (
                  <span className="shrink-0 text-[10px] text-on-surface-variant/60">
                    {t("agent.artifacts.writes", { count: file.writes })}
                  </span>
                )}
                <DiffStat file={file} />
                <button
                  type="button"
                  onClick={() => void openDiffInWorkspace(file)}
                  aria-label={t("agent.artifacts.open_in_workspace")}
                  title={t("agent.artifacts.open_in_workspace")}
                  className="shrink-0 rounded p-0.5 text-on-surface-variant/60 hover:text-primary hover:bg-primary/10"
                >
                  <FolderOpen size={12} />
                </button>
              </div>
              {expanded && (
                <div className="px-3 pb-2">
                  <FileDiffView file={file} />
                </div>
              )}
            </li>
          );
        })}
      </ul>

      {hidden > 0 && (
        <button
          type="button"
          onClick={() => setShowAll(true)}
          className="w-full border-t border-outline-variant/20 px-3 py-1.5 text-left text-[11px] text-on-surface-variant hover:bg-surface-container/40"
        >
          {t("agent.artifacts.more", { count: hidden })}
        </button>
      )}
    </section>
  );
}
