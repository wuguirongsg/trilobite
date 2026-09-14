import type { Message } from "./types";

export function newMessageId(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  return `msg-${Date.now()}-${Math.random().toString(36).slice(2)}`;
}

function legacyMessageId(index: number, role: Message["role"]): string {
  return `legacy-${index}-${role}`;
}

export function ensureMessageIdentity(messages: Message[]): Message[] {
  let changed = false;
  const next = messages.map((message, index) => {
    if (message.messageId) return message;
    changed = true;
    return { ...message, messageId: legacyMessageId(index, message.role) };
  });
  return changed ? next : messages;
}
