import { beforeEach, describe, expect, it, vi } from "vitest";

const apiMock = vi.hoisted(() => ({
  listWorkspaceDir: vi.fn(),
  readWorkspaceFile: vi.fn(),
  writeWorkspaceFile: vi.fn(),
  createWorkspaceFile: vi.fn(),
  createWorkspaceDir: vi.fn(),
  pasteWorkspaceEntriesFromClipboard: vi.fn(),
  resolveWorkspacePath: vi.fn(),
  renameWorkspaceEntry: vi.fn(),
  deleteWorkspaceEntry: vi.fn(),
  copyWorkspaceEntry: vi.fn(),
  moveWorkspaceEntry: vi.fn(),
  revealWorkspaceEntry: vi.fn(),
  resolveWorkspaceEntryPath: vi.fn(),
}));

const clipboardMock = vi.hoisted(() => ({ writeText: vi.fn() }));

vi.mock("../lib/tauri", () => ({ api: apiMock }));
vi.mock("@tauri-apps/plugin-clipboard-manager", () => clipboardMock);

import { useFileStore } from "./fileStore";

beforeEach(() => {
  vi.clearAllMocks();
  useFileStore.setState({
    childrenByDir: {},
    treeError: null,
    treeLoading: false,
    current: null,
    draft: "",
    dirty: false,
    saveStatus: "saved",
    saveError: false,
    openError: null,
    pendingLeave: null,
    projectId: "project-a",
    clipboard: null,
  });
});

describe("browsed project", () => {
  it("keeps the old project and draft when switching is cancelled", async () => {
    useFileStore.setState({ dirty: true, draft: "unsaved" });
    const switching = useFileStore.getState().setProject("project-b");
    await useFileStore.getState().resolveLeave("cancel");
    await switching;
    expect(useFileStore.getState().projectId).toBe("project-a");
    expect(useFileStore.getState().draft).toBe("unsaved");
    expect(apiMock.listWorkspaceDir).not.toHaveBeenCalled();
  });

  it("ignores an old directory result after another project is selected", async () => {
    let finish!: (entries: unknown[]) => void;
    apiMock.listWorkspaceDir.mockImplementationOnce(() => new Promise((resolve) => { finish = resolve; }));
    const loading = useFileStore.getState().loadDir();
    apiMock.listWorkspaceDir.mockResolvedValueOnce([{ name: "b.md", relativePath: "b.md", kind: "file" }]);
    await useFileStore.getState().setProject("project-b");
    finish([{ name: "a.md", relativePath: "a.md", kind: "file" }]);
    await loading;
    expect(useFileStore.getState().childrenByDir[""]?.[0].name).toBe("b.md");
    expect(apiMock.listWorkspaceDir).toHaveBeenLastCalledWith(undefined, "project-b");
  });

  it("does not reopen an old project's file after switching", async () => {
    let finish!: (content: string) => void;
    apiMock.readWorkspaceFile.mockImplementationOnce(() => new Promise((resolve) => { finish = resolve; }));
    const opening = useFileStore.getState().openFile("a.md");
    await Promise.resolve();
    apiMock.listWorkspaceDir.mockResolvedValueOnce([]);
    await useFileStore.getState().setProject("project-b");
    finish("old project content");
    expect(await opening).toBe(false);
    expect(useFileStore.getState().current).toBeNull();
  });
});

describe("fileStore dirty/save", () => {
  it("clears dirty after a successful save and keeps dirty after failure", async () => {
    apiMock.readWorkspaceFile.mockResolvedValue("hello");
    await useFileStore.getState().openFile("n.md");
    useFileStore.getState().setDraft("hello world");
    expect(useFileStore.getState().dirty).toBe(true);

    apiMock.writeWorkspaceFile.mockResolvedValue(undefined);
    await useFileStore.getState().save();
    expect(useFileStore.getState().dirty).toBe(false);
    expect(useFileStore.getState().saveStatus).toBe("saved");
    expect(useFileStore.getState().saveError).toBe(false);

    useFileStore.getState().setDraft("again");
    apiMock.writeWorkspaceFile.mockRejectedValue(new Error("disk full"));
    await expect(useFileStore.getState().save()).rejects.toThrow();
    expect(useFileStore.getState().dirty).toBe(true);
    expect(useFileStore.getState().saveError).toBe(true);
    expect(useFileStore.getState().draft).toBe("again");
  });

  it("falls back to external when text read is too large", async () => {
    apiMock.readWorkspaceFile.mockRejectedValue(new Error("too large"));
    apiMock.resolveWorkspacePath.mockResolvedValue("/vault/n.md");
    await useFileStore.getState().openFile("n.md", 9_000_000);
    const current = useFileStore.getState().current;
    expect(current?.kind).toBe("external");
    expect(current?.fallbackReason).toBe("too_large");
    expect(useFileStore.getState().openError).toBeNull();
  });
});


describe("file entry actions (REQ-96)", () => {
  it("renames an entry, refreshes the parent dir and follows the open file", async () => {
    apiMock.readWorkspaceFile.mockResolvedValue("hello");
    await useFileStore.getState().openFile("docs/a.md");
    apiMock.renameWorkspaceEntry.mockResolvedValue("docs/b.md");
    apiMock.listWorkspaceDir.mockResolvedValue([]);

    const renamed = await useFileStore.getState().renameEntry("docs/a.md", "b.md");

    expect(renamed).toBe("docs/b.md");
    expect(apiMock.renameWorkspaceEntry).toHaveBeenCalledWith("docs/a.md", "b.md", "project-a");
    expect(apiMock.listWorkspaceDir).toHaveBeenCalledWith("docs", "project-a");
    expect(useFileStore.getState().current?.relativePath).toBe("docs/b.md");
    expect(useFileStore.getState().current?.name).toBe("b.md");
  });

  it("closes the editor when the open file is deleted", async () => {
    apiMock.readWorkspaceFile.mockResolvedValue("hello");
    await useFileStore.getState().openFile("docs/a.md");
    apiMock.deleteWorkspaceEntry.mockResolvedValue(undefined);
    apiMock.listWorkspaceDir.mockResolvedValue([]);

    await useFileStore.getState().deleteEntry("docs/a.md");

    expect(apiMock.deleteWorkspaceEntry).toHaveBeenCalledWith("docs/a.md", "project-a");
    expect(useFileStore.getState().current).toBeNull();
    expect(useFileStore.getState().draft).toBe("");
  });

  it("keeps the entry when the unsaved-changes guard cancels the delete", async () => {
    useFileStore.setState({ dirty: true, draft: "unsaved" });
    const deleting = useFileStore.getState().deleteEntry("docs/a.md");
    await useFileStore.getState().resolveLeave("cancel");

    await expect(deleting).rejects.toThrow("cancelled");
    expect(apiMock.deleteWorkspaceEntry).not.toHaveBeenCalled();
  });

  it("pastes a cut entry by moving it and clears the clipboard", async () => {
    apiMock.moveWorkspaceEntry.mockResolvedValue("dst/a.md");
    apiMock.listWorkspaceDir.mockResolvedValue([]);

    useFileStore.getState().putToClipboard("cut", "docs/a.md");
    expect(useFileStore.getState().clipboard?.name).toBe("a.md");

    await useFileStore.getState().pasteEntry("dst");

    expect(apiMock.moveWorkspaceEntry).toHaveBeenCalledWith("docs/a.md", "dst", "project-a");
    expect(useFileStore.getState().clipboard).toBeNull();
  });

  it("keeps a copied entry on the clipboard after pasting", async () => {
    apiMock.copyWorkspaceEntry.mockResolvedValue("dst/a.md");
    apiMock.listWorkspaceDir.mockResolvedValue([]);

    useFileStore.getState().putToClipboard("copy", "docs/a.md");
    await useFileStore.getState().pasteEntry("dst");

    expect(apiMock.copyWorkspaceEntry).toHaveBeenCalledWith("docs/a.md", "dst", "project-a");
    expect(apiMock.moveWorkspaceEntry).not.toHaveBeenCalled();
    expect(useFileStore.getState().clipboard?.mode).toBe("copy");
  });

  it("copies the absolute entry path and the relative path to the clipboard", async () => {
    apiMock.resolveWorkspaceEntryPath.mockResolvedValue("/vault/docs/a.md");
    clipboardMock.writeText.mockResolvedValue(undefined);

    const absolute = await useFileStore.getState().copyEntryPath("docs/a.md");
    expect(absolute).toBe("/vault/docs/a.md");
    expect(clipboardMock.writeText).toHaveBeenCalledWith("/vault/docs/a.md");

    await useFileStore.getState().copyEntryRelativePath("docs/a.md");
    expect(clipboardMock.writeText).toHaveBeenLastCalledWith("docs/a.md");
  });

  it("drops stale subtree caches after removing a directory", async () => {
    useFileStore.setState({
      childrenByDir: {
        "": [{ name: "docs", relativePath: "docs", kind: "dir", size: 0, modified: null }],
        docs: [{ name: "a.md", relativePath: "docs/a.md", kind: "file", size: 1, modified: null }],
        "docs/deep": [{ name: "b.md", relativePath: "docs/deep/b.md", kind: "file", size: 1, modified: null }],
        other: [{ name: "c.md", relativePath: "other/c.md", kind: "file", size: 1, modified: null }],
      },
    });
    apiMock.deleteWorkspaceEntry.mockResolvedValue(undefined);
    apiMock.listWorkspaceDir.mockResolvedValue([]);

    await useFileStore.getState().deleteEntry("docs");

    const cached = useFileStore.getState().childrenByDir;
    expect(cached.docs).toBeUndefined();
    expect(cached["docs/deep"]).toBeUndefined();
    expect(cached.other).toBeDefined();
  });
});


describe("create and paste (REQ-131)", () => {
  it("creates an empty text file in the target directory", async () => {
    apiMock.createWorkspaceFile.mockResolvedValue(undefined);
    apiMock.listWorkspaceDir.mockResolvedValue([]);

    const created = await useFileStore.getState().createEntry("docs", "file", "未命名.md");

    expect(created).toBe("docs/未命名.md");
    expect(apiMock.createWorkspaceFile).toHaveBeenCalledWith("docs/未命名.md", "", "project-a");
    expect(apiMock.listWorkspaceDir).toHaveBeenCalledWith("docs", "project-a");
  });

  it("creates a directory at the workspace root", async () => {
    apiMock.createWorkspaceDir.mockResolvedValue("assets");
    apiMock.listWorkspaceDir.mockResolvedValue([]);

    const created = await useFileStore.getState().createEntry("", "dir", "assets");

    expect(created).toBe("assets");
    expect(apiMock.createWorkspaceDir).toHaveBeenCalledWith("assets", "project-a");
    expect(apiMock.listWorkspaceDir).toHaveBeenCalledWith(undefined, "project-a");
  });

  it("pastes system clipboard entries and refreshes the target directory", async () => {
    apiMock.pasteWorkspaceEntriesFromClipboard.mockResolvedValue(["docs/a.md"]);
    apiMock.listWorkspaceDir.mockResolvedValue([]);

    const created = await useFileStore.getState().pasteFromSystemClipboard("docs");

    expect(created).toEqual(["docs/a.md"]);
    expect(apiMock.pasteWorkspaceEntriesFromClipboard).toHaveBeenCalledWith("docs", "project-a");
    expect(apiMock.listWorkspaceDir).toHaveBeenCalledWith("docs", "project-a");
  });

  it("returns an empty list when the system clipboard holds no files", async () => {
    apiMock.pasteWorkspaceEntriesFromClipboard.mockRejectedValue(
      new Error("clipboard has no files"),
    );

    const created = await useFileStore.getState().pasteFromSystemClipboard("");

    expect(created).toEqual([]);
    expect(apiMock.listWorkspaceDir).not.toHaveBeenCalled();
  });

  it("still surfaces unrelated host errors", async () => {
    apiMock.pasteWorkspaceEntriesFromClipboard.mockRejectedValue("not found");

    await expect(useFileStore.getState().pasteFromSystemClipboard("")).rejects.toThrow("not found");
  });
});
