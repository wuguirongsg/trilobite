import { ChevronDown } from "lucide-react";
import { useEffect, useState } from "react";
import { FileIcon, FolderIcon, IconThemeProvider } from "react-material-icon-theme";
import { useFileStore } from "../../stores/fileStore";
import { useThemeStore } from "../../stores/themeStore";
import { useUiStore } from "../../stores/uiStore";
import { useT } from "../../i18n";
import type { WorkspaceEntry } from "../../types";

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
          className="flex items-center gap-1.5 w-full px-2 py-1 rounded-md text-left text-[13px] text-on-surface hover:bg-surface-container"
          style={{ paddingLeft: 8 + depth * 12 }}
          onClick={() => setExpanded((v) => !v)}
        >
          <ChevronDown
            size={12}
            className={`flex-shrink-0 text-on-surface-variant/50 transition-transform ${expanded ? "" : "-rotate-90"}`}
          />
          <FolderIcon folderName={entry.name} isOpen={expanded} size={16} className="flex-shrink-0" />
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
      className={`flex items-center gap-1.5 w-full px-2 py-1 rounded-md text-left text-[13px] ${
        selected ? "text-primary" : "text-on-surface hover:bg-surface-container"
      }`}
      style={{
        paddingLeft: 8 + depth * 12,
        backgroundColor: selected
          ? "color-mix(in srgb, var(--ink-primary) 10%, transparent)"
          : undefined,
      }}
      onClick={() => {
        void setView("workspace");
        void openFile(entry.relativePath, entry.size);
      }}
    >
      <FileIcon fileName={entry.name} size={16} className="flex-shrink-0" />
      <span className="truncate">{entry.name}</span>
    </button>
  );
}

export function FileTree() {
  const t = useT();
  const resolved = useThemeStore((s) => s.resolved);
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
    <IconThemeProvider
      key={resolved}
      initialConfig={{ iconPack: "react", folderTheme: "specific", lightTheme: resolved === "light" }}
    >
      <div className="flex-1 overflow-y-auto px-2 min-h-0 pb-4">
        {root.map((entry) => (
          <TreeNode key={entry.relativePath} entry={entry} depth={0} />
        ))}
      </div>
    </IconThemeProvider>
  );
}
