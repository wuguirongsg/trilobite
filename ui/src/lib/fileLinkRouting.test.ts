import { afterEach, describe, expect, it, vi } from "vitest";

const state = vi.hoisted(() => ({ projectId: null as string | null }));
vi.mock("../stores/fileStore", () => ({ useFileStore: { getState: () => state } }));

const resolveWorkspacePath = vi.fn(async (path: string) => path);
vi.mock("./tauri", () => ({
  api: {
    resolveWorkspacePath: (path: string) => resolveWorkspacePath(path),
    getProject: async () => ({ project: { path: "E:/Code/Repo" } }),
  },
}));

import { isLikelyWorkspaceFileHref, normalizeWorkspacePath, relativeWorkspaceFilePath, routeFileLink } from "./fileLinkRouting";

afterEach(() => { state.projectId = null; vi.clearAllMocks(); });

describe("normalizeWorkspacePath", () => {
  it("strips leading ./ and slashes, drops query and hash", () => {
    expect(normalizeWorkspacePath("./docs/a.md")).toBe("docs/a.md");
    expect(normalizeWorkspacePath("/docs/a.md?x=1#h")).toBe("docs/a.md");
  });

  it("decodes encoded nested paths", () => {
    expect(
      normalizeWorkspacePath("AI%E7%A0%94%E7%A9%B6/%E4%B8%AD%E6%96%87%20%E7%AC%94%E8%AE%B0.md"),
    ).toBe("AI研究/中文 笔记.md");
  });

  it("extracts pathname from local wiki and tauri urls", () => {
    expect(normalizeWorkspacePath("https://tlb.local/docs/a.md")).toBe("docs/a.md");
    expect(normalizeWorkspacePath("tauri://localhost/docs/a.md")).toBe("docs/a.md");
  });
});

describe("isLikelyWorkspaceFileHref", () => {
  it("accepts relative and local-protocol links", () => {
    expect(isLikelyWorkspaceFileHref("./docs/a.md")).toBe(true);
    expect(isLikelyWorkspaceFileHref("tauri://localhost/a.md")).toBe(true);
  });

  it("rejects anchors and pure external urls", () => {
    expect(isLikelyWorkspaceFileHref("#section")).toBe(false);
    expect(isLikelyWorkspaceFileHref("https://example.com/page")).toBe(false);
  });
});

describe("routeFileLink", () => {
  it("opens an existing workspace file and switches to workspace view", async () => {
    const openFile = vi.fn().mockResolvedValue(true);
    const setView = vi.fn();

    expect(routeFileLink({ href: "./docs/a.md", openFile, setView })).toBe(true);
    await new Promise((resolve) => setTimeout(resolve, 0));

    expect(setView).toHaveBeenCalledWith("workspace");
    expect(openFile).toHaveBeenCalledWith("docs/a.md");
  });
});

describe("Windows file links", () => {
  it("preserves drive/UNC and decodes file URI once", () => {
    expect(isLikelyWorkspaceFileHref("E:\\Code\\中文 a.md")).toBe(true);
    expect(normalizeWorkspacePath("E:\\Code\\中文 a.md")).toBe("E:/Code/中文 a.md");
    expect(normalizeWorkspacePath("file:///E:/Code/%E4%B8%AD%E6%96%87%20a.md")).toBe("E:/Code/中文 a.md");
    expect(normalizeWorkspacePath("file://server/share/a%23b.md")).toBe("//server/share/a#b.md");
    expect(normalizeWorkspacePath("file:///E:/Code/a%2520b.md")).toBe("E:/Code/a%20b.md");
  });

  it("maps components with Windows case semantics and rejects escape", () => {
    expect(relativeWorkspaceFilePath("e:/code/repo/中文 a.md", "E:\\Code\\Repo")).toBe("中文 a.md");
    expect(relativeWorkspaceFilePath("//SERVER/share/repo/a.md", "//server/share/repo")).toBe("a.md");
    for (const path of ["E:/Code/Repo-other/a.md", "F:/Code/Repo/a.md", "E:/Code/Repo/../a.md"]) {
      expect(relativeWorkspaceFilePath(path, "E:/Code/Repo")).toBeNull();
    }
  });

  it("routes an absolute link only through the selected workspace and Host", async () => {
    state.projectId = "bound-project";
    const openFile = vi.fn().mockResolvedValue(true);
    const setView = vi.fn();
    routeFileLink({ href: "file:///E:/Code/Repo/%E4%B8%AD%E6%96%87%20a.md", openFile, setView });
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(resolveWorkspacePath).toHaveBeenCalledWith("中文 a.md");
    expect(openFile).toHaveBeenCalledWith("中文 a.md");
  });

  it("does not resolve absolute links outside or without the selected workspace", async () => {
    const openFile = vi.fn();
    const setView = vi.fn();
    routeFileLink({ href: "file:///E:/Code/Repo/a.md", openFile, setView });
    state.projectId = "bound-project";
    routeFileLink({ href: "file:///E:/Code/Repo-other/a.md", openFile, setView });
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(resolveWorkspacePath).not.toHaveBeenCalled();
    expect(openFile).not.toHaveBeenCalled();
  });
});
