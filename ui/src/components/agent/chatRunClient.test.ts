import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { emptyBucket, useAgentStore } from "../../stores/agentStore";
import type { Message } from "./types";

const mocks = vi.hoisted(() => ({
  narration: vi.fn(),
  stopVoice: vi.fn(),
  postSidecar: vi.fn(),
  resolveSidecarPort: vi.fn(),
  parseSse: vi.fn(),
  requestSidecarJson: vi.fn(),
  saveConv: vi.fn(),
  markConvCompressed: vi.fn(),
  loadConvMessages: vi.fn(),
}));

vi.mock("../../lib/sidecar", () => ({
  SidecarNotReadyError: class SidecarNotReadyError extends Error {
    reason: string;
    constructor(reason: string) {
      super(reason);
      this.reason = reason;
    }
  },
  resolveSidecarPort: (...args: unknown[]) => mocks.resolveSidecarPort(...args),
  postSidecar: (...args: unknown[]) => mocks.postSidecar(...args),
  parseSse: (...args: unknown[]) => mocks.parseSse(...args),
  requestSidecarJson: (...args: unknown[]) => mocks.requestSidecarJson(...args),
  sidecarUrl: (port: number, path: string) => `http://localhost:${port}${path}`,
}));

vi.mock("../../lib/voice/controller", () => ({ narrateRun: mocks.narration, stopVoice: mocks.stopVoice }));

vi.mock("../../lib/agentPlans", () => ({ loadAgentPlan: vi.fn() }));

vi.mock("./convStorage", () => ({
  saveConv: (...args: unknown[]) => mocks.saveConv(...args),
  markConvCompressed: (...args: unknown[]) => mocks.markConvCompressed(...args),
  toSidecarChatHistory: () => [],
  loadConvMessages: (...args: unknown[]) => mocks.loadConvMessages(...args),
}));

import { restoreChatRuns, startChatRun, stopConversationRun } from "./chatRunClient";

type StreamEvent = { type: string; [key: string]: unknown };

function fromEvents(events: StreamEvent[]) {
  return (async function* () {
    for (const event of events) yield event;
  })();
}

function neverStream() {
  return {
    [Symbol.asyncIterator]() {
      return this;
    },
    next(): Promise<IteratorResult<StreamEvent>> {
      return new Promise(() => undefined);
    },
  };
}

function controllableStream() {
  const queue: StreamEvent[] = [];
  let resolveNext: ((result: IteratorResult<StreamEvent>) => void) | null = null;
  let done = false;
  const iterator = {
    [Symbol.asyncIterator]() {
      return this;
    },
    next(): Promise<IteratorResult<StreamEvent>> {
      if (queue.length > 0) {
        return Promise.resolve({ value: queue.shift() as StreamEvent, done: false });
      }
      if (done) {
        return Promise.resolve({ value: undefined as never, done: true });
      }
      return new Promise((resolve) => {
        resolveNext = resolve;
      });
    },
  };
  return {
    iterator,
    push(event: StreamEvent) {
      if (resolveNext) {
        const resolve = resolveNext;
        resolveNext = null;
        resolve({ value: event, done: false });
      } else {
        queue.push(event);
      }
    },
    end() {
      done = true;
      if (resolveNext) {
        const resolve = resolveNext;
        resolveNext = null;
        resolve({ value: undefined as never, done: true });
      }
    },
  };
}

async function flush() {
  await Promise.resolve();
  await Promise.resolve();
  await new Promise((resolve) => setTimeout(resolve, 0));
}

async function flushStreamChunks() {
  await new Promise((resolve) => setTimeout(resolve, 60));
  await flush();
}

function userMessage(id: string, content = "hello"): Message {
  return { role: "user", messageId: id, turnId: `turn-${id}`, content };
}

function startArgs(conversationId: string, user: Message) {
  return {
    conversationId,
    userMessage: user,
    historyMessages: [user],
    inference: { reasoning_effort: "provider_default", max_output_tokens: null, temperature: null },
    enabledSkills: [],
    projectScope: null,
    t: ((key: string, params?: Record<string, unknown>) =>
      params?.error ? `${key}: ${params.error}` : key) as never,
  };
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.stubGlobal("window", {
    dispatchEvent: vi.fn(),
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
  });
  mocks.resolveSidecarPort.mockResolvedValue(1234);
  useAgentStore.setState({
    selectedConversationId: "c1",
    conversationsById: { c1: emptyBucket(), c2: emptyBucket() },
    runsById: {},
    activeRunByConversation: {},
    pendingAuthByRun: {},
  });
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("startChatRun", () => {
  it("routes stream events into the target conversation only", async () => {
    mocks.postSidecar.mockResolvedValue({ ok: true });
    mocks.parseSse.mockImplementation(() => fromEvents([{ type: "token", content: "hi" }, { type: "done" }]));

    await startChatRun(startArgs("c1", userMessage("u1")));

    const state = useAgentStore.getState();
    const messages = state.conversationsById.c1.messages;
    expect(messages).toHaveLength(2);
    expect(messages[1].role).toBe("assistant");
    expect(messages[1].content).toBe("hi");
    expect(messages[1].streaming).toBe(false);
    expect(messages[1].completedAt).toEqual(expect.any(Number));
    expect(state.activeRunByConversation.c1).toBeUndefined();
    expect(state.conversationsById.c2.messages).toEqual([]);
  });

  it("records an error without leaving the conversation running", async () => {
    mocks.parseSse.mockImplementation(() => fromEvents([{ type: "error", message: "boom" }]));

    await startChatRun(startArgs("c1", userMessage("u1")));

    const state = useAgentStore.getState();
    expect(state.conversationsById.c1.messages[1].content).toContain("boom");
    expect(state.conversationsById.c1.messages[1].completedAt).toEqual(expect.any(Number));
    expect(state.activeRunByConversation.c1).toBeUndefined();
  });

  it("marks completion time only on the assistant reply, never on the user message", async () => {
    mocks.postSidecar.mockResolvedValue({ ok: true });
    mocks.parseSse.mockImplementation(() => fromEvents([{ type: "token", content: "hi" }, { type: "done" }]));

    await startChatRun(startArgs("c1", userMessage("u1")));

    const messages = useAgentStore.getState().conversationsById.c1.messages;
    expect(messages[1].completedAt).toEqual(expect.any(Number));
    // 助手回复的完成时间不早于开始时间
    expect(messages[1].completedAt as number).toBeGreaterThanOrEqual(messages[1].createdAt as number);
    expect(messages[0].completedAt).toBeUndefined();
  });

  it("keeps SNN provenance distinct from later model calls to the same tool", async () => {
    mocks.postSidecar.mockResolvedValue({ ok: true });
    mocks.parseSse.mockImplementation(() => fromEvents([
      { type: "tool_start", name: "read_file", input: { path: "README.md" }, source: "snn", seq: 1 },
      { type: "tool_end", name: "read_file", output: "readme", ok: true, source: "snn", seq: 2 },
      { type: "tool_start", name: "read_file", input: { path: "config.json", source: "snn" }, seq: 3 },
      { type: "tool_end", name: "read_file", output: "config", ok: false, seq: 4 },
      { type: "done", seq: 5 },
    ]));
    await startChatRun(startArgs("c1", userMessage("u1")));
    const assistant = useAgentStore.getState().conversationsById.c1.messages[1];
    expect(assistant.toolCalls?.map((tool) => [tool.source, tool.status])).toEqual([
      ["snn", "done"], [undefined, "error"],
    ]);
    expect(assistant.blocks?.filter((block) => block.type === "tool").map((block) => block.type === "tool" ? block.tool.source : null))
      .toEqual(["snn", undefined]);
    expect(mocks.saveConv).toHaveBeenCalledWith("c1", expect.arrayContaining([
      expect.objectContaining({ role: "assistant", toolCalls: expect.arrayContaining([expect.objectContaining({ source: "snn" })]) }),
    ]), expect.any(String));
  });

  it("marks a tool as error from tool_end ok=false", async () => {
    mocks.postSidecar.mockResolvedValue({ ok: true });
    mocks.parseSse.mockImplementation(() =>
      fromEvents([
        { type: "tool_start", name: "shell_command", input: { command: "ls" } },
        { type: "tool_end", name: "shell_command", output: "未知工具: shell_command", ok: false },
        { type: "done" },
      ]),
    );

    await startChatRun(startArgs("c1", userMessage("u1")));

    const assistant = useAgentStore.getState().conversationsById.c1.messages[1];
    const toolBlock = assistant.blocks?.find((block) => block.type === "tool");
    expect(toolBlock && toolBlock.type === "tool" ? toolBlock.tool.status : null).toBe("error");
  });

  it("tracks explicit self-evolution lifecycle events while the run is active", async () => {
    const stream = controllableStream();
    mocks.postSidecar.mockResolvedValue({ session_id: "c1" });
    mocks.parseSse.mockImplementation(() => stream.iterator);

    const pending = startChatRun(startArgs("c1", userMessage("u1")));
    await flush();
    const runId = useAgentStore.getState().activeRunByConversation.c1;

    stream.push({
      type: "evolution_state",
      active: true,
      phase: "modifying",
      detail: "ui/src/App.tsx",
    });
    await flush();
    expect(useAgentStore.getState().runsById[runId].evolution).toEqual({
      phase: "modifying",
      detail: "ui/src/App.tsx",
    });

    stream.push({ type: "evolution_state", active: true, phase: "validating", detail: "pnpm test" });
    await flush();
    expect(useAgentStore.getState().runsById[runId].evolution?.phase).toBe("validating");

    stream.push({ type: "evolution_state", active: false, phase: "completed" });
    await flush();
    expect(useAgentStore.getState().runsById[runId].evolution).toBeUndefined();

    stream.push({ type: "done" });
    stream.end();
    await pending;
  });
});

describe("stopConversationRun", () => {
  it("cancels only the selected conversation's run", async () => {
    mocks.postSidecar.mockImplementation(async (_port, path) => ({ path }));
    mocks.parseSse.mockImplementation(() => neverStream());

    void startChatRun(startArgs("c1", userMessage("u1")));
    void startChatRun(startArgs("c2", userMessage("u2")));
    await flush();

    const runC1 = useAgentStore.getState().activeRunByConversation.c1;
    const runC2 = useAgentStore.getState().activeRunByConversation.c2;
    expect(runC1).toBeTruthy();
    expect(runC2).toBeTruthy();

    stopConversationRun("c1");
    await flush();

    expect(mocks.postSidecar).toHaveBeenCalledWith(1234, `/runs/${runC1}/cancel`, {});
    expect(mocks.postSidecar).not.toHaveBeenCalledWith(1234, `/runs/${runC2}/cancel`, {});
  });
});

describe("parallel conversations", () => {
  it("keeps live replies when switching back with an older disk snapshot", async () => {
    const streams = new Map<string, ReturnType<typeof controllableStream>>();
    mocks.postSidecar.mockImplementation(async (_port, _path, body) => body);
    mocks.parseSse.mockImplementation((response: { session_id: string }) => {
      const stream = controllableStream();
      streams.set(response.session_id, stream);
      return stream.iterator;
    });
    const u1 = userMessage("switch-u1");
    const u2 = userMessage("switch-u2");
    const left = startChatRun(startArgs("c1", u1));
    const right = startChatRun(startArgs("c2", u2));
    try {
      await flush();
      streams.get("c1")!.push({ type: "token", content: "first ", seq: 1 });
      streams.get("c2")!.push({ type: "token", content: "other ", seq: 1 });
      await flushStreamChunks();
      const targetId = useAgentStore.getState().conversationsById.c1.messages[1].messageId;

      useAgentStore.getState().selectConversation("c2", [u2]);
      // This is the snapshot HistoryPanel used to load from disk. It predates
      // the assistant placeholder and must never replace the live messages.
      useAgentStore.getState().selectConversation("c1", [u1]);
      streams.get("c1")!.push({ type: "token", content: "last", seq: 2 });
      streams.get("c2")!.push({ type: "token", content: "answer", seq: 2 });
      streams.get("c1")!.push({ type: "done", seq: 3 });
      streams.get("c2")!.push({ type: "done", seq: 3 });
      await Promise.all([left, right]);

      const buckets = useAgentStore.getState().conversationsById;
      expect(buckets.c1.messages[1]?.messageId).toBe(targetId);
      expect(buckets.c1.messages[1]?.content).toBe("first last");
      expect(buckets.c2.messages[1]?.content).toBe("other answer");
      expect(mocks.saveConv).toHaveBeenCalledWith("c1", buckets.c1.messages, expect.any(String));
      expect(mocks.saveConv).toHaveBeenCalledWith("c2", buckets.c2.messages, expect.any(String));
    } finally {
      for (const stream of streams.values()) stream.end();
      await Promise.allSettled([left, right]);
    }
  });

  it("routes concurrent runs to their own conversations and stops one independently", async () => {
    const streams = new Map<string, ReturnType<typeof controllableStream>>();
    mocks.postSidecar.mockImplementation(async (_port, _path, body) => body);
    mocks.parseSse.mockImplementation((response: { session_id?: string }) => {
      const stream = controllableStream();
      streams.set(response.session_id ?? "", stream);
      return stream.iterator;
    });

    void startChatRun(startArgs("c1", userMessage("u1")));
    void startChatRun(startArgs("c2", userMessage("u2")));
    await flush();

    const state = () => useAgentStore.getState();
    expect(state().activeRunByConversation.c1).toBeTruthy();
    expect(state().activeRunByConversation.c2).toBeTruthy();

    streams.get("c1")?.push({ type: "token", content: "alpha" });
    streams.get("c2")?.push({ type: "token", content: "beta" });
    await flushStreamChunks();
    expect(state().conversationsById.c1.messages[1].content).toBe("alpha");
    expect(state().conversationsById.c2.messages[1].content).toBe("beta");

    stopConversationRun("c1");
    streams.get("c1")?.end();
    await flush();

    expect(state().activeRunByConversation.c1).toBeUndefined();
    expect(state().activeRunByConversation.c2).toBeTruthy();
    expect(state().conversationsById.c1.messages[1].streaming).toBe(false);
    expect(stopConversationRun("c1")).toBe(false);

    streams.get("c2")?.end();
    await flush();
    expect(state().activeRunByConversation.c2).toBeUndefined();
  });
});

describe("restoreChatRuns", () => {
  it("replays an interrupted run into its conversation and marks it", async () => {
    const store = new Map<string, string>();
    vi.stubGlobal("localStorage", {
      getItem: (key: string) => (store.has(key) ? (store.get(key) as string) : null),
      setItem: (key: string, value: string) => store.set(key, value),
      removeItem: (key: string) => store.delete(key),
    });
    store.set(
      "tlb:pending-chat-runs",
      JSON.stringify([{ runId: "r1", conversationId: "c1", turnId: "t1" }]),
    );
    vi.stubGlobal("fetch", vi.fn(async () => ({})));

    mocks.resolveSidecarPort.mockResolvedValue(1234);
    mocks.requestSidecarJson.mockResolvedValue({ status: "interrupted" });
    mocks.parseSse.mockImplementation(() => fromEvents([{ type: "token", content: "partial", seq: 1 }]));
    mocks.loadConvMessages.mockResolvedValue([{ role: "user", messageId: "u1", content: "hi" }]);

    await restoreChatRuns(((key: string) => key) as never);

    const messages = useAgentStore.getState().conversationsById.c1.messages;
    const assistant = messages.find((message) => message.runId === "r1");
    expect(assistant?.content).toContain("partial");
    expect(assistant?.content).toContain("运行已中断");
    expect(assistant?.streaming).toBe(false);
    expect(store.get("tlb:pending-chat-runs")).toBe("[]");
  });

  it("reconnects a still-running run and follows it to completion", async () => {
    const store = new Map<string, string>();
    vi.stubGlobal("localStorage", {
      getItem: (key: string) => (store.has(key) ? (store.get(key) as string) : null),
      setItem: (key: string, value: string) => store.set(key, value),
      removeItem: (key: string) => store.delete(key),
    });
    store.set(
      "tlb:pending-chat-runs",
      JSON.stringify([{ runId: "r2", conversationId: "c2", turnId: "t2" }]),
    );
    vi.stubGlobal("fetch", vi.fn(async () => ({})));

    mocks.resolveSidecarPort.mockResolvedValue(1234);
    mocks.requestSidecarJson.mockResolvedValue({ status: "running" });
    mocks.parseSse.mockImplementation(() => fromEvents([
      { type: "commentary", content: "历史旁白不补播。", created_at_ms: Date.now(), seq: 1 },
      { type: "token", content: "resumed", seq: 2 },
      { type: "done", seq: 3 },
    ]));
    mocks.loadConvMessages.mockResolvedValue([]);

    await restoreChatRuns(((key: string) => key) as never);

    const state = useAgentStore.getState();
    const assistant = state.conversationsById.c2.messages.find((message) => message.runId === "r2");
    expect(assistant?.content).toBe("resumed");
    expect(assistant?.streaming).toBe(false);
    expect(state.activeRunByConversation.c2).toBeUndefined();
    expect(mocks.narration).not.toHaveBeenCalled();
  });
});

describe("duplicate suppression", () => {
  it("ignores re-delivered events with an already-applied seq", async () => {
    mocks.postSidecar.mockResolvedValue({ ok: true });
    mocks.parseSse.mockImplementation(() =>
      fromEvents([
        { type: "token", content: "a", seq: 1 },
        { type: "token", content: "a", seq: 1 },
        { type: "token", content: "b", seq: 2 },
        { type: "done", seq: 3 },
      ]),
    );

    await startChatRun(startArgs("c1", userMessage("u1")));

    const messages = useAgentStore.getState().conversationsById.c1.messages;
    expect(messages[1].content).toBe("ab");
  });

  it("resets the target message before replaying on reconnect", async () => {
    const store = new Map<string, string>();
    vi.stubGlobal("localStorage", {
      getItem: (key: string) => (store.has(key) ? (store.get(key) as string) : null),
      setItem: (key: string, value: string) => store.set(key, value),
      removeItem: (key: string) => store.delete(key),
    });
    store.set(
      "tlb:pending-chat-runs",
      JSON.stringify([{ runId: "r1", conversationId: "c1", turnId: "t1" }]),
    );
    vi.stubGlobal("fetch", vi.fn(async () => ({})));

    useAgentStore.getState().setMessages("c1", [
      { role: "user", messageId: "u1", content: "hi" },
      {
        role: "assistant",
        messageId: "a1",
        runId: "r1",
        content: "partial",
        thought: "old",
        toolCalls: [],
        blocks: [{ type: "text", text: "partial" }],
        streaming: true,
        createdAt: Date.now(),
      },
    ]);
    mocks.resolveSidecarPort.mockResolvedValue(1234);
    mocks.requestSidecarJson.mockResolvedValue({ status: "running" });
    mocks.parseSse.mockImplementation(() =>
      fromEvents([
        { type: "token", content: "full", seq: 1 },
        { type: "done", seq: 2 },
      ]),
    );

    await restoreChatRuns(((key: string) => key) as never);

    const assistant = useAgentStore
      .getState()
      .conversationsById.c1.messages.find((message) => message.runId === "r1");
    expect(assistant?.content).toBe("full");
    expect(assistant?.blocks).toEqual([{ type: "text", text: "full" }]);
  });

  it("does not start a second consumer for a run already being restored", async () => {
    const store = new Map<string, string>();
    vi.stubGlobal("localStorage", {
      getItem: (key: string) => (store.has(key) ? (store.get(key) as string) : null),
      setItem: (key: string, value: string) => store.set(key, value),
      removeItem: (key: string) => store.delete(key),
    });
    store.set(
      "tlb:pending-chat-runs",
      JSON.stringify([{ runId: "r3", conversationId: "c1", turnId: "t3" }]),
    );
    vi.stubGlobal("fetch", vi.fn(async () => ({})));

    const stream = controllableStream();
    mocks.resolveSidecarPort.mockResolvedValue(1234);
    mocks.requestSidecarJson.mockResolvedValue({ status: "running" });
    mocks.parseSse.mockImplementation(() => stream.iterator);

    const first = restoreChatRuns(((key: string) => key) as never);
    await flush();
    const second = restoreChatRuns(((key: string) => key) as never);
    await flush();

    stream.push({ type: "token", content: "X", seq: 1 });
    stream.push({ type: "token", content: "Y", seq: 2 });
    stream.push({ type: "done", seq: 3 });
    stream.end();
    await first;
    await second;

    expect(mocks.parseSse).toHaveBeenCalledTimes(1);
    const assistant = useAgentStore
      .getState()
      .conversationsById.c1.messages.find((message) => message.runId === "r3");
    expect(assistant?.content).toBe("XY");
  });
});

describe("stream chunk batching", () => {
  it("coalesces high-frequency thought chunks into one message update", async () => {
    mocks.postSidecar.mockResolvedValue({ ok: true });
    mocks.parseSse.mockImplementation(() =>
      fromEvents([
        ...Array.from({ length: 200 }, (_, index) => ({
          type: "thought",
          content: String(index % 10),
          seq: index + 1,
        })),
        { type: "done", seq: 201 },
      ]),
    );

    let assistantMessageUpdates = 0;
    const unsubscribe = useAgentStore.subscribe((state, previous) => {
      const messages = state.conversationsById.c1.messages;
      const previousMessages = previous.conversationsById.c1.messages;
      if (messages !== previousMessages && messages.some((message) => message.role === "assistant")) {
        assistantMessageUpdates += 1;
      }
    });

    await startChatRun(startArgs("c1", userMessage("u1")));
    unsubscribe();

    const assistant = useAgentStore.getState().conversationsById.c1.messages[1];
    expect(assistant.thought).toHaveLength(200);
    expect(assistantMessageUpdates).toBeLessThanOrEqual(3);
  });

  it("flushes buffered text before a tool boundary", async () => {
    mocks.postSidecar.mockResolvedValue({ ok: true });
    mocks.parseSse.mockImplementation(() =>
      fromEvents([
        { type: "thought", content: "plan", seq: 1 },
        { type: "tool_start", name: "read_file", input: { path: "a.md" }, seq: 2 },
        { type: "tool_end", name: "read_file", output: "ok", seq: 3 },
        { type: "token", content: "answer", seq: 4 },
        { type: "done", seq: 5 },
      ]),
    );

    await startChatRun(startArgs("c1", userMessage("u1")));

    const assistant = useAgentStore.getState().conversationsById.c1.messages[1];
    expect(assistant.blocks?.map((block) => block.type)).toEqual([
      "thought",
      "tool",
      "text",
    ]);
    expect(assistant.content).toBe("answer");
  });
});


describe("live voice commentary", () => {
  it("does not await audio before committing the final text and ending the run", async () => {
    mocks.narration.mockReturnValue(new Promise(() => undefined));
    mocks.postSidecar.mockResolvedValue({ ok: true });
    mocks.parseSse.mockImplementation(() => fromEvents([
      { type: "thought", content: "内部推理", source: "model_reasoning", seq: 1 },
      { type: "commentary", content: "我先核对配置。", tone: "疑问", expression_pending: true, created_at_ms: Date.now(), seq: 2 },
      { type: "commentary", content: "我先核对配置。", tone: "疑问", expression_pending: true, created_at_ms: Date.now(), seq: 2 },
      { type: "token", content: "answer", seq: 3 },
      { type: "done", seq: 4 },
    ]));
    await startChatRun(startArgs("c1", userMessage("voice-user")));
    expect(useAgentStore.getState().conversationsById.c1.messages[1].streaming).toBe(false);
    expect(mocks.narration.mock.calls.map((call) => call[3])).toEqual(["commentary", "done"]);
    const blocks = useAgentStore.getState().conversationsById.c1.messages[1].blocks!;
    expect(blocks.filter((block) => block.type === "commentary")).toEqual([{ type: "commentary", text: "我先核对配置。", sourceSeq: 2, expressionPending: true }]);
    expect(useAgentStore.getState().conversationsById.c1.messages[1].content).toBe("answer");
  });
});
