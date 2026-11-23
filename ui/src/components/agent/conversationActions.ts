import type { TFunction } from "../../i18n";
import {
  bindNewConversationIfNavigatingProject,
  hydrateScopeForConversation,
} from "../../lib/projectConversation";
import { selectedConversationMessages, useAgentStore } from "../../stores/agentStore";
import { useUiStore } from "../../stores/uiStore";
import { genId, loadConvMessages, makeWelcomeMsg, saveConv } from "./convStorage";
import type { Message } from "./types";

export const NEW_CONVERSATION_EVENT = "tlb:new-conversation";

function emitNewConversation(): void {
  window.dispatchEvent(new Event(NEW_CONVERSATION_EVENT));
}

function goToAgentView(): void {
  if (useUiStore.getState().view !== "agent") {
    void useUiStore.getState().setView("agent");
  }
}

export async function openConversation(
  t: TFunction,
  id: string,
  messages?: Message[],
): Promise<void> {
  const store = useAgentStore.getState();
  if (store.selectedConversationId !== id) {
    await saveConv(store.selectedConversationId, selectedConversationMessages(), t("agent.new_conv"));
    const cached = useAgentStore.getState().conversationsById[id];
    const loaded = cached?.messages.length ? cached.messages : messages ?? await loadConvMessages(id);
    useAgentStore.getState().selectConversation(id, loaded.length ? loaded : [makeWelcomeMsg(t)]);
    await hydrateScopeForConversation(id);
  }
  goToAgentView();
}

export async function startNewConversation(
  t: TFunction,
  initialText?: string,
): Promise<void> {
  const store = useAgentStore.getState();
  await saveConv(store.selectedConversationId, selectedConversationMessages(), t("agent.new_conv"));
  const newId = genId();
  store.selectConversation(newId, [makeWelcomeMsg(t)]);
  await bindNewConversationIfNavigatingProject(newId);
  // 从待办「接着做」进来时，把上下文放进输入框而不是直接发送：
  // 发不发、怎么改，仍然由用户决定。
  if (initialText) {
    useAgentStore.getState().setDraft(newId, { text: initialText });
  }
  emitNewConversation();
  goToAgentView();
}

export function afterDeleteConversation(deletedId: string, t: TFunction): void {
  const store = useAgentStore.getState();
  if (deletedId !== store.selectedConversationId) return;
  const newId = genId();
  store.selectConversation(newId, [makeWelcomeMsg(t)]);
  void bindNewConversationIfNavigatingProject(newId);
  emitNewConversation();
}
