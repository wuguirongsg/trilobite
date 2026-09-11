import { describe, expect, it, vi } from "vitest";

const resolveWorkspacePath = vi.fn(async (path: string) => path);
vi.mock("./tauri", () => ({
  api: { resolveWorkspacePath: (path: string) => resolveWorkspacePath(path) },
}));

import { isLikelyWorkspaceFileHref, normalizeWorkspacePath, routeFileLink } from "./fileLinkRouting";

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
    expect(normalizeWorkspacePath("https://inknote.local/docs/a.md")).toBe("docs/a.md");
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
