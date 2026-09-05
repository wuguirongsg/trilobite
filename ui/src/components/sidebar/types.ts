import type { NoteMetadata } from "../../types";

// ─── 文件树节点类型 ────────────────────────────────────────────
export interface TreeFolder {
  kind: "folder";
  name: string;
  path: string; // 相对路径（相对 notes_dir）
  children: TreeNode[];
  open: boolean;
}
export interface TreeNote {
  kind: "note";
  note: NoteMetadata;
}
export type TreeNode = TreeFolder | TreeNote;

// ─── 右键菜单 ──────────────────────────────────────────────────
export type ContextMenuInfo = {
  x: number;
  y: number;
  folderPath: string;
};

export type NoteContextMenuInfo = {
  x: number;
  y: number;
  noteId: string;
  noteTitle: string;
  noteType?: string;
};
