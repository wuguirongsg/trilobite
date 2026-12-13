import type { TFunction } from "../../i18n";
import { api } from "../../lib/tauri";
import {
  bindNewConversationIfNavigatingProject,
  hydrateScopeForConversation,
} from "../../lib/projectConversation";
import { selectedConversationMessages, useAgentStore } from "../../stores/agentStore";
import { useUiStore } from "../../stores/uiStore";
import { genId, loadConvMessages, makeWelcomeMsg, refreshConvIndex, saveConv } from "./convStorage";
import type { Message } from "./types";

export const NEW_CONVERSATION_EVENT = "tlb:new-conversation";

/**
 * 新会话一创建就落地模型/思考档位快照。
 *
 * `set_conv_llm` 会在索引里 ensure_entry，所以即使是还没发送消息的新会话，
 * 也能先把「当前全局模型 + 当前全局思考档位」作为会话级配置保存下来。
 * 后续主面板的档位选择器只读/写这一份会话配置，不能再回落到全局默认。
 */
async function seedConversationInference(conversationId: string): Promise<void> {
  const active = await api.getActiveLlm().catch(() => null);
  if (!active?.provider || !active.model) return;
  await api
    .setConvLlm(
      conversationId,
      {
        provider: active.provider,
        model: active.model,
        baseUrl: active.base_url,
        reasoningEffort: active.reasoning_effort,
        maxOutputTokens: active.max_output_tokens,
        temperature: active.temperature,
        contextWindowTokens: active.context_window_tokens,
        updatedAt: Date.now(),
      },
      "main_agent",
    )
    .then(() => refreshConvIndex())
    .catch(() => undefined);
}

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
  // 先把当前全局模型与思考档位固化为会话配置，再让主面板按它初始化。
  // 否则新会话虽然渲染了选择器，实际仍会从全局默认读档位，下一轮掉回默认。
  await seedConversationInference(newId);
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
