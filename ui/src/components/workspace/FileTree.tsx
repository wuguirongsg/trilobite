import { ChevronDown } from "lucide-react";
import { useEffect, useState } from "react";
import { useFileStore } from "../../stores/fileStore";
import { useUiStore } from "../../stores/uiStore";
import { useT } from "../../i18n";
import type { WorkspaceEntry } from "../../types";
import { FileKindIcon } from "./FileKindIcon";

function TreeNode({ entry, depth }: { entry: WorkspaceEntry; depth: number }) {
  const { childrenByDir, loadDir, openFile, current } = useFileStore();
  const setView = useUiStore((s) => s.setView);
  const [expanded, setExpanded] = useState(false);
  const selected = current?.relativePath === entry.relativePath;

  useEffect(() => {
    if (entry.kind === "dir" && expanded && !childrenByDir[entry.relativePath]) {
      void loadDir(entry.relativePath);
    }
  }, [expanded, entry.kind, entry.relativePath, childrenByDir, loadDir]);

  if (entry.kind === "dir") {
    const kids = childrenByDir[entry.relativePath];
    return (
      <div>
        <button
          type="button"
          className="flex items-center gap-1.5 w-full px-2 py-1 rounded-md text-left text-sm text-on-surface hover:bg-surface-container transition-colors"
          style={{ paddingLeft: 8 + depth * 12 }}
          onClick={() => setExpanded((v) => !v)}
        >
          <ChevronDown
            size={13}
            className={`flex-shrink-0 text-on-surface-variant/50 transition-transform ${expanded ? "" : "-rotate-90"}`}
          />
          <FileKindIcon name={entry.name} folder opened={expanded} />
          <span className="truncate">{entry.name}</span>
        </button>
        {expanded && (
          <div>
            {(kids ?? []).map((child) => (
              <TreeNode key={child.relativePath} entry={child} depth={depth + 1} />
            ))}
          </div>
        )}
      </div>
    );
  }

  return (
    <button
      type="button"
      className={`flex items-center justify-between w-full px-2 py-1 rounded-md text-left text-sm transition-all ${
        selected
          ? "bg-primary/10 text-primary font-medium border border-primary/30 glow-green-sm my-0.5"
          : "text-on-surface hover:bg-surface-container"
      }`}
      style={{ paddingLeft: 8 + depth * 12 }}
      onClick={() => {
        void setView("workspace");
        void openFile(entry.relativePath, entry.size);
      }}
    >
      <div className="flex items-center gap-1.5 truncate min-w-0">
        <FileKindIcon name={entry.name} />
        <span className="truncate">{entry.name}</span>
      </div>
      {selected && (
        <span className="w-1.5 h-1.5 rounded-full bg-primary animate-cyber-pulse flex-shrink-0 ml-1" />
      )}
    </button>
  );
}

export function FileTree() {
  const t = useT();
  const { childrenByDir, treeError, loadDir, projectId } = useFileStore();
  const root = childrenByDir[""] ?? [];

  useEffect(() => {
    if (projectId === null) return;
    if (!childrenByDir[""] && !treeError) void loadDir("");
  }, [childrenByDir, treeError, loadDir, projectId]);

  // REQ-63：未绑定项目的对话不回落到任何项目，面板显示空态。
  if (projectId === null) {
    return (
      <div className="px-3 py-4 text-xs text-on-surface-variant/70">
        <div className="font-medium text-on-surface-variant">{t("workspace_fs.unbound_title")}</div>
        <p className="mt-1 leading-relaxed">{t("workspace_fs.unbound_hint")}</p>
      </div>
    );
  }

  if (treeError) {
    return (
      <div className="px-3 py-2 text-xs text-error">
        <div>{t("workspace_fs.tree_error")}</div>
        <button type="button" className="underline mt-1" onClick={() => void loadDir("")}>
          {t("workspace_fs.retry")}
        </button>
        <div className="mt-1 text-on-surface-variant">{treeError}</div>
      </div>
    );
  }

  return (
    <div className="flex-1 overflow-y-auto px-2 min-h-0 pb-4">
      {root.map((entry) => (
        <TreeNode key={entry.relativePath} entry={entry} depth={0} />
      ))}
    </div>
  );
}
