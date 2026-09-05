import {
  ArrowUpDown,
  Bot,
  ChevronDown,
  Clock,
  FileText,
  FolderPlus,
  GitCommit,
  LayoutGrid,
  Loader2,
  PenLine,
  Plus,
  RefreshCw,
  Rows3,
  UploadCloud,
} from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { listen } from "@tauri-apps/api/event";
import { api } from "../lib/tauri";
import { useNoteStore } from "../stores/noteStore";
import { useUiStore, type AppView } from "../stores/uiStore";
import { useT, type I18nKey } from "../i18n";
import type { GitFileStatus, NoteType, PageMode } from "../types";
import NewNoteTypeDialog from "./NewNoteTypeDialog";
import type { ContextMenuInfo, NoteContextMenuInfo } from "./sidebar/types";
import { buildTree } from "./sidebar/buildTree";
import { NoteContextMenu } from "./sidebar/NoteContextMenu";
import { FolderContextMenu } from "./sidebar/FolderContextMenu";
import { NewFolderInput } from "./sidebar/NewFolderInput";
import { NoteItem } from "./sidebar/NoteItem";
import { TagFilterBar } from "./sidebar/TagFilterBar";
import { FolderItem } from "./sidebar/FolderItem";
import {
  areAllExpanded,
  collectFolderPaths,
  folderStorageKey,
  readExpandedPaths,
  setAllExpanded,
} from "./sidebar/folderExpand";
import { VaultSwitcher } from "./sidebar/VaultSwitcher";

const NAV: { id: AppView; labelKey: I18nKey; icon: React.ElementType }[] = [
  { id: "workspace", labelKey: "nav.workspace", icon: PenLine },
  { id: "gallery", labelKey: "nav.gallery", icon: LayoutGrid },
  { id: "projects", labelKey: "nav.projects", icon: Rows3 },
  { id: "agent", labelKey: "nav.agent", icon: Bot },
  { id: "git", labelKey: "nav.git", icon: Clock },
];

// ─── Sidebar ──────────────────────────────────────────────────
export default function Sidebar() {
  const t = useT();
  const { view, setView, sidebarPinned } = useUiStore();
  const [sidebarHovered, setSidebarHovered] = useState(false);
  const sidebarExpanded = sidebarPinned || sidebarHovered;

  useEffect(() => {
    if (sidebarPinned) setSidebarHovered(false);
  }, [sidebarPinned]);

  // 当 unpinned 时，鼠标靠近左边缘触发展开
  useEffect(() => {
    if (sidebarPinned) return;
    const onMouseMove = (e: MouseEvent) => {
      setSidebarHovered((expanded) => {
        if (e.clientX <= 14) return true;
        if (e.clientX > 260) return false;
        return expanded;
      });
    };
    document.addEventListener("mousemove", onMouseMove);
    return () => document.removeEventListener("mousemove", onMouseMove);
  }, [sidebarPinned]);
  const {
    gitStatus,
    refreshGitStatus,
    hasRemote,
    refreshRemoteStatus,
    openCommitDialog,
    syncGit,
    syncing,
  } = useUiStore();
  const { notes, currentNote, loading, loadNotes, openNote, newNote, deleteNote } =
    useNoteStore();
  const [expandedPaths, setExpandedPaths] = useState<Set<string>>(() => new Set());
  const [syncMsg, setSyncMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [selectedTags, setSelectedTags] = useState<Set<string>>(new Set());
  const [sortMode, setSortMode] = useState<"updated" | "title_az" | "title_za">("updated");
  const [folderCtxMenu, setFolderCtxMenu] = useState<ContextMenuInfo | null>(null);
  const [noteCtxMenu, setNoteCtxMenu] = useState<NoteContextMenuInfo | null>(null);
  const [createMenuOpen, setCreateMenuOpen] = useState(false);
  const createMenuRef = useRef<HTMLDivElement>(null);
  const statusTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const [newNoteDialog, setNewNoteDialog] = useState<{ folder: string } | null>(null);

  const showStatus = (ok: boolean, text: string, timeoutMs = 4000) => {
    if (statusTimerRef.current) {
      clearTimeout(statusTimerRef.current);
      statusTimerRef.current = null;
    }
    setSyncMsg({ ok, text });
    if (timeoutMs > 0) {
      statusTimerRef.current = setTimeout(() => {
        setSyncMsg(null);
        statusTimerRef.current = null;
      }, timeoutMs);
    }
  };

  const handleNoteContextMenu = (noteId: string, x: number, y: number, noteTitle: string) => {
    const menuWidth = 200;
    const safeX = x + menuWidth > window.innerWidth ? x - menuWidth : x;
    setFolderCtxMenu(null);
    const noteType = notes.find((n) => n.id === noteId)?.note_type;
    setNoteCtxMenu({ x: safeX, y, noteId, noteTitle, noteType });
  };
  const [newFolderTarget, setNewFolderTarget] = useState<string | null>(null);
  const [knownFolders, setKnownFolders] = useState<string[]>([]);

  // ── 重命名文件夹状态
  const [renamingFolder, setRenamingFolder] = useState<string | null>(null);

  const handleRenameFolderConfirm = async (oldPath: string, newName: string) => {
    setRenamingFolder(null);
    try {
      await api.renameFolder(oldPath, newName);
      await loadNotes();
      refreshFolders();
    } catch (e) {
      showStatus(false, `重命名失败：${String(e)}`);
    }
  };

  // ── 鼠标拖拽状态（替代 HTML5 DnD，解决 WebKit/Tauri dragover 不触发问题）
  const dragRef = useRef<{ noteId: string; title: string } | null>(null);
  const dragFolderRef = useRef<{ folderPath: string; name: string } | null>(null);
  const dragStartPosRef = useRef<{ x: number; y: number } | null>(null);
  const isDraggingRef = useRef(false);
  const hoverFolderRef = useRef<string | null>(null);
  const [dragGhost, setDragGhost] = useState<{ x: number; y: number; title: string } | null>(null);
  const [dragHoverFolder, setDragHoverFolder] = useState<string | null>(null);
  const handleDropNoteRef = useRef<(noteId: string, folderPath: string) => void>(() => {});
  const handleDropFolderRef = useRef<(folderPath: string, targetParent: string) => void>(() => {});
  const tagOptions = useMemo(() => {
    const counts = new Map<string, number>();
    notes.forEach((note) =>
      note.tags.forEach((tag) => counts.set(tag, (counts.get(tag) ?? 0) + 1))
    );
    return Array.from(counts, ([name, count]) => ({ name, count })).sort(
      (a, b) => b.count - a.count || a.name.localeCompare(b.name, "zh")
    );
  }, [notes]);

  const filteredSortedNotes = useMemo(() => {
    const arr = (selectedTags.size === 0
      ? notes
      : notes.filter((n) => n.tags.some((tag) => selectedTags.has(tag)))
    ).slice();
    if (sortMode === "title_az") arr.sort((a, b) => a.title.localeCompare(b.title, "zh"));
    else if (sortMode === "title_za") arr.sort((a, b) => b.title.localeCompare(a.title, "zh"));
    else arr.sort((a, b) => new Date(b.updated_at).getTime() - new Date(a.updated_at).getTime());
    return arr;
  }, [notes, selectedTags, sortMode]);

  const handleToggleTag = (tag: string) => {
    setSelectedTags((prev) => {
      const next = new Set(prev);
      if (next.has(tag)) next.delete(tag);
      else next.add(tag);
      return next;
    });
  };

  const cycleSortMode = () => {
    setSortMode((prev) =>
      prev === "updated" ? "title_az" : prev === "title_az" ? "title_za" : "updated"
    );
  };

  const sortLabel = sortMode === "title_az" ? "A-Z" : sortMode === "title_za" ? "Z-A" : "时间";

  const handleFolderContextMenu = (folderPath: string, x: number, y: number) => {
    console.log("[ctxMenu] handleFolderContextMenu folderPath=", folderPath, "pos=", x, y);
    const menuWidth = 160;
    const safeX = x + menuWidth > window.innerWidth ? x - menuWidth : x;
    setFolderCtxMenu({ x: safeX, y, folderPath });
  };

  const handleDropNote = async (noteId: string, folderPath: string) => {
    try {
      await api.moveNote(noteId, folderPath);
      await loadNotes();
    } catch (e) {
      setSyncMsg({ ok: false, text: `移动失败：${String(e)}` });
      setTimeout(() => setSyncMsg(null), 3000);
    }
  };

  const handleDropFolder = async (folderPath: string, targetParent: string) => {
    try {
      await api.moveFolder(folderPath, targetParent);
      await loadNotes();
      refreshFolders();
    } catch (e) {
      setSyncMsg({ ok: false, text: `移动失败：${String(e)}` });
      setTimeout(() => setSyncMsg(null), 3000);
    }
  };

  // 保持 ref 与最新处理器同步（避免 effect 闭包过期）
  useEffect(() => { handleDropNoteRef.current = handleDropNote; });
  useEffect(() => { handleDropFolderRef.current = handleDropFolder; });

  // 全局 mousemove + mouseup，实现跨元素拖拽检测
  useEffect(() => {
    const onMouseMove = (e: MouseEvent) => {
      const dragging = dragRef.current ?? dragFolderRef.current;
      if (!dragging || !dragStartPosRef.current) return;
      const dx = e.clientX - dragStartPosRef.current.x;
      const dy = e.clientY - dragStartPosRef.current.y;
      // 超过 5px 才进入真正的拖拽状态
      if (!isDraggingRef.current && Math.hypot(dx, dy) < 5) return;
      isDraggingRef.current = true;

      const ghostTitle = dragRef.current
        ? dragRef.current.title
        : (dragFolderRef.current?.name ?? "文件夹");
      setDragGhost({ x: e.clientX + 14, y: e.clientY + 12, title: ghostTitle });

      // 通过 elementsFromPoint 检测鼠标下方的文件夹（ghost 必须 pointer-events:none）
      const els = document.elementsFromPoint(e.clientX, e.clientY);
      let fp: string | null = null;
      for (const el of els) {
        const p = (el as HTMLElement).dataset?.folderPath;
        if (p !== undefined) { fp = p; break; }
      }
      if (fp !== hoverFolderRef.current) {
        hoverFolderRef.current = fp;
        setDragHoverFolder(fp);
      }
    };

    const onMouseUp = () => {
      // hoverFolderRef.current 为 "" 表示拖到根目录（空字符串合法），用 !== null 判断
      if (isDraggingRef.current && hoverFolderRef.current !== null) {
        if (dragRef.current) {
          handleDropNoteRef.current(dragRef.current.noteId, hoverFolderRef.current);
        } else if (dragFolderRef.current) {
          const { folderPath } = dragFolderRef.current;
          const target = hoverFolderRef.current;
          // 不能移入自身或子目录
          if (target !== folderPath && !target.startsWith(`${folderPath}/`)) {
            handleDropFolderRef.current(folderPath, target);
          }
        }
      }
      dragRef.current = null;
      dragFolderRef.current = null;
      dragStartPosRef.current = null;
      isDraggingRef.current = false;
      hoverFolderRef.current = null;
      setDragGhost(null);
      setDragHoverFolder(null);
    };

    window.addEventListener("mousemove", onMouseMove);
    window.addEventListener("mouseup", onMouseUp);
    return () => {
      window.removeEventListener("mousemove", onMouseMove);
      window.removeEventListener("mouseup", onMouseUp);
    };
  }, []); // 空依赖，全部走 ref 访问，避免闭包过期

  // 拖拽时改变全局 cursor
  useEffect(() => {
    document.body.style.cursor = dragGhost ? "grabbing" : "";
    return () => { document.body.style.cursor = ""; };
  }, [!!dragGhost]);

  const handleNewFolderConfirm = async (parentPath: string, name: string) => {
    setNewFolderTarget(null);
    const fullPath = parentPath ? `${parentPath}/${name}` : name;
    try {
      await api.createFolder(fullPath);
      await loadNotes();
      refreshFolders();
    } catch (e) {
      setSyncMsg({ ok: false, text: `创建失败：${String(e)}` });
      setTimeout(() => setSyncMsg(null), 3000);
    }
  };

  const handleDeleteFolder = async (folderPath: string) => {
    try {
      await api.deleteFolder(folderPath);
      await loadNotes();
      refreshFolders();
    } catch (e) {
      setSyncMsg({ ok: false, text: String(e) });
      setTimeout(() => setSyncMsg(null), 4000);
    }
  };

  const tree = buildTree(filteredSortedNotes, knownFolders);
  const folderPaths = collectFolderPaths(tree);
  const folderPathsKey = folderPaths.join("|");
  const allFoldersExpanded = areAllExpanded(folderPaths, expandedPaths);

  useEffect(() => {
    setExpandedPaths(readExpandedPaths(folderPaths));
  }, [folderPathsKey]); // eslint-disable-line react-hooks/exhaustive-deps

  const toggleFolder = (path: string) => {
    setExpandedPaths((prev) => {
      const next = new Set(prev);
      const open = !next.has(path);
      if (open) next.add(path);
      else next.delete(path);
      localStorage.setItem(folderStorageKey(path), String(open));
      return next;
    });
  };

  const toggleAllFolders = () => {
    const expand = !areAllExpanded(folderPaths, expandedPaths);
    setExpandedPaths(setAllExpanded(folderPaths, expand));
  };

  const gitStatusByPath = new Map<string, GitFileStatus>(
    gitStatus?.files.map((file) => [file.path, file]) ?? []
  );
  const pendingCount = gitStatus
    ? gitStatus.staged + gitStatus.modified + gitStatus.untracked
    : 0;

  const refreshFolders = () => {
    api.listFolders().then(setKnownFolders).catch(() => {});
  };

  useEffect(() => {
    loadNotes();
    refreshFolders();
    refreshGitStatus();
    refreshRemoteStatus();

    // agent 通过 create_note 写入新文件后触发刷新
    const onNotesChanged = () => { void loadNotes(); refreshFolders(); };
    window.addEventListener("inknote:notes-changed", onNotesChanged);

    // 切换仓库后刷新笔记列表、文件夹列表，并清空标签过滤
    const onVaultChanged = () => {
      void loadNotes();
      refreshFolders();
      setSelectedTags(new Set());
    };
    window.addEventListener("inknote:vault-changed", onVaultChanged);

    // 自动提交成功后刷新 git 状态徽标
    let unlisten: (() => void) | undefined;
    listen("inknote:git-committed", () => { void refreshGitStatus(); })
      .then((fn) => { unlisten = fn; })
      .catch(console.error);

    return () => {
      window.removeEventListener("inknote:notes-changed", onNotesChanged);
      window.removeEventListener("inknote:vault-changed", onVaultChanged);
      unlisten?.();
    };
  }, []);

  useEffect(() => {
    const onNewRootFolder = () => {
      setCreateMenuOpen(false);
      setNewFolderTarget("");
    };
    window.addEventListener("inknote:new-folder-root", onNewRootFolder);
    return () => window.removeEventListener("inknote:new-folder-root", onNewRootFolder);
  }, []);

  useEffect(() => {
    if (!createMenuOpen) return;
    const handler = (e: MouseEvent) => {
      if (createMenuRef.current && !createMenuRef.current.contains(e.target as Node)) {
        setCreateMenuOpen(false);
      }
    };
    document.addEventListener("mousedown", handler);
    return () => document.removeEventListener("mousedown", handler);
  }, [createMenuOpen]);

  const handleNewNoteInFolder = (folderPath: string) => {
    setNewNoteDialog({ folder: folderPath });
  };

  const handleNewNoteDialogConfirm = ({ pageMode, noteType }: { pageMode?: PageMode; noteType?: NoteType }) => {
    const folder = newNoteDialog?.folder ?? "";
    setNewNoteDialog(null);
    newNote(folder, pageMode, noteType);
    setView("workspace");
  };

  const handleSync = async () => {
    try {
      const result = await syncGit();
      setSyncMsg({ ok: true, text: result.message });
      await loadNotes();
    } catch (e) {
      setSyncMsg({ ok: false, text: String(e) });
    } finally {
      setTimeout(() => setSyncMsg(null), 4000);
    }
  };

  const handleCommitAll = async () => {
    openCommitDialog();
  };

  return (
    <>
    <aside
      className={`glass-pane flex flex-col bg-surface-container-low border-r border-outline-variant/20 h-full transition-transform duration-200 ease-out${
        sidebarPinned
          ? " w-[260px] flex-shrink-0"
          : " w-[260px] absolute left-0 top-0 z-[100] shadow-xl"
      }`}
      style={{ transform: sidebarExpanded ? undefined : "translateX(-100%)" }}
      onMouseLeave={() => !sidebarPinned && setSidebarHovered(false)}
    >
      {/* Navigation */}
      <nav className="px-3 pt-5 space-y-0.5 flex-shrink-0">
        {NAV.map(({ id, labelKey, icon: Icon }) => (
          <button
            key={id}
            onClick={() => setView(id)}
            className={`relative flex items-center gap-2.5 w-full px-3 py-2 rounded-lg text-left transition-all duration-150 ${
              view === id
                ? "text-primary"
                : "text-on-surface-variant hover:bg-surface-container"
            }`}
            style={view === id ? { backgroundColor: "color-mix(in srgb, var(--ink-primary) 10%, transparent)" } : undefined}
          >
            {view === id && (
              <span className="absolute left-0 inset-y-1.5 w-[3px] rounded-full bg-primary" />
            )}
            <Icon
              size={15}
              className={view === id ? "text-primary" : "text-on-surface-variant/50"}
            />
            <span className={`text-sm ${view === id ? "font-medium" : ""}`}>{t(labelKey)}</span>
          </button>
        ))}
      </nav>

      {/* Divider */}
      <div className="mx-4 my-3 h-px bg-outline-variant/20 flex-shrink-0" />

      {/* Files section */}
      <div className="flex-1 overflow-hidden flex flex-col min-h-0">
        <div className="px-4 mb-2 flex items-center justify-between flex-shrink-0">
          <button
            onClick={toggleAllFolders}
            className="flex items-center gap-1 hover:text-on-surface transition-colors"
            title={allFoldersExpanded ? "收起全部文件夹" : "展开全部文件夹"}
          >
            <ChevronDown
              size={13}
              className={`text-on-surface-variant/50 transition-transform duration-150 ${allFoldersExpanded ? "" : "-rotate-90"}`}
            />
            <span className="text-2xs uppercase tracking-widest text-on-surface-variant font-bold">
              {t("sidebar.files")}
            </span>
          </button>
          <div className="flex items-center gap-0.5">
            {/* 排序切换 */}
            <button
              onClick={cycleSortMode}
              className="flex items-center gap-0.5 p-1.5 rounded text-on-surface-variant/50 hover:bg-surface-container hover:text-on-surface transition-colors"
              title={`排序：${sortLabel}`}
            >
              <ArrowUpDown size={12} />
              <span className="text-[9px] font-medium leading-none">{sortLabel}</span>
            </button>
            {/* 手动提交按钮（有未提交变更时高亮） */}
            <button
              onClick={handleCommitAll}
              className={`relative p-1.5 rounded transition-colors ${
                pendingCount > 0
                  ? "text-primary hover:bg-primary/10"
                  : "text-on-surface-variant/50 hover:bg-surface-container hover:text-on-surface"
              }`}
              title={pendingCount > 0 ? `${pendingCount} 个文件待提交` : "提交"}
            >
              <GitCommit size={13} />
              {pendingCount > 0 && (
                <span className="absolute -top-0.5 -right-0.5 w-3.5 h-3.5 rounded-full bg-primary text-on-primary text-[8px] font-bold flex items-center justify-center leading-none">
                  {pendingCount > 9 ? "9+" : pendingCount}
                </span>
              )}
            </button>
            {/* 同步按钮：仅在配置了远端时显示 */}
            {hasRemote && (
              <button
                onClick={handleSync}
                disabled={syncing}
                className="p-1.5 rounded hover:bg-surface-container text-on-surface-variant/50 hover:text-primary disabled:opacity-40 transition-colors"
                title="同步到远端（fetch + merge + push）"
              >
                {syncing ? <Loader2 size={13} className="animate-spin" /> : <UploadCloud size={13} />}
              </button>
            )}
            <button
              onClick={() => { void loadNotes(); refreshFolders(); refreshGitStatus(); }}
              className="p-1.5 rounded hover:bg-surface-container text-on-surface-variant/50 hover:text-on-surface transition-colors"
              title={t("sidebar.refresh")}
            >
              <RefreshCw size={13} />
            </button>
            <div ref={createMenuRef} className="relative">
              <button
                data-testid="sidebar-create-menu-button"
                onClick={() => setCreateMenuOpen((open) => !open)}
                className={`p-1.5 rounded transition-colors ${
                  createMenuOpen
                    ? "bg-primary/10 text-primary"
                    : "text-on-surface-variant/50 hover:bg-surface-container hover:text-on-surface"
                }`}
                title={t("sidebar.create")}
              >
                <Plus size={13} />
              </button>
              {createMenuOpen && (
                <div className="absolute right-0 top-full mt-1 z-[200] bg-surface border border-outline-variant/20 rounded-xl shadow-xl py-1 min-w-[150px] overflow-hidden">
                  <button
                    onClick={() => {
                      setCreateMenuOpen(false);
                      setNewNoteDialog({ folder: "" });
                    }}
                    className="flex items-center gap-2 w-full px-3 py-2 text-left text-[12px] text-on-surface hover:bg-surface-container transition-colors"
                  >
                    <FileText size={13} />
                    {t("sidebar.new_note")}
                  </button>
                  <button
                    onClick={() => {
                      setCreateMenuOpen(false);
                      setNewFolderTarget("");
                    }}
                    className="flex items-center gap-2 w-full px-3 py-2 text-left text-[12px] text-on-surface hover:bg-surface-container transition-colors"
                  >
                    <FolderPlus size={13} />
                    {t("sidebar.new_folder")}
                  </button>
                </div>
              )}
            </div>
          </div>
        </div>

        {/* 同步结果提示 */}
        {syncMsg && (
          <div className={`mx-3 mb-2 px-2.5 py-1.5 rounded-lg text-2xs ${syncMsg.ok ? "bg-primary/10 text-primary" : "bg-error/10 text-error"}`}>
            {syncMsg.text}
          </div>
        )}

        <>
            <TagFilterBar
              tags={tagOptions}
              selected={selectedTags}
              onToggle={handleToggleTag}
            />
            <div
              className="relative flex-1 overflow-y-auto px-2 min-h-0 pb-4"
              data-folder-path=""
              onContextMenu={(e) => {
                const target = e.target as HTMLElement;
                if (target.closest("[data-note-id]")) return;
                const folderEl = target.closest("[data-folder-path]");
                if (folderEl && folderEl !== e.currentTarget) return;
                e.preventDefault();
                handleFolderContextMenu("", e.clientX, e.clientY);
              }}
              onMouseDown={(e) => {
                if (e.button !== 0) return;
                // 优先检测文件夹拖拽（data-drag-folder-path）
                const folderBtn = (e.target as HTMLElement).closest("[data-drag-folder-path]") as HTMLElement | null;
                if (folderBtn) {
                  const folderPath = folderBtn.dataset.dragFolderPath;
                  const name = folderBtn.dataset.dragFolderName || "文件夹";
                  if (folderPath !== undefined) {
                    dragFolderRef.current = { folderPath, name };
                    dragStartPosRef.current = { x: e.clientX, y: e.clientY };
                    isDraggingRef.current = false;
                    return;
                  }
                }
                // 检测 NoteItem button 的 mousedown，通过 data-note-id 属性识别
                const btn = (e.target as HTMLElement).closest("[data-note-id]") as HTMLElement | null;
                if (!btn) return;
                const noteId = btn.dataset.noteId;
                const title = btn.dataset.noteTitle || "无标题";
                if (!noteId) return;
                dragRef.current = { noteId, title };
                dragStartPosRef.current = { x: e.clientX, y: e.clientY };
                isDraggingRef.current = false;
              }}
            >
              {loading && (
                <p className="px-3 py-2 text-sm text-on-surface-variant/50">
                  {t("sidebar.loading_notes")}
                </p>
              )}
              {!loading && notes.length === 0 && (
                <div className="px-3 py-8 text-center">
                  <FileText size={22} className="mx-auto mb-2 text-outline-variant/50" />
                  <p className="text-sm text-on-surface-variant/50">
                    {t("sidebar.no_notes")}
                  </p>
                </div>
              )}
              {!loading && notes.length > 0 && filteredSortedNotes.length === 0 && (
                <p className="px-3 py-4 text-xs text-on-surface-variant/50 text-center">
                  {t("sidebar.filter_no_match")}
                </p>
              )}
              {newFolderTarget === "" && (
                <div className="mb-1">
                  <NewFolderInput
                    parentPath=""
                    onConfirm={handleNewFolderConfirm}
                    onCancel={() => setNewFolderTarget(null)}
                  />
                </div>
              )}
              {tree.map((node) =>
                node.kind === "folder" ? (
                  <FolderItem
                    key={node.path}
                    folder={node}
                    depth={0}
                    open={expandedPaths.has(node.path)}
                    onToggle={() => toggleFolder(node.path)}
                    isFolderOpen={(path) => expandedPaths.has(path)}
                    onToggleFolder={toggleFolder}
                    activeNoteId={currentNote?.id}
                    onNoteClick={(id) => { openNote(id); setView("workspace"); }}
                    onNoteDelete={deleteNote}
                    onNewNote={handleNewNoteInFolder}
                    onTagClick={handleToggleTag}
                    onFolderContextMenu={handleFolderContextMenu}
                    onNoteContextMenu={handleNoteContextMenu}
                    isDragTarget={dragHoverFolder === node.path}
                    newFolderTargetPath={newFolderTarget}
                    onNewFolderConfirm={handleNewFolderConfirm}
                    onNewFolderCancel={() => setNewFolderTarget(null)}
                    renamingFolderPath={renamingFolder}
                    onRenameFolderConfirm={handleRenameFolderConfirm}
                    onRenameFolderCancel={() => setRenamingFolder(null)}
                    gitStatusByPath={gitStatusByPath}
                  />
                ) : (
                  <NoteItem
                    key={node.note.id}
                    note={node.note}
                    active={node.note.id === currentNote?.id}
                    depth={0}
                    gitStatus={gitStatusByPath.get(node.note.id)}
                    onClick={() => { openNote(node.note.id); setView("workspace"); }}
                    onDelete={deleteNote}
                    onTagClick={handleToggleTag}
                    onContextMenu={handleNoteContextMenu}
                  />
                )
              )}
            </div>
          </>
      </div>

      {/* Bottom vault switcher */}
      <div className="p-3 border-t border-outline-variant/20 flex-shrink-0">
        <VaultSwitcher placement="up" />
      </div>

    </aside>

    {/* ── 以下 fixed overlay 必须在 aside 外部，否则 aside 的 transform 会使 fixed 定位失效 ── */}

    {/* 拖拽 Ghost */}
    {dragGhost && (
      <div
        className="fixed z-[9997] pointer-events-none bg-surface-container border border-outline-variant/30 rounded-lg px-3 py-1.5 text-[12px] font-medium text-on-surface shadow-lg max-w-[180px] truncate opacity-90"
        style={{ left: dragGhost.x, top: dragGhost.y }}
      >
        {dragGhost.title}
      </div>
    )}

    {/* 笔记右键菜单 */}
    {noteCtxMenu && (
      <NoteContextMenu
        info={noteCtxMenu}
        onDelete={deleteNote}
        onClose={() => setNoteCtxMenu(null)}
        onNotify={showStatus}
      />
    )}

    {/* 文件夹右键菜单 */}
    {folderCtxMenu && (
      <FolderContextMenu
        info={folderCtxMenu}
        onNewNote={(folderPath) => {
          handleNewNoteInFolder(folderPath);
        }}
        onNewFolder={(folderPath) => {
          setNewFolderTarget(folderPath);
          if (folderPath) {
            localStorage.setItem(`inknote-folder-open:${folderPath}`, "true");
          }
        }}
        onRenameFolder={(folderPath) => setRenamingFolder(folderPath)}
        onDeleteFolder={handleDeleteFolder}
        onClose={() => setFolderCtxMenu(null)}
        onNotesChanged={() => { void loadNotes(); refreshFolders(); }}
        onNotify={showStatus}
      />
    )}
    {newNoteDialog && (
      <NewNoteTypeDialog
        folder={newNoteDialog.folder}
        onConfirm={handleNewNoteDialogConfirm}
        onCancel={() => setNewNoteDialog(null)}
      />
    )}
    </>
  );
}
