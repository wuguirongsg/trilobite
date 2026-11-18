import { useT, useI18n, type TFunction } from "../../i18n";
import type { FileDisplay } from "./types";

// ── 文件编辑 diff 展示（标题摘要 + 带行号/上下文的增删行） ──────────
//
// 数据来自 tool_end.display（仅前端可见，不进 LLM 上下文）。
// 不引入第三方 diff 库，自行渲染 hunk，控制 bundle 体积。

function linePrefix(kind: "context" | "add" | "del"): string {
  if (kind === "add") return "+";
  if (kind === "del") return "-";
  return " ";
}

function lineClass(kind: "context" | "add" | "del"): string {
  if (kind === "add") return "bg-primary/10 text-primary";
  if (kind === "del") return "bg-error/10 text-error";
  return "text-on-surface/70";
}

function noText(n: number | null): string {
  return n === null ? "" : String(n);
}

/**
 * 把本轮改动拼成两份可对比文本（只含 hunk 区域，不是完整文件）。
 *
 * 用途：当前文件与 HEAD 无差异时（常见于本轮改动已被提交），HEAD↔工作区对比会是
 * 两栏完全一样的内容，看起来像坏了；这里用本轮 hunk 兜底，让「这一轮改了什么」仍然可见。
 * 左侧放 ctx/del 行，右侧放 ctx/add 行，hunk 头保留以便对位。
 */
export function buildTurnDiffText(
  file: FileDisplay | null | undefined,
  t: TFunction = useI18n.getState().t,
): { original: string; modified: string } | null {
  if (!file || file.hunks.length === 0) return null;
  const original: string[] = [];
  const modified: string[] = [];
  for (const hunk of file.hunks) {
    original.push(hunk.header);
    modified.push(hunk.header);
    for (const line of hunk.lines) {
      if (line.kind === "del") {
        original.push(line.text);
      } else if (line.kind === "add") {
        modified.push(line.text);
      } else {
        original.push(line.text);
        modified.push(line.text);
      }
    }
  }
  const notes: string[] = [];
  if (file.omitted_hunks > 0) notes.push(t("agent.diff.more_hunks", { count: file.omitted_hunks }));
  if (file.truncated) notes.push(t("agent.diff.truncated"));
  if (notes.length > 0) {
    original.push(...notes);
    modified.push(...notes);
  }
  return { original: original.join("\n"), modified: modified.join("\n") };
}

export function DiffStat({ file }: { file: FileDisplay }) {
  return (
    <span className="shrink-0 text-[10px] font-mono whitespace-nowrap">
      <span className="text-primary">+{file.added}</span>
      {file.removed > 0 && <span className="text-error ml-1">-{file.removed}</span>}
    </span>
  );
}

export function FileDiffView({ file }: { file: FileDisplay }) {
  const t = useT();
  return (
    <div className="space-y-1">
      <div className="flex items-center gap-1.5 text-[10px]">
        <span className="text-on-surface truncate font-mono" title={file.path}>
          {file.path}
        </span>
        <DiffStat file={file} />
      </div>

      <div className="rounded border border-outline-variant/30 overflow-hidden">
        <div className="max-h-72 overflow-y-auto">
          <table className="w-full border-collapse font-mono text-[10px] leading-relaxed">
            <tbody>
              {file.hunks.map((_hunk, hi) => (
                <HunkRows key={hi} file={file} hunkIndex={hi} />
              ))}
            </tbody>
          </table>
          {file.truncated && (
            <div className="px-2 py-1 text-[10px] text-on-surface-variant/60 bg-surface-container/60 border-t border-outline-variant/20">
              {file.omitted_hunks > 0 && <>{t("agent.diff.remaining_hunks", { count: file.omitted_hunks })}</>}
              {file.omitted_lines > 0 && (
                <>{file.omitted_hunks > 0
                  ? t("agent.diff.omitted_lines_after", { count: file.omitted_lines })
                  : t("agent.diff.omitted_lines", { count: file.omitted_lines })}</>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

function HunkRows({ file, hunkIndex }: { file: FileDisplay; hunkIndex: number }) {
  const t = useT();
  const hunk = file.hunks[hunkIndex];
  const showHeader = hunk.header !== "" || (file.full_cover && hunkIndex === 0);
  return (
    <>
      {showHeader && (
        <tr>
          <td colSpan={3} className="px-2 py-0.5 text-[10px] text-on-surface-variant/50 bg-surface-container/60 select-none">
            {hunk.header || (file.created ? t("agent.diff.new_file") : t("agent.diff.full_overwrite"))}
          </td>
        </tr>
      )}
      {hunk.lines.map((line, li) => (
        <tr key={li} className={lineClass(line.kind)}>
          <td className="w-9 px-1 text-right text-on-surface-variant/35 select-none align-top tabular-nums">
            {noText(line.old_no)}
          </td>
          <td className="w-9 px-1 text-right text-on-surface-variant/35 select-none align-top tabular-nums">
            {noText(line.new_no)}
          </td>
          <td className="pl-1 pr-2 whitespace-pre-wrap break-all align-top">
            <span className="select-none mr-0.5 opacity-60">{linePrefix(line.kind)}</span>
            {line.text}
          </td>
        </tr>
      ))}
    </>
  );
}
