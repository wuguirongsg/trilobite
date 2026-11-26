import { beforeEach, describe, expect, it, vi } from "vitest";

const prepareChatRun = vi.fn();
const consumePreparedChatRun = vi.fn();
const pingSidecar = vi.fn();
const getActiveLlm = vi.fn();

vi.mock("../components/agent/chatRunClient", () => ({
  prepareChatRun: (...args: unknown[]) => prepareChatRun(...args),
  consumePreparedChatRun: (...args: unknown[]) => consumePreparedChatRun(...args),
}));

vi.mock("./tauri", () => ({
  api: {
    pingSidecar: (...args: unknown[]) => pingSidecar(...args),
    getActiveLlm: (...args: unknown[]) => getActiveLlm(...args),
  },
}));

vi.mock("./skill/registry", () => ({ getEnabledSkillIds: () => [] }));
vi.mock("./sidecar", () => ({
  resolveSidecarPort: async () => null,
  getLlmCapabilities: async () => null,
}));

vi.mock("../components/agent/convStorage", () => ({
  getConvIndexSync: () => [],
  loadConvMessages: async () => [],
  markConvCompressed: async () => undefined,
  saveConv: async () => undefined,
  toSidecarChatHistory: () => [],
}));

import { installAgentSubmitQueue, submitAgentMessage } from "./agentSubmit";
import { useAgentStore } from "../stores/agentStore";

const CONV = "conv-submit";

function preparedRun() {
  return {
    runId: "run-1",
    conversationId: CONV,
    targetMessageId: "msg-1",
    turnId: "turn-1",
    port: 1234,
    response: {} as Response,
  };
}

function markRunning(conversationId: string) {
  useAgentStore.getState().startRun({
    runId: "busy-run",
    conversationId,
    targetMessageId: "busy-msg",
    status: "running",
  });
}

beforeEach(() => {
  vi.clearAllMocks();
  useAgentStore.setState({ activeRunByConversation: {}, pendingSendsByConversation: {} });
  useAgentStore.getState().ensureConversation(CONV, []);
  getActiveLlm.mockResolvedValue({
    provider: "openai",
    model: "gpt-4o",
    max_output_tokens: 1024,
    temperature: 0.7,
    context_window_tokens: 128000,
    reasoning_effort: "medium",
  });
  pingSidecar.mockResolvedValue(true);
});

describe("提交受理", () => {
  it("会话空闲时提交并返回 started，且不等消费完成", async () => {
    // 消费永不结束：这一条就是 S4 的要害——提交方不能等回复。
    consumePreparedChatRun.mockReturnValue(new Promise(() => undefined));
    prepareChatRun.mockResolvedValue(preparedRun());

    const outcome = await submitAgentMessage({ text: "你好", conversationId: CONV });

    expect(outcome.status).toBe("started");
    expect(outcome.runId).toBe("run-1");
    expect(prepareChatRun).toHaveBeenCalledTimes(1);
    expect(consumePreparedChatRun).toHaveBeenCalledTimes(1);
  });

  it("会话忙碌时进待发队列，不发起新 run", async () => {
    markRunning(CONV);

    const outcome = await submitAgentMessage({ text: "排队吧", conversationId: CONV });

    expect(outcome.status).toBe("queued");
    expect(outcome.queueItemId).toBeTruthy();
    expect(prepareChatRun).not.toHaveBeenCalled();
    const queue = useAgentStore.getState().pendingSendsByConversation[CONV] ?? [];
    expect(queue).toHaveLength(1);
    expect(queue[0].text).toBe("排队吧");
  });

  it("队列补发时遇到忙直接拒绝，不重复入队", async () => {
    markRunning(CONV);

    const outcome = await submitAgentMessage({
      text: "补发",
      conversationId: CONV,
      skipQueue: true,
    });

    expect(outcome.status).toBe("rejected");
    expect(useAgentStore.getState().pendingSendsByConversation[CONV] ?? []).toHaveLength(0);
    expect(prepareChatRun).not.toHaveBeenCalled();
  });

  it("受理失败时如实返回 rejected，不假装已提交", async () => {
    prepareChatRun.mockResolvedValue(null);

    const outcome = await submitAgentMessage({ text: "你好", conversationId: CONV });

    expect(outcome.status).toBe("rejected");
    expect(outcome.runId).toBeUndefined();
    expect(consumePreparedChatRun).not.toHaveBeenCalled();
  });

  it("空文本直接拒绝", async () => {
    const outcome = await submitAgentMessage({ text: "   ", conversationId: CONV });
    expect(outcome.status).toBe("rejected");
    expect(prepareChatRun).not.toHaveBeenCalled();
  });

  it("动作提交不动用户草稿", async () => {
    useAgentStore.getState().setDraft(CONV, { text: "用户正在写的东西" });
    prepareChatRun.mockResolvedValue(preparedRun());
    consumePreparedChatRun.mockResolvedValue(undefined);

    await submitAgentMessage({ text: "替我说一句", conversationId: CONV, keepDraft: true });

    expect(useAgentStore.getState().conversationsById[CONV]?.draft.text).toBe("用户正在写的东西");
  });
});


describe("队列推进（应用级）", () => {
  it("run 进入终态后自动补发队列项", async () => {
    prepareChatRun.mockResolvedValue(preparedRun());
    consumePreparedChatRun.mockResolvedValue(undefined);

    useAgentStore.getState().enqueuePendingSend(CONV, {
      id: "p1",
      text: "排队中",
      mentions: [],
      attachments: [],
      createdAt: Date.now(),
    });
    markRunning(CONV);

    const dispose = installAgentSubmitQueue();
    try {
      useAgentStore.getState().finishRun("busy-run");
      await vi.waitFor(() => expect(prepareChatRun).toHaveBeenCalledTimes(1));
      expect(useAgentStore.getState().pendingSendsByConversation[CONV] ?? []).toHaveLength(0);
    } finally {
      dispose();
    }
  });

  it("刷新恢复的项不会自动补发", async () => {
    prepareChatRun.mockResolvedValue(preparedRun());

    useAgentStore.getState().enqueuePendingSend(CONV, {
      id: "p-restored",
      text: "上次留下的",
      mentions: [],
      attachments: [],
      createdAt: Date.now(),
      restored: true,
    });
    markRunning(CONV);

    const dispose = installAgentSubmitQueue();
    try {
      useAgentStore.getState().finishRun("busy-run");
      await new Promise((resolve) => setTimeout(resolve, 60));
      expect(prepareChatRun).not.toHaveBeenCalled();
      expect(useAgentStore.getState().pendingSendsByConversation[CONV] ?? []).toHaveLength(1);
    } finally {
      dispose();
    }
  });
});
