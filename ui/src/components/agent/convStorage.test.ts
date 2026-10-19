import { describe, expect, it, vi } from "vitest";
import {
  activeConvs,
  archiveConv,
  archivedConvs,
  convContentFingerprint,
  convContentUnchanged,
  getConvIndexSync,
  isArchived,
  loadConvMessages,
  refreshConvIndex,
  rememberConvContent,
  toSidecarChatHistory,
} from "./convStorage";
import type { ConvMeta, Message } from "./types";

describe("tool decision source persistence", () => {
  it("includes provenance-only changes in save fingerprints and restores saved metadata", async () => {
    const ordinary: Message[] = [{ role: "assistant", content: "", toolCalls: [
      { name: "read_file", input: { path: "README.md" }, output: "ok", status: "done" },
    ] }];
    const snn = structuredClone(ordinary);
    snn[0].toolCalls![0].source = "snn";
    expect(convContentFingerprint(snn)).not.toEqual(convContentFingerprint(ordinary));
    invokeMock.mockResolvedValueOnce(JSON.stringify(snn));
    const restored = await loadConvMessages("snn-history-roundtrip");
    expect(restored[0].toolCalls?.[0].source).toBe("snn");
  });
});

const { invokeMock } = vi.hoisted(() => ({ invokeMock: vi.fn() }));
vi.mock("@tauri-apps/api/core", () => ({ invoke: invokeMock }));

// convStorage 派发索引变更事件依赖浏览器全局；node 测试环境补最小桩。
const g = globalThis as unknown as {
  window?: {
    location: { pathname: string };
    dispatchEvent: (event: unknown) => boolean;
    addEventListener: () => void;
    removeEventListener: () => void;
  };
  CustomEvent?: new (type: string) => unknown;
};
g.window ??= {
  location: { pathname: "/index.html" },
  dispatchEvent: () => true,
  addEventListener: () => {},
  removeEventListener: () => {},
};
g.CustomEvent ??= class {
  type: string;
  constructor(type: string) {
    this.type = type;
  }
};

describe("conversation archive helpers", () => {
  const meta = (id: string, extra: Partial<ConvMeta> = {}): ConvMeta => ({
    id,
    title: id,
    createdAt: 1,
    updatedAt: 10,
    ...extra,
  });

  it("treats missing status as active and status=archived as archived", () => {
    expect(isArchived(meta("a"))).toBe(false);
    expect(isArchived(meta("b", { status: "active" }))).toBe(false);
    expect(isArchived(meta("c", { status: "archived" }))).toBe(true);
  });

  it("keeps archived conversations out of the active list without dropping them", () => {
    const index = [
      meta("a"),
      meta("b", { status: "archived", archivedAt: 50, updatedAt: 99 }),
      meta("c"),
    ];
    expect(activeConvs(index).map((c) => c.id)).toEqual(["a", "c"]);
    expect(archivedConvs(index).map((c) => c.id)).toEqual(["b"]);
  });

  it("orders archived conversations by archivedAt desc, falling back to updatedAt", () => {
    const index = [
      meta("old", { status: "archived", archivedAt: 10 }),
      meta("new", { status: "archived", archivedAt: 90 }),
      meta("legacy", { status: "archived", updatedAt: 500 }),
    ];
    expect(archivedConvs(index).map((c) => c.id)).toEqual(["legacy", "new", "old"]);
  });

  it("does not mutate the caller's index", () => {
    const index = [meta("a"), meta("b", { status: "archived" })];
    const active = activeConvs(index);
    active.push(meta("injected"));
    expect(index).toHaveLength(2);
  });
});

describe("archiveConv cached index", () => {
  it("rebuilds the cached array so list consumers re-render", async () => {
    invokeMock.mockImplementation(async (command: string) => {
      if (command === "list_convs") {
        return [{ id: "x", title: "x", createdAt: 1, updatedAt: 2 }];
      }
      if (command === "archive_conv") {
        return { id: "x", title: "x", createdAt: 1, updatedAt: 2, status: "archived", archivedAt: 5 };
      }
      return null;
    });

    await refreshConvIndex();
    const before = getConvIndexSync();
    await archiveConv("x");
    const after = getConvIndexSync();

    // 就地改对象会让 before === after，React 跳过重渲染（归档后列表不刷新）。
    expect(after).not.toBe(before);
    expect(after.find((c) => c.id === "x")?.status).toBe("archived");
  });
});

describe("convContentFingerprint", () => {
  it("persists a generated spoken caption without sending it into task history", () => {
    const original: Message[] = [{ role: "assistant", content: "结果", blocks: [
      { type: "commentary", text: "准备读取任务", sourceSeq: 2, expressionPending: true },
    ] }];
    const spoken: Message[] = [{ ...original[0], blocks: [{ type: "commentary", text: "准备读取任务",
      sourceSeq: 2, expressionPending: true, spokenText: "好的，我看看这些任务。", tone: "自然" }] }];
    expect(convContentFingerprint(original)).not.toBe(convContentFingerprint(spoken));
    expect(toSidecarChatHistory(original)).toEqual(toSidecarChatHistory(spoken));
  });
  it("ignores streaming flags so merely opening a chat is not a content change", () => {
    const stored: Message[] = [{ role: "user", content: "你好" }];
    const opened: Message[] = [{ role: "user", content: "你好", streaming: false }];
    expect(convContentFingerprint(stored)).toBe(convContentFingerprint(opened));
  });

  it("changes when conversational content changes", () => {
    const before: Message[] = [{ role: "user", content: "你好" }];
    const after: Message[] = [
      { role: "user", content: "你好" },
      { role: "assistant", content: "在的" },
    ];
    expect(convContentFingerprint(before)).not.toBe(convContentFingerprint(after));
  });
});

describe("convContentUnchanged", () => {
  it("treats remembered messages as unchanged", () => {
    const messages: Message[] = [{ role: "user", content: "打开但不改" }];
    rememberConvContent("conv-open-only", messages);
    expect(convContentUnchanged("conv-open-only", messages)).toBe(true);
    expect(convContentUnchanged("conv-open-only", [
      ...messages,
      { role: "assistant", content: "新回复" },
    ])).toBe(false);
  });
});

describe("toSidecarChatHistory", () => {
  it("preserves SNN provenance without resending its file bodies", () => {
    const output = "unrelated decision file ".repeat(1000);
    const messages: Message[] = [{ role: "user", content: "继续" }, {
      role: "assistant", content: "分析结果", toolCalls: [
        { name: "read_file", input: { path: "decision.md" }, output, status: "done", source: "snn" },
        { name: "read_file", input: { path: "target.rs" }, output: "needed evidence", status: "done" },
      ],
    }];
    const history = toSidecarChatHistory(messages);
    expect(history[1].tool_trace[0]).toMatchObject({ source: "snn", output: "" });
    expect(history[1].tool_trace[1].output).toBe("needed evidence");
    expect(messages[1].toolCalls![0].output).toBe(output);
  });
  it("drops the welcome turn and keeps later thought text", () => {
    const messages: Message[] = [
      { role: "assistant", content: "我是 InkAgent，可以帮你搜索资料。" },
      { role: "user", content: "三开关对应三盏灯，怎么一次进门判断？" },
      { role: "assistant", content: "先开一盏灯", thought: "先开 A 等热再开 B" },
    ];

    expect(toSidecarChatHistory(messages)).toEqual([
      {
        role: "user",
        content: "三开关对应三盏灯，怎么一次进门判断？",
        thought: undefined,
        deep_analysis: [],
        mentions: [],
        attachments: [],
        tool_trace: [],
      },
      {
        role: "assistant",
        content: "先开一盏灯",
        thought: "先开 A 等热再开 B",
        deep_analysis: [],
        mentions: [],
        attachments: [],
        tool_trace: [],
      },
    ]);
  });

  it("replays bounded deep analysis stage conclusions without raw process details", () => {
    const messages: Message[] = [
      { role: "user", content: "分析为什么留存下降" },
      {
        role: "assistant",
        content: "分析完成",
        deepAnalysis: [{
          runId: "da-history",
          method: "systems_thinking",
          methodDisplayName: "系统思考",
          status: "completed",
          summary: "核心问题是激活路径变长。",
          unresolvedQuestions: ["新用户来自哪些渠道？"],
          planningThought: "不应进入历史上下文",
          stages: [{
            id: "frame",
            title: "界定系统",
            status: "completed",
            summary: "主要瓶颈位于首次价值体验之前。",
            evidenceRefs: ["ev-1"],
            assumptions: ["渠道结构没有突变"],
            unknowns: ["分渠道留存"],
            thought: "原始阶段思考不应进入历史上下文",
            interactions: [{
              id: "frame:model:1",
              kind: "model",
              status: "completed",
              thought: "内部模型过程不应进入历史上下文",
            }],
          }],
        }],
      },
    ];

    const history = toSidecarChatHistory(messages);
    expect(history[1].deep_analysis).toEqual([{
      run_id: "da-history",
      method: "systems_thinking",
      method_display_name: "系统思考",
      status: "completed",
      summary: "核心问题是激活路径变长。",
      unresolved_questions: ["新用户来自哪些渠道？"],
      stages: [{
        id: "frame",
        title: "界定系统",
        status: "completed",
        summary: "主要瓶颈位于首次价值体验之前。",
        evidence_refs: ["ev-1"],
        assumptions: ["渠道结构没有突变"],
        unknowns: ["分渠道留存"],
      }],
    }]);
    expect(JSON.stringify(history)).not.toContain("原始阶段思考");
    expect(JSON.stringify(history)).not.toContain("内部模型过程");
  });

  it("sends a bounded tool trace and still drops blocks", () => {
    const messages: Message[] = [
      { role: "user", content: "开始" },
      {
        role: "assistant",
        content: "请确认",
        thought: "先建计划",
        toolCalls: [
          { name: "create_plan", input: {}, output: "{}", status: "done" },
          { name: "read_file", input: { path: "a.md" }, output: "running", status: "running" },
        ],
        blocks: [
          { type: "thought", text: "先建计划" },
          { type: "text", text: "请确认" },
        ],
      },
    ];
    const history = toSidecarChatHistory(messages);
    expect(history[1]).not.toHaveProperty("blocks");
    expect(history[1].tool_trace).toEqual([
      { name: "create_plan", input: {}, output: "{}", status: "done" },
    ]);
    expect(history[1].content).toBe("请确认");
  });

  it("keeps recent tool outputs and drops old ones beyond the recent window", () => {
    const messages: Message[] = [{ role: "user", content: "start" }];
    for (let turn = 0; turn < 6; turn += 1) {
      messages.push({
        role: "assistant",
        content: `turn ${turn}`,
        toolCalls: [
          { name: "read_file", input: { path: `f${turn}` }, output: `out-${turn}`, status: "done" },
        ],
      });
    }
    const history = toSidecarChatHistory(messages);
    const traces = history.slice(1).map((message) => message.tool_trace[0]);
    expect(traces[0].output).toBe("");
    expect(traces[5].output).toBe("out-5");
    expect(traces[5].name).toBe("read_file");
  });
});
