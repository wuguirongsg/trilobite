import { beforeEach, describe, expect, it, vi } from "vitest";
import { emptyBucket, useAgentStore } from "../stores/agentStore";
import { useProjectAgentStore } from "../stores/projectAgentStore";

const mocks = vi.hoisted(() => ({
  bindConversationProject: vi.fn(),
  findLatestProjectConversation: vi.fn(),
  genId: vi.fn(),
  getConvIndexSync: vi.fn(),
  getProject: vi.fn(),
  loadConvMessages: vi.fn(),
  refreshConvIndex: vi.fn(),
  saveConv: vi.fn(),
}));

vi.mock("../components/agent/convStorage", () => ({
  bindConversationProject: (...args: unknown[]) => mocks.bindConversationProject(...args),
  findLatestProjectConversation: (...args: unknown[]) => mocks.findLatestProjectConversation(...args),
  genId: (...args: unknown[]) => mocks.genId(...args),
  getConvIndexSync: (...args: unknown[]) => mocks.getConvIndexSync(...args),
  loadConvMessages: (...args: unknown[]) => mocks.loadConvMessages(...args),
  makeWelcomeMsg: vi.fn(),
  refreshConvIndex: (...args: unknown[]) => mocks.refreshConvIndex(...args),
  saveConv: (...args: unknown[]) => mocks.saveConv(...args),
  unbindConversationProject: vi.fn(),
  updateConversationProjectFocus: vi.fn(),
}));

vi.mock("./tauri", () => ({
  api: {
    getProject: (...args: unknown[]) => mocks.getProject(...args),
  },
}));

import {
  ensureProjectBoundConversation,
  hydrateScopeForConversation,
} from "./projectConversation";

beforeEach(() => {
  vi.clearAllMocks();
  useAgentStore.setState({
    selectedConversationId: "conv-1",
    conversationsById: { "conv-1": emptyBucket() },
    runsById: {},
    activeRunByConversation: {},
    pendingAuthByRun: {},
  });
  useProjectAgentStore.setState({ navigation: null, scope: null });
  mocks.getConvIndexSync.mockReturnValue([{
    id: "conv-1",
    projectBinding: {
      projectId: "e751948de788ab6a",
      vaultId: "e751948de788ab6a",
      bindingVersion: 1,
    },
    projectFocus: {
      chapterIds: [],
      materialIds: [],
      contextIds: [],
      taskIds: [],
      scopeRevision: 1,
    },
  }]);
});

describe("hydrateScopeForConversation", () => {
  it("restores project display metadata instead of exposing the project id", async () => {
    mocks.getProject.mockResolvedValue({
      project: { id: "e751948de788ab6a", title: "trilobite", path: "/workspace/trilobite" },
      workspaceProfile: { rootPath: "/workspace/trilobite", workspaceType: "code" },
    });

    await hydrateScopeForConversation("conv-1");

    expect(useProjectAgentStore.getState().scope).toMatchObject({
      projectId: "e751948de788ab6a",
      projectTitle: "trilobite",
      workspacePath: "/workspace/trilobite",
      workspaceType: "code",
    });
  });

  it("never uses the internal id as a visible title when project lookup fails", async () => {
    mocks.getProject.mockRejectedValue(new Error("unavailable"));

    await hydrateScopeForConversation("conv-1");

    const scope = useProjectAgentStore.getState().scope;
    expect(scope?.projectId).toBe("e751948de788ab6a");
    expect(scope?.projectTitle).toBe("");
  });
});

describe("ensureProjectBoundConversation", () => {
  it("binds unbound conversation in-place when bindCurrentIfUnbound is true even if user messages exist", async () => {
    useAgentStore.setState({
      selectedConversationId: "conv-unbound",
      conversationsById: {
        "conv-unbound": emptyBucket([
          { role: "user", messageId: "m-1", content: "hello world", createdAt: 1000 },
        ]),
      },
      runsById: {},
      activeRunByConversation: {},
      pendingAuthByRun: {},
    });
    mocks.getConvIndexSync.mockReturnValue([
      { id: "conv-unbound", title: "hello world", projectBinding: undefined },
    ]);
    mocks.bindConversationProject.mockResolvedValue({
      id: "conv-unbound",
      projectBinding: { projectId: "proj-123", vaultId: "v-1", bindingVersion: 1 },
      projectFocus: undefined,
    });

    const result = await ensureProjectBoundConversation({
      projectId: "proj-123",
      projectTitle: "Project Alpha",
      bindCurrentIfUnbound: true,
    });

    expect(result.convId).toBe("conv-unbound");
    expect(result.created).toBe(false);
    expect(mocks.bindConversationProject).toHaveBeenCalledWith("conv-unbound", "proj-123");
    expect(mocks.findLatestProjectConversation).not.toHaveBeenCalled();
    expect(mocks.genId).not.toHaveBeenCalled();
    expect(useProjectAgentStore.getState().scope?.projectId).toBe("proj-123");
  });

  it("switches to existing latest project conversation when bindCurrentIfUnbound is false and conversation has user messages", async () => {
    useAgentStore.setState({
      selectedConversationId: "conv-unbound",
      conversationsById: {
        "conv-unbound": emptyBucket([
          { role: "user", messageId: "m-1", content: "hello", createdAt: 1000 },
        ]),
      },
      runsById: {},
      activeRunByConversation: {},
      pendingAuthByRun: {},
    });
    mocks.getConvIndexSync.mockReturnValue([
      { id: "conv-unbound", title: "hello", projectBinding: undefined },
      { id: "conv-proj-latest", title: "proj chat", projectBinding: { projectId: "proj-123" } },
    ]);
    mocks.findLatestProjectConversation.mockReturnValue({
      id: "conv-proj-latest",
      projectBinding: { projectId: "proj-123", vaultId: "v-1", bindingVersion: 1 },
    });
    mocks.loadConvMessages.mockResolvedValue([
      { role: "user", messageId: "m-old", content: "project task", createdAt: 500 },
    ]);

    const result = await ensureProjectBoundConversation({
      projectId: "proj-123",
      projectTitle: "Project Alpha",
      bindCurrentIfUnbound: false,
    });

    expect(result.convId).toBe("conv-proj-latest");
    expect(result.created).toBe(false);
    expect(useAgentStore.getState().selectedConversationId).toBe("conv-proj-latest");
  });
});
