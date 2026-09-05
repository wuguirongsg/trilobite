import type { TreeNode } from "./types";

export function folderStorageKey(path: string): string {
  return `inknote-folder-open:${path}`;
}

export function collectFolderPaths(nodes: TreeNode[]): string[] {
  const paths: string[] = [];
  const walk = (list: TreeNode[]) => {
    for (const node of list) {
      if (node.kind !== "folder") continue;
      paths.push(node.path);
      walk(node.children);
    }
  };
  walk(nodes);
  return paths;
}

export function readExpandedPaths(
  paths: string[],
  getItem: (key: string) => string | null = (k) => localStorage.getItem(k),
): Set<string> {
  const expanded = new Set<string>();
  for (const path of paths) {
    const saved = getItem(folderStorageKey(path));
    const open = saved !== null ? saved === "true" : true;
    if (open) expanded.add(path);
  }
  return expanded;
}

export function areAllExpanded(paths: string[], expanded: Set<string>): boolean {
  return paths.every((p) => expanded.has(p));
}

export function setAllExpanded(
  paths: string[],
  expand: boolean,
  setItem: (key: string, value: string) => void = (k, v) => localStorage.setItem(k, v),
): Set<string> {
  const next = new Set<string>();
  for (const path of paths) {
    setItem(folderStorageKey(path), String(expand));
    if (expand) next.add(path);
  }
  return next;
}
