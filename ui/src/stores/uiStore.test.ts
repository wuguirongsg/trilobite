import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../lib/tauri", () => ({
  api: {
    gitStatus: vi.fn(),
    gitHasRemote: vi.fn(),
    gitCommitAll: vi.fn(),
    gitSync: vi.fn(),
  },
}));

// vitest 默认跑在 node 环境（无 jsdom），而 uiStore 在创建时读 localStorage
// 记忆侧栏折叠状态；这里补一个最小 stub，仅为让 store 能在测试里初始化。
vi.hoisted(() => {
  (globalThis as { localStorage?: Storage }).localStorage ??= {
    getItem: () => null,
    setItem: () => {},
    removeItem: () => {},
    clear: () => {},
    key: () => null,
    length: 0,
  } as Storage;
});

import { useUiStore } from "./uiStore";
import { useEditorRefStore } from "./editorRefStore";
import { useFileStore } from "./fileStore";

beforeEach(() => {
  useUiStore.setState({ view: "workspace" });
  useEditorRefStore.setState({ flushActiveDraft: null });
  useFileStore.setState({ dirty: false, pendingLeave: null });
});

describe("setView leaving the workspace", () => {
  // App.tsx 用三元渲染切换顶层视图：离开 workspace 会把 <Editor/> 整体卸载
  // （不像 WorkspaceHome 覆盖层那样保持挂载）。卸载时的落盘曾是不等待的
  // fire-and-forget，快速切到 Gallery 再切回来会读到落盘完成前的旧内容。
  it("waits for the active draft to flush before leaving the workspace view", async () => {
    let resolveFlush!: () => void;
    const flushActiveDraft = vi.fn().mockReturnValue(
      new Promise<void>((resolve) => {
        resolveFlush = resolve;
      }),
    );
    useEditorRefStore.setState({ flushActiveDraft });

    const switching = useUiStore.getState().setView("gallery");

    expect(flushActiveDraft).toHaveBeenCalledTimes(1);
    // Flush hasn't resolved yet: the view must not have switched.
    expect(useUiStore.getState().view).toBe("workspace");

    resolveFlush();
    await switching;

    expect(useUiStore.getState().view).toBe("gallery");
  });

  it("does not flush when already away from the workspace view", async () => {
    useUiStore.setState({ view: "gallery" });
    const flushActiveDraft = vi.fn().mockResolvedValue(undefined);
    useEditorRefStore.setState({ flushActiveDraft });

    await useUiStore.getState().setView("settings");

    expect(flushActiveDraft).not.toHaveBeenCalled();
    expect(useUiStore.getState().view).toBe("settings");
  });

  it("does not flush when switching into the workspace view", async () => {
    useUiStore.setState({ view: "gallery" });
    const flushActiveDraft = vi.fn().mockResolvedValue(undefined);
    useEditorRefStore.setState({ flushActiveDraft });

    await useUiStore.getState().setView("workspace");

    expect(flushActiveDraft).not.toHaveBeenCalled();
    expect(useUiStore.getState().view).toBe("workspace");
  });
});
