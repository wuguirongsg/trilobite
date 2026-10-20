import {
  ChevronDown,
  ClipboardPaste,
  Copy,
  ExternalLink,
  FileText,
  Link2,
  Pencil,
  Scissors,
  Trash2,
} from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { useFileStore } from "../../stores/fileStore";
import { useUiStore } from "../../stores/uiStore";
import { useT } from "../../i18n";
import type { WorkspaceEntry } from "../../types";
import { ConfirmDialog } from "../ConfirmDialog";
import { FileEntryMenu, type FileMenuItem } from "./FileEntryMenu";
import { FileKindIcon } from "./FileKindIcon";

/** 条目的父目录（工作区根为 ""）。 */
function parentDirOf(relativePath: string): string {
  const index = relativePath.lastIndexOf("/");
  return index < 0 ? "" : relativePath.slice(0, index);
}

/** 内联重命名输入框：回车提交、Esc 取消、失焦提交（空名或未改动视为取消）。 */
function RenameInput({
  initial,
  onSubmit,
  onCancel,
}: {
  initial: string;
  onSubmit: (value: string) => void;
  onCancel: () => void;
}) {
  const doneRef = useRef(false);
  const finish = (value: string) => {
    if (doneRef.current) return;
    doneRef.current = true;
    const trimmed = value.trim();
    if (!trimmed || trimmed === initial) onCancel();
    else onSubmit(trimmed);
  };
  return (
    <input
      autoFocus
      defaultValue={initial}
      onFocus={(event) => event.currentTarget.select()}
      onKeyDown={(event) => {
        if (event.key === "Enter") {
          event.preventDefault();
          finish(event.currentTarget.value);
        } else if (event.key === "Escape") {
          event.preventDefault();
          doneRef.current = true;
          onCancel();
        }
      }}
      onBlur={(event) => finish(event.currentTarget.value)}
      className="w-full rounded-md border border-primary/45 bg-surface px-1.5 py-0.5 text-sm text-on-surface outline-none"
      aria-label="new name"
    />
  );
}

function TreeNode({
  entry,
  depth,
  renamingPath,
  onContextMenu,
  onSubmitRename,
  onCancelRename,
}: {
  entry: WorkspaceEntry;
  depth: number;
  renamingPath: string | null;
  onContextMenu: (event: React.MouseEvent, entry: WorkspaceEntry) => void;
  onSubmitRename: (entry: WorkspaceEntry, value: string) => void;
  onCancelRename: () => void;
}) {
  const { childrenByDir, loadDir, openFile, current } = useFileStore();
  const setView = useUiStore((s) => s.setView);
  const [expanded, setExpanded] = useState(false);
  const selected = current?.relativePath === entry.relativePath;

  useEffect(() => {
    if (entry.kind === "dir" && expanded && !childrenByDir[entry.relativePath]) {
      void loadDir(entry.relativePath);
    }
  }, [expanded, entry.kind, entry.relativePath, childrenByDir, loadDir]);

  if (renamingPath === entry.relativePath) {
    return (
      <div className="py-0.5" style={{ paddingLeft: 8 + depth * 12 }}>
        <RenameInput
          initial={entry.name}
          onSubmit={(value) => onSubmitRename(entry, value)}
          onCancel={onCancelRename}
        />
      </div>
    );
  }

  if (entry.kind === "dir") {
    const kids = childrenByDir[entry.relativePath];
    return (
      <div>
        <button
          type="button"
          className={`flex items-center gap-1.5 w-full px-2 py-1 rounded-md text-left text-sm hover:bg-surface-container transition-colors ${
            entry.ignored ? "text-on-surface-variant opacity-70" : "text-on-surface"
          }`}
          style={{ paddingLeft: 8 + depth * 12 }}
          onClick={() => setExpanded((v) => !v)}
          onContextMenu={(event) => onContextMenu(event, entry)}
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
              <TreeNode
                key={child.relativePath}
                entry={child}
                depth={depth + 1}
                renamingPath={renamingPath}
                onContextMenu={onContextMenu}
                onSubmitRename={onSubmitRename}
                onCancelRename={onCancelRename}
              />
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
          : entry.ignored
            ? "text-on-surface-variant opacity-70 hover:bg-surface-container"
            : "text-on-surface hover:bg-surface-container"
      }`}
      style={{ paddingLeft: 8 + depth * 12 }}
      onClick={() => {
        void setView("workspace");
        void openFile(entry.relativePath, entry.size);
      }}
      onContextMenu={(event) => onContextMenu(event, entry)}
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

/**
 * 工作区文件树（含右键菜单：重命名 / 删除 / 剪切 / 复制 / 粘贴 / 复制路径 /
 * 在 Finder 中打开，REQ-96）。
 */
export function FileTree() {
  const t = useT();
  const { childrenByDir, treeError, loadDir, projectId } = useFileStore();
  const clipboard = useFileStore((s) => s.clipboard);
  const root = childrenByDir[""] ?? [];

  const [menu, setMenu] = useState<{ x: number; y: number; entry: WorkspaceEntry | null } | null>(null);
  const [renamingPath, setRenamingPath] = useState<string | null>(null);
  const [pendingDelete, setPendingDelete] = useState<WorkspaceEntry | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  useEffect(() => {
    if (projectId === null) return;
    if (!childrenByDir[""] && !treeError) void loadDir("");
  }, [childrenByDir, treeError, loadDir, projectId]);

  useEffect(() => {
    setMenu(null);
    setRenamingPath(null);
    setPendingDelete(null);
    setActionError(null);
  }, [projectId]);

  const run = useCallback(async (action: () => Promise<unknown>) => {
    try {
      setActionError(null);
      await action();
    } catch (e) {
      setActionError(e instanceof Error ? e.message : String(e));
    }
  }, []);

  const submitRename = useCallback(
    (entry: WorkspaceEntry, value: string) => {
      setRenamingPath(null);
      void run(() => useFileStore.getState().renameEntry(entry.relativePath, value));
    },
    [run],
  );

  const openMenu = (event: React.MouseEvent, entry: WorkspaceEntry | null) => {
    event.preventDefault();
    event.stopPropagation();
    setMenu({ x: event.clientX, y: event.clientY, entry });
  };

  const menuItems = (entry: WorkspaceEntry | null): FileMenuItem[] => {
    const items: FileMenuItem[] = [];
    const store = useFileStore.getState();
    if (!entry) {
      if (clipboard) {
        items.push({
          id: "paste-root",
          label: t("workspace_fs.menu_paste"),
          icon: <ClipboardPaste size={13} />,
          onSelect: () => void run(() => store.pasteEntry("")),
        });
      }
      return items;
    }
    // 目录粘贴进自身，文件粘贴进所在目录。
    const pasteTarget =
      entry.kind === "dir" ? entry.relativePath : parentDirOf(entry.relativePath);
    items.push(
      {
        id: "rename",
        label: t("workspace_fs.menu_rename"),
        icon: <Pencil size={13} />,
        onSelect: () => setRenamingPath(entry.relativePath),
      },
      {
        id: "delete",
        label: t("workspace_fs.menu_delete"),
        icon: <Trash2 size={13} />,
        danger: true,
        onSelect: () => setPendingDelete(entry),
      },
      {
        id: "cut",
        label: t("workspace_fs.menu_cut"),
        icon: <Scissors size={13} />,
        onSelect: () => store.putToClipboard("cut", entry.relativePath),
      },
      {
        id: "copy",
        label: t("workspace_fs.menu_copy"),
        icon: <Copy size={13} />,
        onSelect: () => store.putToClipboard("copy", entry.relativePath),
      },
    );
    if (clipboard) {
      items.push({
        id: "paste",
        label: t("workspace_fs.menu_paste"),
        icon: <ClipboardPaste size={13} />,
        onSelect: () => void run(() => store.pasteEntry(pasteTarget)),
      });
    }
    items.push(
      {
        id: "copy-path",
        label: t("workspace_fs.menu_copy_path"),
        icon: <Link2 size={13} />,
        onSelect: () => void run(() => store.copyEntryPath(entry.relativePath)),
      },
      {
        id: "copy-relative-path",
        label: t("workspace_fs.menu_copy_relative_path"),
        icon: <FileText size={13} />,
        onSelect: () => void run(() => store.copyEntryRelativePath(entry.relativePath)),
      },
      {
        id: "reveal",
        label: t("workspace_fs.menu_reveal"),
        icon: <ExternalLink size={13} />,
        onSelect: () => void run(() => store.revealEntry(entry.relativePath)),
      },
    );
    return items;
  };

  // 尚未选择浏览项目时显示空态。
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
    <div
      className="flex-1 overflow-y-auto px-2 min-h-0 pb-4"
      onContextMenu={(event) => openMenu(event, null)}
    >
      {actionError ? (
        <button
          type="button"
          onClick={() => setActionError(null)}
          className="mb-2 w-full rounded-lg bg-error/10 px-2.5 py-1.5 text-left text-xs text-error"
        >
          {t("workspace_fs.op_failed", { error: actionError })}
        </button>
      ) : null}
      {root.map((entry) => (
        <TreeNode
          key={entry.relativePath}
          entry={entry}
          depth={0}
          renamingPath={renamingPath}
          onContextMenu={openMenu}
          onSubmitRename={submitRename}
          onCancelRename={() => setRenamingPath(null)}
        />
      ))}
      {menu ? (
        <FileEntryMenu
          x={menu.x}
          y={menu.y}
          items={menuItems(menu.entry)}
          onClose={() => setMenu(null)}
        />
      ) : null}
      {pendingDelete ? (
        <ConfirmDialog
          title={t("workspace_fs.delete_title")}
          message={t("workspace_fs.delete_body", { name: pendingDelete.name })}
          confirmLabel={t("workspace_fs.delete_confirm")}
          cancelLabel={t("workspace_fs.cancel")}
          onCancel={() => setPendingDelete(null)}
          onConfirm={() => {
            const target = pendingDelete;
            setPendingDelete(null);
            void run(() => useFileStore.getState().deleteEntry(target.relativePath));
          }}
        />
      ) : null}
    </div>
  );
}
