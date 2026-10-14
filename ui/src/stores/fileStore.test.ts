import { beforeEach, describe, expect, it, vi } from "vitest";

const apiMock = vi.hoisted(() => ({
  listWorkspaceDir: vi.fn(),
  readWorkspaceFile: vi.fn(),
  writeWorkspaceFile: vi.fn(),
  resolveWorkspacePath: vi.fn(),
}));

vi.mock("../lib/tauri", () => ({ api: apiMock }));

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
