import { GitBranch, ListTree, X } from "lucide-react";
import { useUiStore } from "../../stores/uiStore";
import { useT } from "../../i18n";

function statusColor(status: string): string {
  if (status === "added" || status === "staged") return "text-primary";
  if (status === "deleted") return "text-error";
  return "text-secondary";
}

function statusMark(status: string): string {
  if (status === "added" || status === "staged") return "+";
  if (status === "deleted") return "-";
  return "~";
}

/**
 * Files 侧栏的"更改"列表：点击徽标后替换文件树，展示 git 未提交文件；
 * 点击条目在主区打开 diff 对比视图，X 或切换按钮退出回文件树。
 */
export function ChangedFilesList({ onBack }: { onBack: () => void }) {
  const t = useT();
  const gitStatus = useUiStore((s) => s.gitStatus);
  const gitDiffPath = useUiStore((s) => s.gitDiffPath);
  const openGitDiff = useUiStore((s) => s.openGitDiff);

  const files = gitStatus?.files ?? [];

  return (
    <div className="flex flex-col min-h-0 flex-1">
      <div className="px-3 py-1.5 flex items-center justify-between flex-shrink-0">
        <span className="text-[11px] font-mono flex items-center gap-1 text-on-surface-variant/80">
          <GitBranch size={11} />
          {t("sidebar.changes")}
        </span>
        <button
          type="button"
          onClick={onBack}
          className="p-0.5 rounded hover:bg-surface-container text-on-surface-variant/60 hover:text-on-surface transition-colors"
          title={t("sidebar.back_to_tree")}
        >
          <X size={13} />
        </button>
      </div>
      {files.length === 0 ? (
        <div className="px-3 py-4 text-xs text-on-surface-variant/60">
          {t("sidebar.no_changes")}
        </div>
      ) : (
        <div className="flex-1 min-h-0 overflow-y-auto text-[13px]">
          {files.map((f) => {
            const name = f.path.split("/").pop() || f.path;
            const dir = f.path.includes("/")
              ? f.path.slice(0, f.path.lastIndexOf("/"))
              : "";
            const active = gitDiffPath === f.path;
            return (
              <button
                key={f.path}
                type="button"
                onClick={() => openGitDiff(f.path)}
                className={`w-full flex items-center gap-1.5 px-3 py-1 text-left truncate transition-colors ${
                  active ? "bg-primary/10" : "hover:bg-surface-container/70"
                }`}
                title={f.path}
              >
                <ListTree
                  size={12}
                  className="flex-shrink-0 text-on-surface-variant/40"
                />
                <span className="truncate flex-shrink-0">{name}</span>
                {dir && (
                  <span className="truncate flex-1 text-[11px] text-on-surface-variant/45">
                    {dir}
                  </span>
                )}
                <span
                  className={`font-mono text-[11px] font-bold flex-shrink-0 ${statusColor(f.status)}`}
                >
                  {statusMark(f.status)}
                </span>
              </button>
            );
          })}
        </div>
      )}
    </div>
  );
}
