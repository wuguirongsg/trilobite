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
  unbindConversationProject: vi.fn(),
}));

vi.mock("../components/agent/convStorage", () => ({
  bindConversationProject: (...args: unknown[]) => mocks.bindConversationProject(...args),
  findLatestProjectConversation: (...args: unknown[]) => mocks.findLatestProjectConversation(...args),
  genId: (...args: unknown[]) => mocks.genId(...args),
  getConvIndexSync: (...args: unknown[]) => mocks.getConvIndexSync(...args),
  loadConvMessages: (...args: unknown[]) => mocks.loadConvMessages(...args),
  makeWelcomeMsg: () => ({ role: "assistant", messageId: "welcome", content: "", createdAt: 0 }),
  refreshConvIndex: (...args: unknown[]) => mocks.refreshConvIndex(...args),
  saveConv: (...args: unknown[]) => mocks.saveConv(...args),
  unbindConversationProject: (...args: unknown[]) => mocks.unbindConversationProject(...args),
  updateConversationProjectFocus: vi.fn(),
}));

vi.mock("./tauri", () => ({
  api: {
    getProject: (...args: unknown[]) => mocks.getProject(...args),
  },
}));

import {
  ensureGlobalAgentDefaultUnbound,
  ensureProjectBoundConversation,
  hydrateScopeForConversation,
  startProjectConversation,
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
  it("returns the latest in-memory reply when a disk read races background output", async () => {
    useAgentStore.getState().setMessages("conv-1", [
      { role: "user", messageId: "current-user", content: "other project" },
    ]);
    mocks.findLatestProjectConversation.mockReturnValue({
      id: "project-target", projectBinding: { projectId: "proj-target" },
    });
    const current = [
      { role: "user" as const, messageId: "u", content: "task" },
      { role: "assistant" as const, messageId: "a", content: "new reply", streaming: false },
    ];
    mocks.loadConvMessages.mockImplementation(async () => {
      useAgentStore.getState().setMessages("project-target", current);
      return current.slice(0, 1);
    });
    const result = await ensureProjectBoundConversation({
      projectId: "proj-target", projectTitle: "Target", preferCurrentIfCompatible: false,
    });
    expect(result.messages).toBe(current);
    expect(useAgentStore.getState().conversationsById["project-target"].messages).toBe(current);
  });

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


describe("startProjectConversation 的绑定豁免（REQ-93）", () => {
  it("发起项目会话后，全局视图的残留清理不会解掉刚建立的绑定", async () => {
    mocks.genId.mockReturnValue("conv-new");
    mocks.bindConversationProject.mockResolvedValue({
      id: "conv-new",
      projectBinding: { projectId: "proj-9", vaultId: "proj-9", bindingVersion: 1 },
    });
    mocks.getConvIndexSync.mockReturnValue([
      {
        id: "conv-new",
        projectBinding: { projectId: "proj-9", vaultId: "proj-9", bindingVersion: 1 },
      },
    ]);

    const convId = await startProjectConversation({
      projectId: "proj-9",
      projectTitle: "Project Nine",
      t: ((key: string) => key) as never,
    });

    expect(convId).toBe("conv-new");
    expect(mocks.bindConversationProject).toHaveBeenCalledWith("conv-new", "proj-9");
    expect(useProjectAgentStore.getState().scope?.projectId).toBe("proj-9");

    await ensureGlobalAgentDefaultUnbound();

    expect(mocks.unbindConversationProject).not.toHaveBeenCalled();
    expect(useProjectAgentStore.getState().scope?.projectId).toBe("proj-9");
  });

  it("离开项目页后残留的空对话绑定仍会被清掉", async () => {
    useAgentStore.setState({
      selectedConversationId: "conv-leftover",
      conversationsById: { "conv-leftover": emptyBucket() },
      runsById: {},
      activeRunByConversation: {},
      pendingAuthByRun: {},
    });
    mocks.getConvIndexSync.mockReturnValue([
      {
        id: "conv-leftover",
        projectBinding: { projectId: "proj-1", vaultId: "proj-1", bindingVersion: 1 },
      },
    ]);

    await ensureGlobalAgentDefaultUnbound();

    expect(mocks.unbindConversationProject).toHaveBeenCalledWith("conv-leftover");
  });
});
