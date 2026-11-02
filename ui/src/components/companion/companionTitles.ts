import { requestGeneratedTitle } from "../agent/convStorage";
import type { ConvMeta, Message } from "../agent/types";
import { COMPANION_HOME_ID, listCompanionMessages, type CompanionGoal, type CompanionMessage } from "./companionMessagesClient";

const checkedAt = new Map<string, number>();

export function invalidateCompanionTitle(id: string) {
  for (const key of checkedAt.keys()) if (key.startsWith(`${id}:`)) checkedAt.delete(key);
}

export function companionTitleInput(meta: ConvMeta, rows: CompanionMessage[], goal?: CompanionGoal) {
  const history: Message[] = rows
    .filter((row) => row.channel === "user_b" && (!goal?.phase_id || row.phase_id === goal.phase_id)
      && (row.sender === "user" || row.sender === "agent_b") && row.content.trim())
    .map((row) => ({ role: row.sender === "user" ? "user" : "assistant", content: row.content }));
  const firstUser = history.find((row) => row.role === "user");
  // Older B windows marked the first 30 characters as generated; recognize that exact fallback only.
  const legacyFallback = !meta.autoTitleSource && Boolean((firstUser && meta.title === firstUser.content.slice(0, 30))
    || (goal && meta.title === [...goal.statement].slice(0, 120).join("")));
  if (meta.titleGenerated && !legacyFallback) return null;
  if (goal) return { messages: [{ role: "user", content: goal.statement } as Message, ...history.slice(-6)], legacyFallback };
  return firstUser ? { messages: history.slice(0, 8), legacyFallback } : null;
}

/** Opportunistic backfill for the companion directory, independent of which chat is selected. */
export async function generateCompanionTitles(index: ConvMeta[], goals: CompanionGoal[], active: () => boolean) {
  for (const meta of index) {
    if (!active()) return;
    if (meta.owner !== "companion" || !meta.id.startsWith("companion:b:") || meta.id === COMPANION_HOME_ID
      || (meta.titleGenerated && meta.autoTitleSource)) continue;
    const key = `${meta.id}:${meta.title}:${meta.titleGenerated}`;
    if (Date.now() - (checkedAt.get(key) ?? 0) < 60_000) continue;
    checkedAt.set(key, Date.now());
    try {
      const goal = goals.find((item) => item.conversation_id === meta.id);
      const rows = await listCompanionMessages({ conversationId: meta.id, threadId: `${meta.id}:user-b`, afterSeq: 0, limit: 8 });
      if (!active()) return;
      const input = companionTitleInput(meta, rows, goal);
      if (input) await requestGeneratedTitle(meta.id, input.messages, input.legacyFallback);
    } catch {
      // Keep the existing title and try on a later directory update.
    }
  }
}
