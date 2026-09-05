import type { NoteMetadata } from "../../types";
import type { TreeFolder, TreeNode } from "./types";

/** 将扁平的 NoteMetadata 列表构建为文件夹树，extraFolders 保证空文件夹也出现 */
export function buildTree(notes: NoteMetadata[], extraFolders: string[] = []): TreeNode[] {
  const root: TreeNode[] = [];
  const folderMap = new Map<string, TreeFolder>();

  const getOrCreateFolder = (parts: string[]): TreeFolder => {
    const path = parts.join("/");
    if (folderMap.has(path)) return folderMap.get(path)!;
    const folder: TreeFolder = {
      kind: "folder",
      name: parts[parts.length - 1],
      path,
      children: [],
      open: true,
    };
    folderMap.set(path, folder);
    if (parts.length === 1) {
      root.push(folder);
    } else {
      const parent = getOrCreateFolder(parts.slice(0, -1));
      parent.children.push(folder);
    }
    return folder;
  };

  // 先确保所有已知文件夹（含空文件夹）都存在
  for (const fp of extraFolders) {
    if (fp) getOrCreateFolder(fp.split("/"));
  }

  for (const note of notes) {
    const parts = note.id.split("/");
    if (parts.length === 1) {
      root.push({ kind: "note", note });
    } else {
      const folderParts = parts.slice(0, -1);
      const folder = getOrCreateFolder(folderParts);
      folder.children.push({ kind: "note", note });
    }
  }

  // 文件夹排在笔记前面，文件夹按名称排序
  const sortNodes = (nodes: TreeNode[]): void => {
    nodes.sort((a, b) => {
      if (a.kind === "folder" && b.kind === "note") return -1;
      if (a.kind === "note" && b.kind === "folder") return 1;
      if (a.kind === "folder" && b.kind === "folder")
        return a.name.localeCompare(b.name, "zh");
      return 0;
    });
    nodes.forEach((n) => { if (n.kind === "folder") sortNodes(n.children); });
  };
  sortNodes(root);

  return root;
}
