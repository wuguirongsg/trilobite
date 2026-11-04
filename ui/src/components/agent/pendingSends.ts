import type { Attachment, Mention } from "./types";

/**
 * 执行期间提交、等当前回合结束后再发送的消息（REQ-178）。
 *
 * 排队发生在前端提交之前：服务端仍然维持「同一会话单活动回合」的准入，
 * 因此这里不需要 sidecar 侧任何改动。
 */
export interface PendingSend {
  id: string;
  text: string;
  mentions: Mention[];
  attachments: Attachment[];
  createdAt: number;
  /**
   * 来自上一次页面加载的持久化数据。这类项**不会**自动发送：
   * 用户刷新后可能已经改变主意，而下一轮可能触发不可逆动作。
   */
  restored?: boolean;
}

export type PendingSendsByConversation = Record<string, PendingSend[]>;

const STORAGE_KEY = "tlb:pending-sends";
/** 单会话上限，避免异常情况下无限堆积。 */
const MAX_PER_CONVERSATION = 20;

function storage(): Storage | null {
  return typeof localStorage === "undefined" ? null : localStorage;
}

function coerceItem(raw: unknown): PendingSend | null {
  if (!raw || typeof raw !== "object") return null;
  const candidate = raw as Partial<PendingSend>;
  if (typeof candidate.text !== "string" || !candidate.text.trim()) return null;
  return {
    id:
      typeof candidate.id === "string" && candidate.id
        ? candidate.id
        : `restored-${Math.random().toString(36).slice(2, 10)}`,
    text: candidate.text,
    mentions: Array.isArray(candidate.mentions) ? (candidate.mentions as Mention[]) : [],
    attachments: Array.isArray(candidate.attachments)
      ? (candidate.attachments as Attachment[])
      : [],
    createdAt:
      typeof candidate.createdAt === "number" ? candidate.createdAt : Date.now(),
    restored: true,
  };
}

/** 读取持久化的待发队列；所有恢复项都标记 restored。 */
export function loadPendingSends(): PendingSendsByConversation {
  const store = storage();
  if (!store) return {};
  try {
    const raw = store.getItem(STORAGE_KEY);
    if (!raw) return {};
    const parsed = JSON.parse(raw) as unknown;
    if (!parsed || typeof parsed !== "object") return {};
    const result: PendingSendsByConversation = {};
    for (const [conversationId, value] of Object.entries(
      parsed as Record<string, unknown>,
    )) {
      if (!Array.isArray(value)) continue;
      const items = value
        .map(coerceItem)
        .filter((item): item is PendingSend => item !== null);
      if (items.length) result[conversationId] = items;
    }
    return result;
  } catch {
    return {};
  }
}

export function persistPendingSends(value: PendingSendsByConversation): void {
  const store = storage();
  if (!store) return;
  try {
    if (Object.keys(value).length === 0) {
      store.removeItem(STORAGE_KEY);
      return;
    }
    store.setItem(STORAGE_KEY, JSON.stringify(value));
  } catch {
    // 存储被禁用或写满时降级为纯内存队列：不影响当前会话的排队行为。
  }
}

export function capPendingSends(items: PendingSend[]): PendingSend[] {
  return items.length > MAX_PER_CONVERSATION
    ? items.slice(items.length - MAX_PER_CONVERSATION)
    : items;
}
