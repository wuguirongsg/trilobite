import {
  ChevronDown,
  ClipboardPaste,
  Copy,
  ExternalLink,
  FilePlus,
  FileText,
  FolderPlus,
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
import { nextEntryName } from "./entryName";

/** 条目的父目录（工作区根为 ""）。 */
function parentDirOf(relativePath: string): string {
  const index = relativePath.lastIndexOf("/");
  return index < 0 ? "" : relativePath.slice(0, index);
}

/** 目标是否是可编辑元素（此时保留原生文本粘贴，不拦截，REQ-131）。 */
function isEditableElement(target: EventTarget | null): boolean {
  const element = target as HTMLElement | null;
  if (!element) return false;
  const tag = element.tagName?.toLowerCase();
  return tag === "input" || tag === "textarea" || tag === "select" || element.isContentEditable;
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
      className="w-full rounded-md border border-primary/45 bg-surface px-1.5 py-0.5 text-base text-on-surface outline-none"
      aria-label="new name"
    />
  );
}

function TreeNode({
  entry,
  depth,
  renamingPath,
  creating,
  defaultCreateName,
  onContextMenu,
  onSubmitRename,
  onCancelRename,
  onTargetDir,
  onSubmitCreate,
  onCancelCreate,
}: {
  entry: WorkspaceEntry;
  depth: number;
  renamingPath: string | null;
  creating: { dir: string; kind: "file" | "dir" } | null;
  defaultCreateName: (dir: string, kind: "file" | "dir") => string;
  onContextMenu: (event: React.MouseEvent, entry: WorkspaceEntry) => void;
  onSubmitRename: (entry: WorkspaceEntry, value: string) => void;
  onCancelRename: () => void;
  onTargetDir: (dir: string) => void;
  onSubmitCreate: (dir: string, kind: "file" | "dir", name: string) => void;
  onCancelCreate: () => void;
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
          className={`flex items-center gap-1.5 w-full px-2 py-1 rounded-md text-left text-base hover:bg-surface-container transition-colors ${
            entry.ignored ? "text-on-surface-variant opacity-70" : "text-on-surface"
          }`}
          style={{ paddingLeft: 8 + depth * 12 }}
          onClick={() => {
            setExpanded((v) => !v);
            onTargetDir(entry.relativePath);
          }}
          onContextMenu={(event) => onContextMenu(event, entry)}
        >
          <ChevronDown
            size={15}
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
                creating={creating}
                defaultCreateName={defaultCreateName}
                onContextMenu={onContextMenu}
                onSubmitRename={onSubmitRename}
                onCancelRename={onCancelRename}
                onTargetDir={onTargetDir}
                onSubmitCreate={onSubmitCreate}
                onCancelCreate={onCancelCreate}
              />
            ))}
            {creating && creating.dir === entry.relativePath ? (
              <div className="py-0.5" style={{ paddingLeft: 8 + (depth + 1) * 12 }}>
                <RenameInput
                  initial={defaultCreateName(entry.relativePath, creating.kind)}
                  onSubmit={(value) => onSubmitCreate(entry.relativePath, creating.kind, value)}
                  onCancel={onCancelCreate}
                />
              </div>
            ) : null}
          </div>
        )}
      </div>
    );
  }

  return (
    <button
      type="button"
      className={`flex items-center justify-between w-full px-2 py-1 rounded-md text-left text-base transition-all ${
        selected
          ? "bg-primary/10 text-primary font-medium border border-primary/30 glow-green-sm my-0.5"
          : entry.ignored
            ? "text-on-surface-variant opacity-70 hover:bg-surface-container"
            : "text-on-surface hover:bg-surface-container"
      }`}
      data-entry-kind="file"
      style={{ paddingLeft: 8 + depth * 12 }}
      onClick={() => {
        onTargetDir(parentDirOf(entry.relativePath));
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
  const root = childrenByDir[""] ?? [];

  const [menu, setMenu] = useState<{ x: number; y: number; entry: WorkspaceEntry | null } | null>(null);
  const [renamingPath, setRenamingPath] = useState<string | null>(null);
  const [pendingDelete, setPendingDelete] = useState<WorkspaceEntry | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  // REQ-131：就地新建（空文本文件 / 文件夹）的目标目录与类型。
  const [creating, setCreating] = useState<{ dir: string; kind: "file" | "dir" } | null>(null);
  // REQ-131：Cmd+V 的落点 —— 最近一次点击/右键的目录，缺省为工作区根。
  const [activeDir, setActiveDir] = useState("");
  const activeDirRef = useRef(activeDir);
  activeDirRef.current = activeDir;
  const pasteLockRef = useRef(0);
  // REQ-131：承接系统「粘贴」动作的非可编辑焦点落点（见 handleSinkPaste）。
  const pasteSinkRef = useRef<HTMLTextAreaElement | null>(null);

  useEffect(() => {
    if (projectId === null) return;
    if (!childrenByDir[""] && !treeError) void loadDir("");
  }, [childrenByDir, treeError, loadDir, projectId]);

  useEffect(() => {
    setMenu(null);
    setRenamingPath(null);
    setPendingDelete(null);
    setActionError(null);
    setCreating(null);
    setActiveDir("");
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

  /**
   * REQ-131：粘贴优先级 —— 系统剪贴板里有文件时用它（用户刚在 Finder 里复制），
   * 否则回落到文件树内部剪贴板（条目剪切/复制）。
   */
  const pasteInto = useCallback(
    (targetDir: string) => {
      const store = useFileStore.getState();
      void run(async () => {
        const external = await store.pasteFromSystemClipboard(targetDir);
        if (external.length > 0) return;
        if (store.clipboard) {
          await store.pasteEntry(targetDir);
          return;
        }
        throw new Error("clipboard has no files");
      });
    },
    [run],
  );

  /** 新建时的默认名，按当前目录已有条目自动避重。 */
  const defaultCreateName = useCallback(
    (dir: string, kind: "file" | "dir") => {
      const existing = (useFileStore.getState().childrenByDir[dir] ?? []).map(
        (entry) => entry.name,
      );
      const base =
        kind === "file"
          ? t("workspace_fs.new_file_default")
          : t("workspace_fs.new_folder_default");
      return nextEntryName(existing, base);
    },
    [t],
  );

  const submitCreate = useCallback(
    (dir: string, kind: "file" | "dir", name: string) => {
      setCreating(null);
      void run(async () => {
        const relative = await useFileStore.getState().createEntry(dir, kind, name);
        if (kind === "file") await useFileStore.getState().openFile(relative);
      });
    },
    [run],
  );

  // REQ-131：所有粘贴入口都走这里；keydown 与 paste 可能先后到达，300ms 内只执行一次。
  const triggerSystemPaste = useCallback(() => {
    const now = Date.now();
    if (now - pasteLockRef.current < 300) return;
    pasteLockRef.current = now;
    pasteInto(activeDirRef.current);
  }, [pasteInto]);

  // REQ-131：macOS 的 Cmd+V 由应用菜单的「粘贴」转发给焦点元素，焦点不在可编辑元素时
  // WebKit 不会派发 DOM paste 事件。这里让一个不可见的 textarea 接管文件树的焦点，
  // 系统粘贴就一定会落到它身上，再由 onPaste 转成「粘贴文件」。
  const focusPasteSink = useCallback(() => {
    window.requestAnimationFrame(() => {
      const sink = pasteSinkRef.current;
      if (!sink) return;
      // 已经聚焦在输入框（比如刚打开的新建命名框）时不要抢走焦点。
      if (document.activeElement && isEditableElement(document.activeElement)) return;
      if (document.activeElement !== sink) sink.focus({ preventScroll: true });
    });
  }, []);

  const handleSinkPaste = useCallback(
    (event: React.ClipboardEvent<HTMLTextAreaElement>) => {
      event.preventDefault();
      event.currentTarget.value = "";
      triggerSystemPaste();
    },
    [triggerSystemPaste],
  );

  const handleTreeMouseDown = useCallback(
    (event: React.MouseEvent) => {
      if (isEditableElement(event.target)) return;
      // 点文件条目是要打开它，别抢走编辑器焦点。
      const element = event.target as HTMLElement | null;
      if (element?.closest('[data-entry-kind="file"]')) return;
      focusPasteSink();
    },
    [focusPasteSink],
  );

  // REQ-131：文件树内 Cmd/Ctrl+V 粘贴系统剪贴板里的文件/文件夹；
  // 焦点在输入框、编辑器或其它可编辑元素时不拦截，保留原生文本粘贴。
  useEffect(() => {
    if (projectId === null) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (!(event.metaKey || event.ctrlKey) || event.altKey || event.shiftKey) return;
      if (event.key.toLowerCase() !== "v") return;
      if (isEditableElement(event.target)) return;
      event.preventDefault();
      triggerSystemPaste();
    };
    const onPaste = (event: ClipboardEvent) => {
      if (isEditableElement(event.target)) return;
      event.preventDefault();
      triggerSystemPaste();
    };
    window.addEventListener("keydown", onKeyDown);
    document.addEventListener("paste", onPaste);
    return () => {
      window.removeEventListener("keydown", onKeyDown);
      document.removeEventListener("paste", onPaste);
    };
  }, [projectId, triggerSystemPaste]);

  const openMenu = (event: React.MouseEvent, entry: WorkspaceEntry | null) => {
    event.preventDefault();
    event.stopPropagation();
    setActiveDir(
      entry ? (entry.kind === "dir" ? entry.relativePath : parentDirOf(entry.relativePath)) : "",
    );
    setMenu({ x: event.clientX, y: event.clientY, entry });
  };

  const menuItems = (entry: WorkspaceEntry | null): FileMenuItem[] => {
    const store = useFileStore.getState();
    // 目录条目作用于自身，文件条目作用于所在目录，空白处作用于工作区根。
    const targetDir = entry
      ? entry.kind === "dir"
        ? entry.relativePath
        : parentDirOf(entry.relativePath)
      : "";
    const items: FileMenuItem[] = [
      {
        id: "new-file",
        label: t("workspace_fs.menu_new_file"),
        icon: <FilePlus size={13} />,
        onSelect: () => setCreating({ dir: targetDir, kind: "file" }),
      },
      {
        id: "new-folder",
        label: t("workspace_fs.menu_new_folder"),
        icon: <FolderPlus size={13} />,
        onSelect: () => setCreating({ dir: targetDir, kind: "dir" }),
      },
      {
        id: "paste",
        label: t("workspace_fs.menu_paste"),
        icon: <ClipboardPaste size={13} />,
        onSelect: () => pasteInto(targetDir),
      },
    ];
    if (!entry) return items;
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

  /** 把宿主错误码翻成可读文案（其余错误原样展示）。 */
  const errorText = (error: string) => {
    if (error === "clipboard has no files") return t("workspace_fs.clipboard_empty");
    if (error === "exists") return t("workspace_fs.exists_error");
    return error;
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
      className="app-file-tree-scroll flex-1 overflow-y-auto pl-2 pr-1 min-h-0 pb-4"
      onMouseDownCapture={handleTreeMouseDown}
      onContextMenu={(event) => openMenu(event, null)}
    >
      {/* REQ-131：接管文件树焦点，让系统「粘贴」一定派发到可编辑元素上。 */}
      <textarea
        ref={pasteSinkRef}
        aria-hidden="true"
        tabIndex={-1}
        defaultValue=""
        onPaste={handleSinkPaste}
        className="pointer-events-none absolute h-px w-px resize-none border-0 p-0 opacity-0"
        style={{ left: -9999, top: 0 }}
      />
      {actionError ? (
        <button
          type="button"
          onClick={() => setActionError(null)}
          className="mb-2 w-full rounded-lg bg-error/10 px-2.5 py-1.5 text-left text-xs text-error"
        >
          {t("workspace_fs.op_failed", { error: errorText(actionError) })}
        </button>
      ) : null}
      {root.map((entry) => (
        <TreeNode
          key={entry.relativePath}
          entry={entry}
          depth={0}
          renamingPath={renamingPath}
          creating={creating}
          defaultCreateName={defaultCreateName}
          onContextMenu={openMenu}
          onSubmitRename={submitRename}
          onCancelRename={() => setRenamingPath(null)}
          onTargetDir={setActiveDir}
          onSubmitCreate={submitCreate}
          onCancelCreate={() => setCreating(null)}
        />
      ))}
      {creating && creating.dir === "" ? (
        <div className="py-0.5" style={{ paddingLeft: 8 }}>
          <RenameInput
            initial={defaultCreateName("", creating.kind)}
            onSubmit={(value) => submitCreate("", creating.kind, value)}
            onCancel={() => setCreating(null)}
          />
        </div>
      ) : null}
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
