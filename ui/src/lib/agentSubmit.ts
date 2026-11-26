import type { Attachment, Mention, Message } from "../components/agent/types";
import {
  consumePreparedChatRun,
  prepareChatRun,
  type ChatRunInference,
} from "../components/agent/chatRunClient";
import { newMessageId } from "../components/agent/messageIdentity";
import { getConvIndexSync } from "../components/agent/convStorage";
import { useI18n } from "../i18n";
import { useAgentStore } from "../stores/agentStore";
import { useProjectAgentStore } from "../stores/projectAgentStore";
import { getEnabledSkillIds } from "./skill/registry";
import { getLlmCapabilities, resolveSidecarPort } from "./sidecar";
import { api, type ConversationLlmOverride } from "./tauri";

/**
 * 应用级提交服务（S4）。
 *
 * 三件事在这里收口，都不再依赖 Agent 面板是否挂载：
 * ① 提交消息只等「受理」就返回，不等回复写完；
 * ② 会话正忙时进原有待发队列，而不是拒绝或阻塞；
 * ③ 队列的推进由应用级订阅驱动——切到别的页面也继续跑。
 *
 * 为什么不放在 AgentPanel：那里的发送逻辑挂在组件闭包里，
 * 组件卸载动作就断，而应用内动作的执行时机和用户当前在看哪个页面无关。
 */

export interface SubmitAgentMessageInput {
  text: string;
  mentions?: Mention[];
  attachments?: Attachment[];
  /** 省略时用当前选中的会话。 */
  conversationId?: string;
  /** 动作提交的默认语义：不动用户草稿。 */
  keepDraft?: boolean;
  replaceRunId?: string | null;
  visibleBrowser?: boolean;
  /** 省略则按会话模型绑定与全局配置现算。 */
  inference?: ChatRunInference;
  llmOverride?: ConversationLlmOverride | null;
  /** 队列补发内部用：忙时不再入队，避免把同一条重复排队。 */
  skipQueue?: boolean;
}

export interface SubmitAgentMessageOutcome {
  status: "started" | "queued" | "rejected";
  summary: string;
  runId?: string;
  turnId?: string;
  queueItemId?: string;
  conversationId?: string;
}

/**
 * 解析本轮真正要用的推理参数。
 *
 * 与 Agent 面板的手发路径保持一致：档位取全局配置且要用 capabilities 校验，
 * 绑定模型只决定 provider / 地址 / 窗口。这里刻意不「顺手修正」成优先读会话
 * 绑定的 temperature —— 那会让人工发送和动作发送的回复风格出现差异。
 */
async function resolveRunContext(conversationId: string): Promise<{
  inference: ChatRunInference;
  llmOverride: ConversationLlmOverride | null;
}> {
  const active = await api.getActiveLlm().catch(() => null);
  const llmOverride =
    getConvIndexSync().find((conversation) => conversation.id === conversationId)?.llmOverride ??
    null;

  let reasoningEffort = "provider_default";
  const port = await resolveSidecarPort().catch(() => null);
  if (port) {
    const capabilities = await getLlmCapabilities(
      port,
      llmOverride?.provider || active?.provider || "",
      llmOverride?.model || active?.model || "",
      {
        contextWindowTokens:
          llmOverride?.contextWindowTokens ?? active?.context_window_tokens ?? null,
        baseUrl: llmOverride?.baseUrl ?? active?.base_url ?? null,
      },
    ).catch(() => null);
    if (active && capabilities?.efforts.includes(active.reasoning_effort)) {
      reasoningEffort = active.reasoning_effort;
    }
  }

  return {
    llmOverride,
    inference: {
      reasoning_effort: reasoningEffort,
      max_output_tokens: active?.max_output_tokens ?? null,
      temperature: active?.temperature ?? null,
      context_window_tokens: active?.context_window_tokens ?? null,
    },
  };
}

/**
 * 提交一条消息。
 *
 * 返回 started 只代表**服务端已受理**：回复还在流式生成，调用方不该等它。
 * 这一点是 S4 的全部要害——动作处理器如果 await 到终态，就会和当前这一轮
 * 互相等待：工具在等新回复，新回复要等这一轮结束，而这一轮卡在工具上。
 */
export async function submitAgentMessage(
  input: SubmitAgentMessageInput,
): Promise<SubmitAgentMessageOutcome> {
  const conversationId = input.conversationId ?? useAgentStore.getState().selectedConversationId;
  const text = (input.text ?? "").trim();
  if (!conversationId) {
    return { status: "rejected", summary: "没有选中的会话" };
  }
  if (!text) {
    return { status: "rejected", summary: "消息内容为空" };
  }

  if (useAgentStore.getState().activeRunByConversation[conversationId]) {
    if (input.skipQueue) {
      return { status: "rejected", summary: "该会话正在运行", conversationId };
    }
    const queueItemId = newMessageId();
    useAgentStore.getState().enqueuePendingSend(conversationId, {
      id: queueItemId,
      text,
      mentions: input.mentions ?? [],
      attachments: input.attachments ?? [],
      createdAt: Date.now(),
    });
    if (!input.keepDraft) useAgentStore.getState().resetDraft(conversationId);
    return {
      status: "queued",
      summary: "该会话正在运行，消息已进入待发队列",
      queueItemId,
      conversationId,
    };
  }

  const userMessage: Message = {
    role: "user",
    messageId: newMessageId(),
    turnId: newMessageId(),
    content: text,
    createdAt: Date.now(),
    mentions: input.mentions?.length ? input.mentions : undefined,
    attachments: input.attachments?.length ? input.attachments : undefined,
  };
  const historyMessages = [
    ...(useAgentStore.getState().conversationsById[conversationId]?.messages ?? []),
    userMessage,
  ];
  if (!input.keepDraft) useAgentStore.getState().resetDraft(conversationId);

  const t = useI18n.getState().t;
  const context = input.inference
    ? { inference: input.inference, llmOverride: input.llmOverride ?? null }
    : await resolveRunContext(conversationId);

  const prepared = await prepareChatRun({
    conversationId,
    userMessage,
    historyMessages,
    inference: context.inference,
    enabledSkills: getEnabledSkillIds(),
    projectScope: useProjectAgentStore.getState().scope ?? null,
    visibleBrowser: Boolean(input.visibleBrowser),
    llmOverride: context.llmOverride,
    replaceRunId: input.replaceRunId ?? null,
    t,
  });
  if (!prepared) {
    return { status: "rejected", summary: "消息没有发出去：引擎未就绪或被服务端拒收", conversationId };
  }

  // 刻意不 await：这里要的是「已受理」，不是「已答复」。
  void consumePreparedChatRun(prepared, t);

  return {
    status: "started",
    summary: "已提交，回复会在该会话里继续生成",
    runId: prepared.runId,
    turnId: prepared.turnId,
    conversationId,
  };
}

/** 正在补发的会话，防止终态事件与定时重试撞在一起发两条。 */
const flushing = new Set<string>();

async function flushPendingSends(conversationId: string): Promise<void> {
  if (flushing.has(conversationId)) return;
  const store = useAgentStore.getState();
  if (store.activeRunByConversation[conversationId]) return;
  const queue = store.pendingSendsByConversation[conversationId] ?? [];
  const next = queue.find((item) => !item.restored);
  if (!next) return;

  // 先探活再取队首：取走之后再失败会把用户排的队吃掉，而离线是暂时的。
  const online = await api.pingSidecar().catch(() => false);
  if (!online) return;

  flushing.add(conversationId);
  try {
    const outcome = await submitAgentMessage({
      text: next.text,
      mentions: next.mentions,
      attachments: next.attachments,
      conversationId,
      keepDraft: true,
      skipQueue: true,
    });
    if (outcome.status !== "rejected") {
      useAgentStore.getState().removePendingSend(conversationId, next.id);
    }
  } finally {
    flushing.delete(conversationId);
  }
}

/** 主动推进一次某个会话的队列（在线状态恢复时也走这里）。 */
export function requestFlushPendingSends(conversationId: string): void {
  void flushPendingSends(conversationId);
}

/**
 * 装上应用级队列消费者。返回卸载函数。
 *
 * 两个触发源缺一不可：
 * - 会话 run 进入终态（正常路径）；
 * - 每 10 秒重试那些还有排队项的会话（离线期间没被驱动的项不会再收到终态事件）。
 */
export function installAgentSubmitQueue(): () => void {
  const unsubscribe = useAgentStore.subscribe((state, previous) => {
    for (const conversationId of Object.keys(previous.activeRunByConversation)) {
      if (!state.activeRunByConversation[conversationId]) {
        void flushPendingSends(conversationId);
      }
    }
  });

  const timer = setInterval(() => {
    const state = useAgentStore.getState();
    for (const [conversationId, items] of Object.entries(state.pendingSendsByConversation)) {
      // 没有非恢复项就不探活，避免空转打 IPC。
      if (items.some((item) => !item.restored)) void flushPendingSends(conversationId);
    }
  }, 10_000);

  return () => {
    unsubscribe();
    clearInterval(timer);
  };
}
