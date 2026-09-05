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
