import { ChevronDown, ChevronRight, Folder, FolderOpen, Plus } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { useT } from "../../i18n";
import type { GitFileStatus } from "../../types";
import type { TreeFolder } from "./types";
import { NewFolderInput } from "./NewFolderInput";
import { NoteItem } from "./NoteItem";

export function FolderItem({
  folder,
  depth,
  open,
  onToggle,
  isFolderOpen,
  onToggleFolder,
  activeNoteId,
  onNoteClick,
  onNoteDelete,
  onNewNote,
  onTagClick,
  onFolderContextMenu,
  onNoteContextMenu,
  isDragTarget,
  newFolderTargetPath,
  onNewFolderConfirm,
  onNewFolderCancel,
  renamingFolderPath,
  onRenameFolderConfirm,
  onRenameFolderCancel,
  gitStatusByPath,
}: {
  folder: TreeFolder;
  depth: number;
  open: boolean;
  onToggle: () => void;
  isFolderOpen: (path: string) => boolean;
  onToggleFolder: (path: string) => void;
  activeNoteId?: string;
  onNoteClick: (id: string) => void;
  onNoteDelete: (id: string) => void;
  onNewNote: (folderPath: string) => void;
  onTagClick: (tag: string) => void;
  onFolderContextMenu: (folderPath: string, x: number, y: number) => void;
  onNoteContextMenu?: (noteId: string, x: number, y: number, noteTitle: string) => void;
  isDragTarget: boolean;
  newFolderTargetPath: string | null;
  onNewFolderConfirm: (parentPath: string, name: string) => void;
  onNewFolderCancel: () => void;
  renamingFolderPath?: string | null;
  onRenameFolderConfirm?: (oldPath: string, newName: string) => void;
  onRenameFolderCancel?: () => void;
  gitStatusByPath: Map<string, GitFileStatus>;
}) {
  const [hovered, setHovered] = useState(false);
  const [renameValue, setRenameValue] = useState(folder.name);
  const renameInputRef = useRef<HTMLInputElement>(null);
  const t = useT();

  const isRenaming = renamingFolderPath === folder.path;

  // 当本文件夹成为新建文件夹目标时自动展开
  useEffect(() => {
    if (newFolderTargetPath === folder.path && !open) {
      onToggle();
    }
  }, [newFolderTargetPath]); // eslint-disable-line react-hooks/exhaustive-deps

  // 进入重命名模式时重置输入值并聚焦
  useEffect(() => {
    if (isRenaming) {
      setRenameValue(folder.name);
      requestAnimationFrame(() => {
        renameInputRef.current?.focus();
        renameInputRef.current?.select();
      });
    }
  }, [isRenaming, folder.name]);

  const commitRename = () => {
    const trimmed = renameValue.trim();
    if (trimmed && trimmed !== folder.name) {
      onRenameFolderConfirm?.(folder.path, trimmed);
    } else {
      onRenameFolderCancel?.();
    }
  };

  const isNewFolderHere = newFolderTargetPath === folder.path;

  return (
    // data-folder-path 供鼠标拖拽时 elementsFromPoint 检测
    <div data-folder-path={folder.path}>
      <div
        className={`relative flex items-center rounded-lg transition-colors ${isDragTarget ? "bg-primary/10 ring-1 ring-primary/30" : ""}`}
        onMouseEnter={() => setHovered(true)}
        onMouseLeave={() => setHovered(false)}
      >
        {isRenaming ? (
          <div
            className="flex h-7 items-center w-full"
            style={{ paddingLeft: `${8 + depth * 16}px` }}
          >
            {open ? (
              <FolderOpen size={14} className="mr-1.5 flex-shrink-0 text-primary" />
            ) : (
              <Folder size={14} className="mr-1.5 flex-shrink-0 text-primary" />
            )}
            <input
              ref={renameInputRef}
              value={renameValue}
              onChange={(e) => setRenameValue(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter") { e.preventDefault(); commitRename(); }
                if (e.key === "Escape") { e.preventDefault(); onRenameFolderCancel?.(); }
              }}
              onBlur={commitRename}
              className="flex-1 min-w-0 bg-surface border border-primary/50 rounded px-1.5 text-[12px] font-bold uppercase tracking-wider text-on-surface outline-none focus:ring-1 focus:ring-primary/60"
            />
          </div>
        ) : (
          <button
            onClick={onToggle}
            onContextMenu={(e) => {
              e.preventDefault();
              onFolderContextMenu(folder.path, e.clientX, e.clientY);
            }}
            data-drag-folder-path={folder.path}
            data-drag-folder-name={folder.name}
            style={{ paddingLeft: `${8 + depth * 16}px` }}
            className="flex h-7 items-center w-full pr-8 text-left rounded-lg transition-colors hover:bg-surface-container-low"
          >
            {open ? (
              <ChevronDown size={12} className="mr-1 text-on-surface-variant/40 flex-shrink-0" />
            ) : (
              <ChevronRight size={12} className="mr-1 text-on-surface-variant/40 flex-shrink-0" />
            )}
            {open ? (
              <FolderOpen size={14} className={`mr-1.5 flex-shrink-0 ${isDragTarget ? "text-primary" : "text-on-surface-variant/60"}`} />
            ) : (
              <Folder size={14} className={`mr-1.5 flex-shrink-0 ${isDragTarget ? "text-primary" : "text-on-surface-variant/60"}`} />
            )}
            <span className={`text-[12px] font-bold uppercase tracking-wider truncate flex-1 ${isDragTarget ? "text-primary" : "text-on-surface-variant/70"}`}>
              {folder.name}
            </span>
          </button>
        )}
        {!isRenaming && hovered && (
          <button
            onClick={(e) => { e.stopPropagation(); onNewNote(folder.path); }}
            className="absolute inset-y-0 right-1 my-auto inline-flex h-6 w-6 items-center justify-center rounded hover:bg-surface-container text-on-surface-variant/30 hover:text-on-surface-variant transition-colors"
            title={t("sidebar.new_note_in_folder", { folder: folder.name })}
          >
            <Plus size={11} />
          </button>
        )}
      </div>

      {open && (
        <div>
          {isNewFolderHere && (
            <div className="mb-0.5" style={{ paddingLeft: `${8 + (depth + 1) * 16}px` }}>
              <NewFolderInput
                parentPath={folder.path}
                onConfirm={onNewFolderConfirm}
                onCancel={onNewFolderCancel}
              />
            </div>
          )}
          {folder.children.map((node) =>
            node.kind === "folder" ? (
              <FolderItem
                key={node.path}
                folder={node}
                depth={depth + 1}
                open={isFolderOpen(node.path)}
                onToggle={() => onToggleFolder(node.path)}
                isFolderOpen={isFolderOpen}
                onToggleFolder={onToggleFolder}
                activeNoteId={activeNoteId}
                onNoteClick={onNoteClick}
                onNoteDelete={onNoteDelete}
                onNewNote={onNewNote}
                onTagClick={onTagClick}
                onFolderContextMenu={onFolderContextMenu}
                onNoteContextMenu={onNoteContextMenu}
                isDragTarget={false}
                newFolderTargetPath={newFolderTargetPath}
                onNewFolderConfirm={onNewFolderConfirm}
                onNewFolderCancel={onNewFolderCancel}
                renamingFolderPath={renamingFolderPath}
                onRenameFolderConfirm={onRenameFolderConfirm}
                onRenameFolderCancel={onRenameFolderCancel}
                gitStatusByPath={gitStatusByPath}
              />
            ) : (
              <NoteItem
                key={node.note.id}
                note={node.note}
                active={node.note.id === activeNoteId}
                depth={depth + 1}
                gitStatus={gitStatusByPath.get(node.note.id)}
                onClick={() => onNoteClick(node.note.id)}
                onDelete={onNoteDelete}
                onTagClick={onTagClick}
                onContextMenu={onNoteContextMenu}
              />
            )
          )}
        </div>
      )}
    </div>
  );
}
