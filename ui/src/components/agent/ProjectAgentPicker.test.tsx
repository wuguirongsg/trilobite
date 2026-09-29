import { beforeEach, describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";

const { convs, mockAgentState, mockProjectState, mocks } = vi.hoisted(() => {
  (globalThis as unknown as { window?: unknown }).window ??= {
    addEventListener: () => {},
    removeEventListener: () => {},
    dispatchEvent: () => true,
  };

  const mockAgentState = {
    selectedConversationId: "conv-1",
  };

  const mockProjectState = {
    navigation: null as { projectId: string; projectTitle: string } | null,
    scope: null as { projectId: string; projectTitle: string } | null,
  };

  const convs: Array<{
    id: string;
    title: string;
    projectBinding?: { projectId: string; vaultId?: string; bindingVersion?: number };
  }> = [];

  const mocks = {
    listProjects: vi.fn(),
  };

  return { convs, mockAgentState, mockProjectState, mocks };
});

vi.mock("./convStorage", () => ({
  getConvIndexSync: () => convs,
}));

vi.mock("../../stores/agentStore", () => ({
  useAgentStore: (selector: (s: typeof mockAgentState) => unknown) => selector(mockAgentState),
}));

vi.mock("../../stores/projectAgentStore", () => ({
  useProjectAgentStore: (selector: (s: typeof mockProjectState) => unknown) =>
    selector(mockProjectState),
}));

vi.mock("../../lib/tauri", () => ({
  api: {
    listProjects: (...args: unknown[]) => mocks.listProjects(...args),
    getProject: vi.fn(),
  },
}));

vi.mock("../../lib/projectConversation", () => ({
  ensureProjectBoundConversation: vi.fn(),
  unbindCurrentConversationProject: vi.fn(),
}));

import { ProjectAgentPicker } from "./ProjectAgentPicker";

describe("ProjectAgentPicker", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    convs.length = 0;
    mockAgentState.selectedConversationId = "conv-1";
    mockProjectState.navigation = null;
    mockProjectState.scope = null;
    mocks.listProjects.mockResolvedValue([
      { id: "proj-1", title: "Project One", status: "active" },
    ]);
  });

  it("renders unlocked select with default option when conversation is unbound", () => {
    convs.push({ id: "conv-1", title: "Chat", projectBinding: undefined });

    const html = renderToStaticMarkup(<ProjectAgentPicker />);
    expect(html).toContain("No project attached");
    expect(html).not.toContain("cursor-not-allowed");
    expect(html).not.toContain("disabled=\"\"");
  });

  it("renders locked disabled select with Lock icon when conversation is bound", () => {
    convs.push({
      id: "conv-1",
      title: "Project Chat",
      projectBinding: { projectId: "proj-1", vaultId: "v-1", bindingVersion: 1 },
    });
    mockProjectState.scope = { projectId: "proj-1", projectTitle: "Project One" };

    const html = renderToStaticMarkup(<ProjectAgentPicker />);
    expect(html).toContain("disabled=\"\"");
    expect(html).toContain("cursor-not-allowed");
    expect(html).toContain("Project One");
    expect(html).toContain("Project bound to conversation (locked)");
    expect(html).not.toContain("No project attached");
  });
});
