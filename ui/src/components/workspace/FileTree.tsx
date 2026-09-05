import { ChevronDown } from "lucide-react";
import { useEffect, useState } from "react";
import { useFileStore } from "../../stores/fileStore";
import { useUiStore } from "../../stores/uiStore";
import { useT } from "../../i18n";
import type { WorkspaceEntry } from "../../types";

function getFileBadge(name: string) {
  const lower = name.toLowerCase();
  if (lower.endsWith(".md")) {
    return <span className="text-[10px] text-primary font-mono font-bold w-4 shrink-0">M↓</span>;
  }
  if (lower === ".gitignore") {
    return <span className="text-[10px] text-red-500 font-mono font-bold w-5 shrink-0">GIT</span>;
  }
  if (lower.startsWith(".") || lower.includes("config") || lower.includes("rules")) {
    return <span className="text-[10px] text-on-surface-variant/50 font-mono font-medium w-5 shrink-0">CFG</span>;
  }
  if (lower.endsWith(".rs") || lower.includes("cargo")) {
    return <span className="text-[10px] text-amber-500 font-mono font-bold w-5 shrink-0">RS</span>;
  }
  if (lower.endsWith(".ts") || lower.endsWith(".tsx")) {
    return <span className="text-[10px] text-sky-500 font-mono font-bold w-5 shrink-0">TS</span>;
  }
  if (lower.endsWith(".js") || lower.endsWith(".jsx")) {
    return <span className="text-[10px] text-red-400 font-mono font-bold w-5 shrink-0">JS</span>;
  }
  if (lower.endsWith(".yaml") || lower.endsWith(".yml")) {
    return <span className="text-[10px] text-amber-400 font-mono font-bold w-5 shrink-0">YML</span>;
  }
  if (lower.endsWith(".json") || lower.endsWith(".lock")) {
    return <span className="text-[10px] text-amber-500 font-mono font-bold w-5 shrink-0">JSON</span>;
  }
  if (lower.endsWith(".py")) {
    return <span className="text-[10px] text-sky-400 font-mono font-bold w-5 shrink-0">PY</span>;
  }
  return <span className="text-[10px] text-on-surface-variant/60 font-mono w-5 shrink-0">FILE</span>;
}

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
          className="flex items-center gap-1.5 w-full px-2 py-1 rounded text-left text-xs font-mono text-on-surface-variant hover:text-on-surface hover:bg-surface-container/50 transition-colors"
          style={{ paddingLeft: 8 + depth * 12 }}
          onClick={() => setExpanded((v) => !v)}
        >
          <ChevronDown
            size={11}
            className={`flex-shrink-0 text-on-surface-variant/50 transition-transform ${expanded ? "" : "-rotate-90"}`}
          />
          <span className="w-2 h-2 rounded-sm bg-secondary/50 mr-1 inline-block flex-shrink-0"></span>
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
      className={`flex items-center justify-between w-full px-2 py-1 rounded text-left text-xs font-mono transition-all ${
        selected
          ? "bg-primary/10 border-l-2 border-primary text-primary font-medium glow-green-sm my-0.5"
          : "text-on-surface-variant hover:text-on-surface hover:bg-surface-container/50"
      }`}
      style={{ paddingLeft: 8 + depth * 12 }}
      onClick={() => {
        void setView("workspace");
        void openFile(entry.relativePath, entry.size);
      }}
    >
      <div className="flex items-center space-x-1.5 truncate min-w-0">
        {getFileBadge(entry.name)}
        <span className="truncate">{entry.name}</span>
      </div>
      {selected && (
        <span className="w-1.5 h-1.5 rounded-full bg-primary animate-cyber-pulse flex-shrink-0 ml-1"></span>
      )}
    </button>
  );
}

export function FileTree() {
  const t = useT();
  const { childrenByDir, treeError, loadDir } = useFileStore();
  const root = childrenByDir[""] ?? [];

  useEffect(() => {
    if (!childrenByDir[""] && !treeError) void loadDir("");
  }, [childrenByDir, treeError, loadDir]);

  if (treeError) {
    return (
      <div className="px-3 py-2 text-2xs text-error">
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
