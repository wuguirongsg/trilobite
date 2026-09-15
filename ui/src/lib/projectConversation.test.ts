import { beforeEach, describe, expect, it, vi } from "vitest";
import { emptyBucket, useAgentStore } from "../stores/agentStore";
import { useProjectAgentStore } from "../stores/projectAgentStore";

const mocks = vi.hoisted(() => ({
  getConvIndexSync: vi.fn(),
  getProject: vi.fn(),
}));

vi.mock("../components/agent/convStorage", () => ({
  bindConversationProject: vi.fn(),
  findLatestProjectConversation: vi.fn(),
  genId: vi.fn(),
  getConvIndexSync: (...args: unknown[]) => mocks.getConvIndexSync(...args),
  loadConvMessages: vi.fn(),
  makeWelcomeMsg: vi.fn(),
  refreshConvIndex: vi.fn(),
  saveConv: vi.fn(),
  unbindConversationProject: vi.fn(),
  updateConversationProjectFocus: vi.fn(),
}));

vi.mock("./tauri", () => ({
  api: {
    getProject: (...args: unknown[]) => mocks.getProject(...args),
  },
}));

import { hydrateScopeForConversation } from "./projectConversation";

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
