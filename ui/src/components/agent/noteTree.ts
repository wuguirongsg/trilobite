import type { NoteMetadata } from "../../types";

export interface TreeFolder {
  kind: "folder";
  name: string;
  path: string;
  children: TreeNode[];
}

export interface TreeNote {
  kind: "note";
  note: NoteMetadata;
}

export type TreeNode = TreeFolder | TreeNote;

export function buildTree(notes: NoteMetadata[]): TreeNode[] {
  const root: TreeNode[] = [];
  const folders = new Map<string, TreeFolder>();

  const getFolder = (parts: string[]): TreeFolder => {
    const path = parts.join("/");
    const existing = folders.get(path);
    if (existing) return existing;

    const folder: TreeFolder = {
      kind: "folder",
      name: parts[parts.length - 1] ?? path,
      path,
      children: [],
    };
    folders.set(path, folder);
    if (parts.length === 1) root.push(folder);
    else getFolder(parts.slice(0, -1)).children.push(folder);
    return folder;
  };

  for (const note of notes) {
    const parts = note.id.split("/");
    const node: TreeNote = { kind: "note", note };
    if (parts.length === 1) root.push(node);
    else getFolder(parts.slice(0, -1)).children.push(node);
  }

  const sort = (nodes: TreeNode[]) => {
    nodes.sort((a, b) => {
      if (a.kind !== b.kind) return a.kind === "folder" ? -1 : 1;
      const aName = a.kind === "folder" ? a.name : a.note.title || a.note.id;
      const bName = b.kind === "folder" ? b.name : b.note.title || b.note.id;
      return aName.localeCompare(bName);
    });
    for (const node of nodes) if (node.kind === "folder") sort(node.children);
  };
  sort(root);
  return root;
}
