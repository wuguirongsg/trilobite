import { beforeEach, describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { useAgentStore } from "../../stores/agentStore";
import type { ConvMeta } from "./types";

const { convs, mockProjectState } = vi.hoisted(() => {
  (globalThis as { localStorage?: Storage }).localStorage ??= {
    getItem: () => null,
    setItem: () => {},
    removeItem: () => {},
    clear: () => {},
    key: () => null,
    length: 0,
  } as Storage;

  (globalThis as unknown as { window?: unknown }).window ??= {
    addEventListener: () => {},
    removeEventListener: () => {},
    dispatchEvent: () => true,
  };

  const mockProjectState = {
    navigation: null as { projectId: string; projectTitle: string } | null,
    scope: null as { projectId: string; projectTitle: string; bindingVersion: number; scopeRevision: number } | null,
  };

  const convs: ConvMeta[] = [
    {
      id: "conv-1",
      title: "非项目对话 1",
      createdAt: 1000,
      updatedAt: 3000,
    },
    {
      id: "conv-2",
      title: "项目 A 对话",
      createdAt: 1000,
      updatedAt: 2000,
      projectBinding: {
        projectId: "proj-a",
        vaultId: "v1",
        bindingVersion: 1,
        boundAt: 1000,
      },
    },
    {
      id: "conv-3",
      title: "非项目对话 2",
      createdAt: 1000,
      updatedAt: 1000,
    },
  ];
  return { convs, mockProjectState };
});

vi.mock("./convStorage", () => ({
  getConvIndexSync: () => convs,
  refreshConvIndex: vi.fn().mockResolvedValue(convs),
  deleteConv: vi.fn(),
  archiveConv: vi.fn().mockResolvedValue(undefined),
  unarchiveConv: vi.fn().mockResolvedValue(undefined),
  isArchived: (meta: { status?: string | null }) => meta.status === "archived",
  activeConvs: (list: { status?: string | null }[]) =>
    list.filter((c) => c.status !== "archived"),
  archivedConvs: (list: { status?: string | null }[]) =>
    list.filter((c) => c.status === "archived"),
  fmtDate: () => "昨天",
  loadConvMessages: vi.fn().mockResolvedValue([]),
  makeWelcomeMsg: vi.fn(),
}));

vi.mock("../../stores/projectAgentStore", () => ({
  useProjectAgentStore: (selector: (state: typeof mockProjectState) => unknown) =>
    selector(mockProjectState),
}));

vi.mock("../../lib/tauri", () => ({
  api: {
    listProjects: vi.fn().mockResolvedValue([
      { id: "proj-a", title: "Project A" },
    ]),
  },
}));

import { HistoryPanel } from "./HistoryPanel";

describe("HistoryPanel sorting", () => {
  beforeEach(() => {
    useAgentStore.setState({
      selectedConversationId: "conv-1",
      runsById: {},
      activeRunByConversation: {},
    });
    mockProjectState.navigation = null;
    mockProjectState.scope = null;
  });

  it("keeps pure updatedAt order when viewing conversations even if a project scope is active", () => {
    // 模拟选中带有项目绑定的对话（激活了 scope，但并未在项目页导航）
    mockProjectState.scope = {
      projectId: "proj-a",
      projectTitle: "Project A",
      bindingVersion: 1,
      scopeRevision: 1,
    };
    mockProjectState.navigation = null;

    const html = renderToStaticMarkup(<HistoryPanel />);
    const idx1 = html.indexOf("非项目对话 1");
    const idx2 = html.indexOf("项目 A 对话");
    const idx3 = html.indexOf("非项目对话 2");

    // 应该保持稳定的更新时间倒序 (conv-1: 3000 > conv-2: 2000 > conv-3: 1000)
    expect(idx1).toBeLessThan(idx2);
    expect(idx2).toBeLessThan(idx3);
  });

  it("prioritizes project conversations when navigating within that project", () => {
    // 用户在项目视图浏览 proj-a
    mockProjectState.navigation = {
      projectId: "proj-a",
      projectTitle: "Project A",
    };
    mockProjectState.scope = null;

    const html = renderToStaticMarkup(<HistoryPanel />);
    const idx1 = html.indexOf("非项目对话 1");
    const idx2 = html.indexOf("项目 A 对话");
    const idx3 = html.indexOf("非项目对话 2");

    // 项目 A 对话被置顶到最前
    expect(idx2).toBeLessThan(idx1);
    expect(idx1).toBeLessThan(idx3);
  });

  it("hides archived conversations from the active list", () => {
    mockProjectState.navigation = null;
    mockProjectState.scope = null;
    convs[2].status = "archived";

    try {
      const html = renderToStaticMarkup(<HistoryPanel />);
      expect(html).toContain("非项目对话 1");
      expect(html).toContain("项目 A 对话");
      expect(html).not.toContain("非项目对话 2");
    } finally {
      delete convs[2].status;
    }
  });
});
