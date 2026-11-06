import { beforeEach, describe, expect, it, vi } from "vitest";
const speechMocks = vi.hoisted(() => ({ speak: vi.fn() }));
vi.mock("./voice/controller", () => ({ speakAgentText: speechMocks.speak }));
vi.mock("@tauri-apps/api/event", () => ({ listen: vi.fn(async () => () => undefined) }));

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
import { currentUiSnapshot, executeAppAction, startAppActionBridge } from "./appActions";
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
    createdAt: new Date().toISOString(),
    expiresAt: new Date(Date.now() + 120000).toISOString(),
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
  it("does not finish a speech action until its player reports completion", async () => {
    let ended!: (value: unknown) => void;
    speechMocks.speak.mockImplementation(() => new Promise((resolve) => { ended = resolve; }));
    let completed = false;
    const pending = executeAppAction(action({ actionType: "voice.speak_text", args: { text: "介绍。", tone: "自然" } }));
    void pending.then(() => { completed = true; });
    await vi.waitFor(() => expect(speechMocks.speak).toHaveBeenCalledTimes(1));
    expect(completed).toBe(false);
    ended({ status: "completed", playback_completed: true, message: "player ended" });
    expect(await pending).toMatchObject({ status: "completed", result: { playback_completed: true } });
  });
  it("interrupts speech when the page changes instead of reporting it played", async () => {
    speechMocks.speak.mockImplementation((_action, signal: AbortSignal) => new Promise((resolve) => {
      signal.addEventListener("abort", () => resolve({ status: "interrupted", playback_completed: false, message: "page changed" }));
    }));
    const pending = executeAppAction(action({ actionType: "voice.speak_text" }));
    await vi.waitFor(() => expect(speechMocks.speak).toHaveBeenCalledTimes(1));
    useUiStore.setState({ view: "settings" });
    expect(await pending).toMatchObject({ status: "needs_user", result: { playback_completed: false, interrupted: true } });
  });
  it("expires persisted pending speech on UI reload without replaying it", async () => {
    vi.stubGlobal("window", { __TAURI_INTERNALS__: {} });
    vi.mocked(api.reportAppUiState).mockResolvedValue(undefined);
    vi.mocked(api.ackAppAction).mockResolvedValue(undefined);
    vi.mocked(api.listPendingAppActions).mockResolvedValue([action({ actionType: "voice.speak_text" })]);
    const stop = startAppActionBridge();
    try {
      await vi.waitFor(() => expect(api.ackAppAction).toHaveBeenCalledWith(expect.objectContaining({ status: "expired", result: { playback_completed: false } })));
      expect(speechMocks.speak).not.toHaveBeenCalled();
    } finally { stop(); vi.unstubAllGlobals(); }
  });
  it("reports the browsed workspace project separately from the application vault", () => {
    expect(currentUiSnapshot().workspaceProjectId).toBe("browsed-project");
  });

  it("rejects an expired queued navigation without changing the page", async () => {
    const result = await executeAppAction(action({ expiresAt: new Date(Date.now() - 1000).toISOString() }));
    expect(result.status).toBe("expired");
    expect(useUiStore.getState().view).toBe("workspace");
  });

  it("does not open a file after the target workspace project changed", async () => {
    const result = await executeAppAction(action({ actionType: "workspace.open_file", args: { path: "README.md" }, projectId: "old-project" }));
    expect(result.code).toBe("stale_context");
    expect(apiMock.readWorkspaceFile).not.toHaveBeenCalled();
  });

  it("rechecks the expected project after awaiting the leave decision", async () => {
    const original = useFileStore.getState().confirmLeave;
    useFileStore.setState({ confirmLeave: async () => { useFileStore.setState({ projectId: "new-project" }); return true; } });
    try {
      const result = await executeAppAction(action({ actionType: "workspace.open_file", args: { path: "README.md" }, projectId: "browsed-project" }));
      expect(result.code).toBe("stale_context");
      expect(apiMock.readWorkspaceFile).not.toHaveBeenCalled();
    } finally {
      useFileStore.setState({ confirmLeave: original });
    }
  });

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
