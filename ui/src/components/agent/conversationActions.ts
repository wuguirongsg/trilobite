import type { TFunction } from "../../i18n";
import {
  bindNewConversationIfNavigatingProject,
  hydrateScopeForConversation,
} from "../../lib/projectConversation";
import { useAgentStore } from "../../stores/agentStore";
import { useUiStore } from "../../stores/uiStore";
import { genId, makeWelcomeMsg, saveConv } from "./convStorage";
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
  messages: Message[],
): Promise<void> {
  const store = useAgentStore.getState();
  if (store.convId !== id) {
    await saveConv(store.convId, store.messages, t("agent.new_conv"));
    store.setConvId(id);
    store.setMessages(messages);
    hydrateScopeForConversation(id);
  }
  goToAgentView();
}

export async function startNewConversation(t: TFunction): Promise<void> {
  const store = useAgentStore.getState();
  await saveConv(store.convId, store.messages, t("agent.new_conv"));
  const newId = genId();
  store.setConvId(newId);
  store.setMessages([makeWelcomeMsg(t)]);
  await bindNewConversationIfNavigatingProject(newId);
  emitNewConversation();
  goToAgentView();
}

export function afterDeleteConversation(deletedId: string, t: TFunction): void {
  const store = useAgentStore.getState();
  if (deletedId !== store.convId) return;
  const newId = genId();
  store.setConvId(newId);
  store.setMessages([makeWelcomeMsg(t)]);
  void bindNewConversationIfNavigatingProject(newId);
  emitNewConversation();
}
