import { beforeEach, describe, expect, it, vi } from "vitest";

// Node v26 默认不提供 localStorage，而 uiStore 在模块初始化时会读取它
// （与 ProjectSwitcher.test.tsx 失败同源）。这里先垫一份内存实现再导入。
const memory = new Map<string, string>();
vi.stubGlobal("localStorage", {
  getItem: (key: string) => memory.get(key) ?? null,
  setItem: (key: string, value: string) => void memory.set(key, String(value)),
  removeItem: (key: string) => void memory.delete(key),
  clear: () => memory.clear(),
});

const { useUiStore } = await import("./uiStore");

/**
 * diff 覆盖层的项目归属：产物面板跨项目打开时必须显式带上对话绑定的项目，
 * 否则 GitDiffView 会按「浏览项目」解析而报 file not found。
 */
beforeEach(() => {
  useUiStore.setState({
    view: "agent",
    gitDiffPath: null,
    gitDiffProjectId: null,
    gitDiffReturnView: null,
  });
});

describe("uiStore git diff overlay", () => {
  it("carries an explicit project id and remembers the return view", () => {
    useUiStore.getState().openGitDiff("ui/src/a.ts", "proj-chat");
    const opened = useUiStore.getState();
    expect(opened.gitDiffPath).toBe("ui/src/a.ts");
    expect(opened.gitDiffProjectId).toBe("proj-chat");
    expect(opened.gitDiffReturnView).toBe("agent");

    opened.closeGitDiff();
    const closed = useUiStore.getState();
    expect(closed.gitDiffPath).toBeNull();
    expect(closed.gitDiffProjectId).toBeNull();
    expect(closed.view).toBe("agent");
  });

  it("leaves the project empty when the opener does not specify one", () => {
    // 侧栏变更文件列表就是这种用法：沿用浏览项目。
    useUiStore.getState().openGitDiff("docs/a.md");
    expect(useUiStore.getState().gitDiffProjectId).toBeNull();
  });

  it("keeps the first return view when switching between diffs", () => {
    useUiStore.getState().openGitDiff("a.ts", "proj-chat");
    useUiStore.setState({ view: "workspace" });
    useUiStore.getState().openGitDiff("b.ts", "proj-chat");
    expect(useUiStore.getState().gitDiffReturnView).toBe("agent");
  });

  it("carries this turn's hunks so an already-committed change still shows a diff", () => {
    const turnFile = {
      path: "ui/src/a.ts",
      added: 1,
      removed: 0,
      hunks: [],
      truncated: false,
      omitted_hunks: 0,
      omitted_lines: 0,
      full_cover: true,
    };
    useUiStore.getState().openGitDiff("ui/src/a.ts", "proj-chat", turnFile);
    expect(useUiStore.getState().gitDiffTurnFile?.path).toBe("ui/src/a.ts");

    useUiStore.getState().closeGitDiff();
    expect(useUiStore.getState().gitDiffTurnFile).toBeNull();
  });
});
