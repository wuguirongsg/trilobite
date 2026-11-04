import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { useAgentStore } from "../../stores/agentStore";
import type { ConvMeta } from "./types";

const { convs, mockProjectState, mockStorage } = vi.hoisted(() => {
  const mockStorage: { value: string | null } = { value: null };

  (globalThis as { localStorage?: Storage }).localStorage = {
    getItem: () => mockStorage.value,
    setItem: (_key: string, value: string) => {
      mockStorage.value = value;
    },
    removeItem: () => {
      mockStorage.value = null;
    },
    clear: () => {
      mockStorage.value = null;
    },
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

  const binding = (projectId: string) => ({
    projectId,
    vaultId: "v1",
    bindingVersion: 1,
    boundAt: 1000,
  });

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
      projectBinding: binding("proj-a"),
    },
    {
      id: "conv-3",
      title: "非项目对话 2",
      createdAt: 1000,
      updatedAt: 1000,
    },
    {
      id: "conv-4",
      title: "项目 B 对话",
      createdAt: 1000,
      updatedAt: 4000,
      projectBinding: binding("proj-b"),
    },
    // proj-a 补到 7 条：用于「默认只铺近期 5 条 + 更多」用例（时间都早于 conv-2，组内排在它之后）
    ...Array.from({ length: 6 }, (_, i) => ({
      id: `conv-a${i + 1}`,
      title: `项目 A 补充 ${i + 1}`,
      createdAt: 1000,
      updatedAt: 1999 - i,
      projectBinding: binding("proj-a"),
    })),
  ];
  return { convs, mockProjectState, mockStorage };
});

// 让 t(key) 直接返回 key，断言与界面语言无关。
vi.mock("../../i18n", () => ({
  useT: () => (key: string) => key,
}));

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
  fmtTooltipTime: (ts: number) => `T${ts}`,
  loadConvMessages: vi.fn().mockResolvedValue([]),
  makeWelcomeMsg: vi.fn(),
  updateConvTitle: vi.fn().mockResolvedValue(undefined),
  updateConvStarred: vi.fn().mockResolvedValue(true),
  // 排序沿用真实语义：本文件要验证「标星置顶」本身，mock 成空实现会让用例失去意义。
  compareConvOrder: (
    a: { starred?: boolean | null; updatedAt: number },
    b: { starred?: boolean | null; updatedAt: number },
  ) => {
    const aStar = a.starred ? 1 : 0;
    const bStar = b.starred ? 1 : 0;
    if (aStar !== bStar) return bStar - aStar;
    return b.updatedAt - a.updatedAt;
  },
}));

vi.mock("../../stores/projectAgentStore", () => ({
  useProjectAgentStore: (selector: (state: typeof mockProjectState) => unknown) =>
    selector(mockProjectState),
}));

vi.mock("../../lib/tauri", () => ({
  api: {
    listProjects: vi.fn().mockResolvedValue([
      { id: "proj-a", title: "Project A" },
      { id: "proj-b", title: "Project B" },
    ]),
  },
}));

import { HistoryPanel, buildProjectGroups, previewConvs, readCollapsedGroups, toggleCollapsedGroup } from "./HistoryPanel";

describe("HistoryPanel grouping (REQ-82)", () => {
  beforeEach(() => {
    useAgentStore.setState({
      selectedConversationId: "conv-1",
      runsById: {},
      activeRunByConversation: {},
    });
    mockProjectState.navigation = null;
    mockProjectState.scope = null;
    mockStorage.value = null;
  });

  it("lists unbound conversations first and project conversations under their project", () => {
    const html = renderToStaticMarkup(<HistoryPanel />);

    const unboundHeader = html.indexOf("agent.history_unbound");
    const idx1 = html.indexOf("非项目对话 1");
    const idx2 = html.indexOf("非项目对话 2");
    const idxA = html.indexOf("项目 A 对话");

    // 未绑定段在上，段内按 updatedAt 倒序（conv-1: 3000 > conv-3: 1000）
    expect(unboundHeader).toBeGreaterThan(-1);
    expect(unboundHeader).toBeLessThan(idx1);
    expect(idx1).toBeLessThan(idx2);
    // 项目对话排在未绑定段之后
    expect(idx2).toBeLessThan(idxA);
  });

  it("groups projects and orders groups by their most recent conversation", () => {
    const html = renderToStaticMarkup(<HistoryPanel />);

    // proj-b 组最近 updatedAt 4000 > proj-a 2000，故 B 组在前
    expect(html.indexOf("项目 B 对话")).toBeLessThan(html.indexOf("项目 A 对话"));
  });

  it("pins the navigated project group to the top", () => {
    mockProjectState.navigation = {
      projectId: "proj-a",
      projectTitle: "Project A",
    };

    const html = renderToStaticMarkup(<HistoryPanel />);
    expect(html.indexOf("项目 A 对话")).toBeLessThan(html.indexOf("项目 B 对话"));
  });

  it("hides archived conversations from the active list", () => {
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

  it("shows an empty state when every conversation is archived", () => {
    for (const conv of convs) conv.status = "archived";

    try {
      const html = renderToStaticMarkup(<HistoryPanel />);
      expect(html).toContain("agent.no_history");
      expect(html).not.toContain("非项目对话 1");
    } finally {
      for (const conv of convs) delete conv.status;
    }
  });

  it("moves the timestamp out of the row text and into a hover title", () => {
    const html = renderToStaticMarkup(<HistoryPanel />);

    // 行内不再渲染时间文本，时间改由悬停提示承载
    expect(html).toContain('title="T3000"');
    expect(html).not.toContain("昨天");
  });

  it("drops the per-row category icon and the trailing project badge", () => {
    const html = renderToStaticMarkup(<HistoryPanel />);

    // 分类图标只剩分组标题各一个，行内不再各带一个
    expect(html.match(/lucide-message-circle/g) ?? []).toHaveLength(1);
    expect(html.match(/lucide-folder-kanban/g) ?? []).toHaveLength(2);
    // 项目归属文案只在两处分组标题出现：行尾徽标已移除，不再逐行重复
    expect(html.match(/agent\.project_scope/g) ?? []).toHaveLength(2);
  });
});

describe("collapsible project groups (REQ-82)", () => {
  beforeEach(() => {
    useAgentStore.setState({
      selectedConversationId: "conv-1",
      runsById: {},
      activeRunByConversation: {},
    });
    mockProjectState.navigation = null;
    mockProjectState.scope = null;
    mockStorage.value = null;
  });

  it("renders project groups as collapsible controls that start expanded", () => {
    const html = renderToStaticMarkup(<HistoryPanel />);

    expect(html).toContain('aria-expanded="true"');
    expect(html).toContain("lucide-chevron-down");
    expect(html).not.toContain("lucide-chevron-right");
  });

  it("keeps the header but hides the rows of a project collapsed in storage", () => {
    mockStorage.value = JSON.stringify(["proj-a"]);

    const html = renderToStaticMarkup(<HistoryPanel />);

    // 项目名异步加载，静态渲染时两个分组标题都回落到中性文案；标题都还在
    expect(html.match(/agent\.project_scope/g) ?? []).toHaveLength(2);
    expect(html).not.toContain("项目 A 对话");
    expect(html).toContain('aria-expanded="false"');
    expect(html).toContain("lucide-chevron-right");
    // 其它分组不受影响
    expect(html).toContain("项目 B 对话");
  });

  it("reads an empty set when nothing or unusable data is stored", () => {
    expect([...readCollapsedGroups()]).toEqual([]);

    mockStorage.value = "{ not json";
    expect([...readCollapsedGroups()]).toEqual([]);

    mockStorage.value = JSON.stringify("proj-a");
    expect([...readCollapsedGroups()]).toEqual([]);
  });

  it("toggles a project id and persists the result", () => {
    const collapsed = toggleCollapsedGroup(new Set(), "proj-a");
    expect([...collapsed]).toEqual(["proj-a"]);
    expect(JSON.parse(mockStorage.value ?? "[]")).toEqual(["proj-a"]);

    const expanded = toggleCollapsedGroup(collapsed, "proj-a");
    expect([...expanded]).toEqual([]);
    expect(JSON.parse(mockStorage.value ?? "[]")).toEqual([]);
  });
});


describe("project group preview (REQ-82)", () => {
  beforeEach(() => {
    useAgentStore.setState({
      selectedConversationId: "conv-1",
      runsById: {},
      activeRunByConversation: {},
    });
    mockProjectState.navigation = null;
    mockProjectState.scope = null;
    mockStorage.value = null;
  });

  it("caps a project group at its five most recent conversations", () => {
    const html = renderToStaticMarkup(<HistoryPanel />);

    // proj-a 共 7 条：默认铺出前 5 条（conv-2 + 补充 1..4），其余折起
    expect(html).toContain("项目 A 对话");
    expect(html).toContain("项目 A 补充 4");
    expect(html).not.toContain("项目 A 补充 5");
    expect(html).not.toContain("项目 A 补充 6");
  });

  it("shows a 更多 entry with the hidden count and no 收起 before expanding", () => {
    const html = renderToStaticMarkup(<HistoryPanel />);

    // 只有超过 5 条的 proj-a 需要「更多」，隐藏 2 条；未展开时不出现「收起」
    expect(html.match(/agent\.history_show_more/g) ?? []).toHaveLength(1);
    expect(html).toContain("+2");
    expect(html).not.toContain("agent.history_show_less");
  });
});


describe("conversation row actions (FIX)", () => {
  beforeEach(() => {
    useAgentStore.setState({
      selectedConversationId: "conv-1",
      runsById: {},
      activeRunByConversation: {},
    });
    mockProjectState.navigation = null;
    mockProjectState.scope = null;
    mockStorage.value = null;
  });

  it("renders per-row rename/archive/delete actions", () => {
    const html = renderToStaticMarkup(<HistoryPanel />);

    expect(html).toContain('title="agent.rename_conv"');
    expect(html).toContain('title="agent.archive_conv"');
    expect(html).toContain('title="agent.delete_conv"');
  });

  it("does not render a dialog until a row action is triggered", () => {
    const html = renderToStaticMarkup(<HistoryPanel />);

    // 重命名/删除对话框只在点击后出现，初始渲染不应有模态。
    expect(html).not.toContain('aria-modal="true"');
  });
});



describe("项目全量展示与日常会话折叠 (REQ-93)", () => {
  beforeEach(() => {
    useAgentStore.setState({
      selectedConversationId: "conv-1",
      runsById: {},
      activeRunByConversation: {},
    });
    mockProjectState.navigation = null;
    mockProjectState.scope = null;
    mockStorage.value = null;
  });

  it("renders a hover-revealed start-conversation button on each project header", () => {
    const html = renderToStaticMarkup(<HistoryPanel />);

    // proj-a / proj-b 两个项目分组各一个「+」入口
    expect(html.match(/title="agent\.history_start_project_conv"/g) ?? []).toHaveLength(2);
  });

  it("caps the daily chats section at five and offers an expand entry", () => {
    // 原有 2 条日常会话 + 临时 5 条 = 7 条，应只铺 5 条并显示「更多 +2」
    const added: ConvMeta[] = Array.from({ length: 5 }, (_, i) => ({
      id: `conv-u${i + 1}`,
      title: `日常补充 ${i + 1}`,
      createdAt: 1000,
      updatedAt: 500 - i,
    }));
    convs.push(...added);

    try {
      const html = renderToStaticMarkup(<HistoryPanel />);

      expect(html).toContain("日常补充 1");
      expect(html).toContain("日常补充 3");
      expect(html).not.toContain("日常补充 4");
      expect(html).not.toContain("日常补充 5");
      // 日常会话段的「更多」与 +2 隐藏计数
      expect(html).toContain("agent.history_show_more");
      expect(html).toContain("+2");
    } finally {
      convs.splice(convs.length - added.length, added.length);
    }
  });

  it("buildProjectGroups lists projects without conversations after those with conversations", () => {
    const bound = (id: string, projectId: string, updatedAt: number): ConvMeta => ({
      id,
      title: id,
      createdAt: 0,
      updatedAt,
      projectBinding: { projectId, vaultId: "v1", bindingVersion: 1, boundAt: 0 },
    });

    const groups = buildProjectGroups(
      [bound("c1", "proj-a", 100), bound("c2", "proj-b", 200)],
      [
        { id: "proj-a", title: "A" },
        { id: "proj-b", title: "B" },
        { id: "proj-c", title: "C" },
      ],
    );

    // 有会话的按最近会话倒序，无会话的（proj-c）排在其后
    expect(groups.map((g) => g.projectId)).toEqual(["proj-b", "proj-a", "proj-c"]);
    expect(groups[2].hasConvs).toBe(false);
    expect(groups[2].convs).toEqual([]);
    expect(groups[2].title).toBe("C");
  });

  it("buildProjectGroups keeps a project that has no conversation at all", () => {
    const groups = buildProjectGroups([], [{ id: "proj-z", title: "Z" }]);

    expect(groups).toHaveLength(1);
    expect(groups[0].projectId).toBe("proj-z");
    expect(groups[0].hasConvs).toBe(false);
  });

  it("buildProjectGroups pins the navigated project above everything else", () => {
    const bound = (id: string, projectId: string, updatedAt: number): ConvMeta => ({
      id,
      title: id,
      createdAt: 0,
      updatedAt,
      projectBinding: { projectId, vaultId: "v1", bindingVersion: 1, boundAt: 0 },
    });

    const groups = buildProjectGroups(
      [bound("c1", "proj-a", 100)],
      [
        { id: "proj-a", title: "A" },
        { id: "proj-z", title: "Z" },
      ],
      "proj-z",
    );

    expect(groups[0].projectId).toBe("proj-z");
  });
});


describe("star pinning and note markers (REQ-175 / REQ-176)", () => {
  beforeEach(() => {
    useAgentStore.setState({
      selectedConversationId: "conv-1",
      runsById: {},
      activeRunByConversation: {},
    });
    mockProjectState.navigation = null;
    mockProjectState.scope = null;
    mockStorage.value = null;
  });

  afterEach(() => {
    for (const conv of convs) {
      delete conv.starred;
      delete conv.note;
    }
  });

  it("pins a starred conversation above newer ones in the same section", () => {
    // conv-3（updatedAt 1000）平时排在 conv-1（3000）之后，标星后应置顶到日常会话段首位。
    convs[2].starred = true;

    const html = renderToStaticMarkup(<HistoryPanel />);
    expect(html.indexOf("非项目对话 2")).toBeLessThan(html.indexOf("非项目对话 1"));
    // 行首星标按钮在已标星时带 aria-pressed=true，并使用金黄色（REQ-175）
    expect(html).toContain('aria-pressed="true"');
    expect(html).toContain("#E8B33A");
  });

  it("falls back to plain time order when nothing is starred", () => {
    const html = renderToStaticMarkup(<HistoryPanel />);
    expect(html.indexOf("非项目对话 1")).toBeLessThan(html.indexOf("非项目对话 2"));
    // 未标星时行首是悬停才露出的空心星：按钮仍在，但没有任何一行标记为已标星
    expect(html).not.toContain('aria-pressed="true"');
  });

  it("marks only conversations that carry a note", () => {
    convs[0].note = "第一行\n第二行";

    const html = renderToStaticMarkup(<HistoryPanel />);
    expect(html).toContain("lucide-sticky-note");
    expect(html).toContain("agent.note_preview");
  });
});

describe("starred conversations do not consume the preview limit (REQ-175 补充)", () => {
  beforeEach(() => {
    useAgentStore.setState({
      selectedConversationId: "conv-1",
      runsById: {},
      activeRunByConversation: {},
    });
    mockProjectState.navigation = null;
    mockProjectState.scope = null;
    mockStorage.value = null;
  });

  afterEach(() => {
    for (const conv of convs) {
      delete conv.starred;
    }
  });

  /** 在未绑定会话段临时追加 n 条普通会话，返回被追加的对象，供用例结束后摘掉。 */
  function pushUnbound(n: number): ConvMeta[] {
    const added: ConvMeta[] = Array.from({ length: n }, (_, i) => ({
      id: `conv-s${i + 1}`,
      title: `星标补充 ${i + 1}`,
      createdAt: 1000,
      updatedAt: 900 - i,
    }));
    convs.push(...added);
    return added;
  }

  it("keeps all starred rows and still shows five unstarred ones", () => {
    // 日常会话段原有 2 条 + 补充 6 条 = 8 条未标星；把时间最旧的 2 条标星（它们本来会被折进「更多」）。
    const added = pushUnbound(6);
    added[4].starred = true; // 星标补充 5
    added[5].starred = true; // 星标补充 6
    try {
      const html = renderToStaticMarkup(<HistoryPanel />);

      // 标星两行常驻，即使超出 5 条上限也不被折叠
      expect(html).toContain("星标补充 5");
      expect(html).toContain("星标补充 6");
      // 剩下 6 条未标星只铺 5 条：「星标补充 4」应仍折在「更多」后
      expect(html).toContain("星标补充 3");
      expect(html).not.toContain("星标补充 4");
      expect(html).toContain("agent.history_show_more +1");
      // 标星仍置顶：星标补充 5（updatedAt 896）排在最新的普通会话「非项目对话 1」之前
      expect(html.indexOf("星标补充 5")).toBeLessThan(html.indexOf("非项目对话 1"));
    } finally {
      convs.splice(convs.length - added.length, added.length);
    }
  });

  it("shows every starred row even when starred count exceeds the limit", () => {
    // 6 条标星 + 2 条未标星：标星全显、未标星也只有 2 条（低于上限），日常会话段不应出现「更多」。
    convs[0].starred = true; // 非项目对话 1
    convs[2].starred = true; // 非项目对话 2
    const added = pushUnbound(6);
    for (const conv of added) conv.starred = true;
    try {
      const html = renderToStaticMarkup(<HistoryPanel />);

      expect(html).toContain("非项目对话 1");
      expect(html).toContain("非项目对话 2");
      for (const conv of added) expect(html).toContain(conv.title);
      // 未标星 0 条 → 日常会话段没有「更多 +0」
      expect(html).not.toContain("agent.history_show_more +0");
    } finally {
      convs.splice(convs.length - added.length, added.length);
    }
  });

  it("previewConvs keeps starred rows out of the limit", () => {
    const make = (id: string, updatedAt: number, starred = false): ConvMeta => ({
      id,
      title: id,
      createdAt: 0,
      updatedAt,
      starred,
    });
    const list = [
      make("star-1", 10, true),
      make("star-2", 9, true),
      ...Array.from({ length: 7 }, (_, i) => make(`plain-${i + 1}`, 100 - i)),
    ];

    const preview = previewConvs(list, false);
    expect(preview.rows.map((c) => c.id)).toEqual([
      "star-1",
      "star-2",
      "plain-1",
      "plain-2",
      "plain-3",
      "plain-4",
      "plain-5",
    ]);
    expect(preview.restCount).toBe(7);
    expect(preview.hiddenCount).toBe(2);

    const expanded = previewConvs(list, true);
    expect(expanded.rows).toHaveLength(9);
    expect(expanded.hiddenCount).toBe(0);
    // 未标星不足上限时既不截断也不需要「更多」
    const few = previewConvs([make("a", 1, true), make("b", 2)], false);
    expect(few.restCount).toBe(1);
    expect(few.hiddenCount).toBe(0);
  });
});
