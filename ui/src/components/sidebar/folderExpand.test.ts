import { describe, expect, it } from "vitest";
import type { TreeNode } from "./types";
import {
  areAllExpanded,
  collectFolderPaths,
  folderStorageKey,
  readExpandedPaths,
  setAllExpanded,
} from "./folderExpand";

const tree: TreeNode[] = [
  {
    kind: "folder",
    name: "a",
    path: "a",
    open: true,
    children: [
      {
        kind: "folder",
        name: "b",
        path: "a/b",
        open: true,
        children: [],
      },
    ],
  },
  { kind: "note", note: { id: "root.md", title: "root" } as never },
];

describe("folderExpand", () => {
  it("collectFolderPaths walks nested folders only", () => {
    expect(collectFolderPaths(tree)).toEqual(["a", "a/b"]);
  });

  it("folderStorageKey uses existing prefix", () => {
    expect(folderStorageKey("a/b")).toBe("inknote-folder-open:a/b");
  });

  it("readExpandedPaths defaults missing keys to open", () => {
    const store = new Map<string, string>([["inknote-folder-open:a", "false"]]);
    const expanded = readExpandedPaths(["a", "a/b"], (k) => store.get(k) ?? null);
    expect(expanded.has("a")).toBe(false);
    expect(expanded.has("a/b")).toBe(true);
  });

  it("areAllExpanded is false when any path missing", () => {
    expect(areAllExpanded(["a", "a/b"], new Set(["a"]))).toBe(false);
    expect(areAllExpanded(["a", "a/b"], new Set(["a", "a/b"]))).toBe(true);
    expect(areAllExpanded([], new Set())).toBe(true);
  });

  it("setAllExpanded expands or collapses and writes storage", () => {
    const store = new Map<string, string>();
    const setItem = (k: string, v: string) => store.set(k, v);
    const all = setAllExpanded(["a", "a/b"], true, setItem);
    expect([...all].sort()).toEqual(["a", "a/b"]);
    expect(store.get("inknote-folder-open:a")).toBe("true");
    const none = setAllExpanded(["a", "a/b"], false, setItem);
    expect(none.size).toBe(0);
    expect(store.get("inknote-folder-open:a/b")).toBe("false");
  });
});
