import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("./tauri", () => ({
  api: {
    listWorkspaceDir: vi.fn(),
    readWorkspaceFile: vi.fn(),
    writeWorkspaceFile: vi.fn(),
    resolveWorkspacePath: vi.fn(),
    gitStatus: vi.fn(),
    gitHasRemote: vi.fn(),
    gitCommitAll: vi.fn(),
    gitSync: vi.fn(),
    ackAppAction: vi.fn(),
    listPendingAppActions: vi.fn(),
    reportAppUiState: vi.fn(),
  },
}));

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

import { api } from "./tauri";
import { executeAppAction } from "./appActions";
import type { AppAction } from "./appControl";
import { useFileStore } from "../stores/fileStore";
import { useUiStore } from "../stores/uiStore";

const apiMock = api as unknown as {
  readWorkspaceFile: ReturnType<typeof vi.fn>;
};

function action(overrides: Partial<AppAction> = {}): AppAction {
  return {
    schemaVersion: 1,
    id: "11111111-1111-1111-1111-111111111111",
    actionType: "navigation.open_view",
    args: { view: "settings" },
    origin: "user_delegated",
    reason: "user asked to open settings",
    idempotencyKey: "idem-1",
    visibility: "foreground",
    createdAt: "2026-09-07T06:00:00.000Z",
    expiresAt: "2026-09-07T06:02:00.000Z",
    ...overrides,
  };
}

beforeEach(() => {
  vi.clearAllMocks();
  useUiStore.setState({
    view: "workspace",
    agentPanelOpen: false,
    settingsTab: "llm",
  });
  useFileStore.setState({
    current: {
      relativePath: "notes/draft.md",
      name: "draft.md",
      kind: "text",
      content: "hello",
    },
    draft: "hello",
    dirty: false,
    pendingLeave: null,
    openError: null,
    projectId: "browsed-project",
  });
});

describe("executeAppAction", () => {
  it("opens a settings tab without clicking the sidebar", async () => {
    const outcome = await executeAppAction(
      action({
        actionType: "settings.open_tab",
        args: { tab: "tools" },
      }),
    );
    expect(outcome.status).toBe("completed");
    expect(useUiStore.getState().view).toBe("settings");
    expect(useUiStore.getState().settingsTab).toBe("tools");
  });

  it("opens the current project README in the workspace", async () => {
    apiMock.readWorkspaceFile.mockResolvedValue("# Install\n");
    const outcome = await executeAppAction(
      action({
        actionType: "workspace.open_file",
        args: { path: "README.md", line: 4 },
      }),
    );
    expect(outcome.status).toBe("completed");
    expect(useUiStore.getState().view).toBe("workspace");
    expect(useFileStore.getState().current?.relativePath).toBe("README.md");
    expect(useFileStore.getState().draft).toContain("Install");
    expect(apiMock.readWorkspaceFile).toHaveBeenCalledWith("README.md", "browsed-project");
  });

  it("does not discard unsaved content when opening another file", async () => {
    useFileStore.setState({ draft: "unsaved", dirty: true });
    const outcome = await executeAppAction(
      action({
        actionType: "workspace.open_file",
        args: { path: "README.md" },
      }),
    );
    expect(outcome.status).toBe("needs_user");
    expect(outcome.code).toBe("dirty_document");
    expect(useFileStore.getState().draft).toBe("unsaved");
    expect(useFileStore.getState().dirty).toBe(true);
    expect(useFileStore.getState().current?.relativePath).toBe("notes/draft.md");
    expect(useFileStore.getState().pendingLeave).toBeNull();
  });

  it("does not let a background action steal the current view", async () => {
    const outcome = await executeAppAction(
      action({
        origin: "agent",
        visibility: "silent",
        actionType: "navigation.open_view",
        args: { view: "gallery" },
      }),
    );
    expect(outcome.status).toBe("rejected");
    expect(useUiStore.getState().view).toBe("workspace");
  });

  it("opens the settings tab without changing the current file", async () => {
    const outcome = await executeAppAction(
      action({
        actionType: "settings.open_tab",
        args: { tab: "llm" },
      }),
    );
    expect(outcome.status).toBe("completed");
    expect(useUiStore.getState().view).toBe("settings");
    expect(useFileStore.getState().current?.relativePath).toBe("notes/draft.md");
  });
});
