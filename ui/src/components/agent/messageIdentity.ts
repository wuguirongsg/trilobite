import type { Message } from "./types";

/**
 * 会话消息身份（schema v2）。
 *
 * 目的：让历史会话可以被稳定索引与定位——同一消息在任意次读取中都必须得到
 * 同一个 ID，否则增量索引会出现重复条目或漂移。
 *
 * 规则：
 * - 新消息用 `newMessageId()` 生成随机稳定 ID，原生持有 messageId。
 * - 旧数据（无 messageId）用确定性迁移 ID：`conversationId + ordinal + content hash`。
 *   确定性意味着「只读兼容」——不必回写旧文件即可让 B3/B4 拿到稳定主键。
 * - actorId 在单用户/单 Agent 阶段可由 role 推导，为将来多用户/多 Agent 预留。
 */

export function newMessageId(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  return `msg-${Date.now()}-${Math.random().toString(36).slice(2)}`;
}

/** 轻量、稳定的内容哈希（FNV-1a 32 位），仅用于生成确定性迁移 ID，不做安全用途。 */
function contentHash(input: string): string {
  let hash = 0x811c9dc5;
  for (let i = 0; i < input.length; i++) {
    hash ^= input.charCodeAt(i);
    hash = Math.imul(hash, 0x01000193);
  }
  return (hash >>> 0).toString(36);
}

/**
 * 旧数据确定性迁移 ID：`legacy-{conversationId}-{ordinal}-{contentHash}`。
 * 同一会话、同一位置、同一内容的消息，永远得到同一个 ID。
 */
export function legacyMessageId(
  conversationId: string,
  ordinal: number,
  content: string,
): string {
  return `legacy-${conversationId}-${ordinal}-${contentHash(content)}`;
}

/** 由 role 推导 actorId：单用户/单 Agent 阶段足够；将来多用户需原生 actorId。 */
export function actorIdForRole(role: Message["role"]): string {
  switch (role) {
    case "user":
      return "user";
    case "assistant":
      return "assistant";
    case "plan":
      return "plan";
    default:
      return "unknown";
  }
}

/**
 * 补齐缺失的消息身份。纯函数：未变更时原样返回入参（保持引用稳定）。
 * `conversationId` 用于生成确定性迁移 ID；缺省时退化为 `unknown`（仅兼容旧调用）。
 */
export function ensureMessageIdentity(
  messages: Message[],
  conversationId: string = "unknown",
): Message[] {
  let changed = false;
  const next = messages.map((message, index) => {
    const needsId = !message.messageId;
    const needsActor = !message.actorId;
    if (!needsId && !needsActor) return message;
    changed = true;
    return {
      ...message,
      messageId: message.messageId ?? legacyMessageId(conversationId, index, message.content ?? ""),
      actorId: message.actorId ?? actorIdForRole(message.role),
    };
  });
  return changed ? next : messages;
}
