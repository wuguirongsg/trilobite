import {
  bindConversationProject,
  findLatestProjectConversation,
  genId,
  getConvIndexSync,
  loadConvMessages,
  makeWelcomeMsg,
  refreshConvIndex,
  saveConv,
  unbindConversationProject,
  updateConversationProjectFocus,
} from "../components/agent/convStorage";
import type { Message, ProjectFocusScope } from "../components/agent/types";
import type { TFunction } from "../i18n";
import { api } from "./tauri";
import { selectedConversationMessages, useAgentStore } from "../stores/agentStore";
import {
  focusFromScope,
  scopeFromBinding,
  useProjectAgentStore,
  type ProjectAgentScope,
} from "../stores/projectAgentStore";

function hasUserMessages(messages: Message[]): boolean {
  return messages.some((m) => m.role === "user");
}

/**
 * 用户从对话列表主动发起（项目分组标题「+」）的空项目对话 id。
 * 这类绑定是显式意图，不能被 ensureGlobalAgentDefaultUnbound 当作
 * 「离开项目页后的残留」清掉（REQ-93）。
 */
const explicitProjectStarts = new Set<string>();

export function hydrateScopeFromMeta(args: {
  projectId: string;
  projectTitle: string;
  vaultId?: string;
  bindingVersion?: number;
  workspacePath?: string | null;
  workspaceType?: string | null;
  focus?: ProjectFocusScope | null;
}): void {
  const next = scopeFromBinding({
    projectId: args.projectId,
    projectTitle: args.projectTitle,
    vaultId: args.vaultId,
    bindingVersion: args.bindingVersion,
    workspacePath: args.workspacePath,
    workspaceType: args.workspaceType,
    focus: args.focus,
  });
  const cur = useProjectAgentStore.getState().scope;
  if (
    cur &&
    cur.projectId === next.projectId &&
    cur.projectTitle === next.projectTitle &&
    (cur.workspacePath ?? null) === (next.workspacePath ?? null) &&
    (cur.workspaceType ?? null) === (next.workspaceType ?? null) &&
    cur.vaultId === next.vaultId &&
    cur.bindingVersion === next.bindingVersion &&
    cur.scopeRevision === next.scopeRevision &&
    (cur.chapterId ?? null) === (next.chapterId ?? null) &&
    JSON.stringify(cur.materialIds ?? []) === JSON.stringify(next.materialIds ?? []) &&
    JSON.stringify(cur.contextIds ?? []) === JSON.stringify(next.contextIds ?? []) &&
    JSON.stringify(cur.taskIds ?? []) === JSON.stringify(next.taskIds ?? [])
  ) {
    return;
  }
  useProjectAgentStore.getState().setScope(next);
}

/** 将当前 store scope 的 focus 持久化到 Rust */
export async function persistConversationFocus(convId?: string): Promise<void> {
  const id = convId ?? useAgentStore.getState().selectedConversationId;
  const scope = useProjectAgentStore.getState().scope;
  const focus = focusFromScope(scope);
  if (!id || !scope || !focus) return;
  try {
    const next = await updateConversationProjectFocus(id, focus);
    useProjectAgentStore.getState().patchScope({ scopeRevision: next.scopeRevision });
  } catch (e) {
    console.error("persistConversationFocus failed:", e);
  }
}

/** 更新本地 focus 缓存并写入 Rust（供项目 Tab 调用） */
export async function patchAndPersistFocus(
  patch: Partial<ProjectAgentScope>,
): Promise<void> {
  const store = useProjectAgentStore.getState();
  if (!store.scope) {
    const nav = store.navigation;
    if (!nav) return;
    // 尚无 conversation scope 时，先按导航项目绑定当前对话
    await ensureProjectBoundConversation({
      projectId: nav.projectId,
      projectTitle: nav.projectTitle,
      preferCurrentIfCompatible: true,
    });
  }
  useProjectAgentStore.getState().patchScope(patch);
  await persistConversationFocus();
}

export type EnsureProjectResult = {
  convId: string;
  messages: Message[];
  created: boolean;
};

/**
 * 确保当前 Agent 对话绑定到指定项目：
 * - 当前对话已绑定该项目 → hydrate
 * - 当前对话为空且 unbound → 绑定当前对话
 * - 当前对话有消息且 unbound/其他项目 → 恢复该项目最近对话，否则新建并绑定
 */
export async function ensureProjectBoundConversation(args: {
  projectId: string;
  projectTitle: string;
  workspacePath?: string | null;
  workspaceType?: string | null;
  preferCurrentIfCompatible?: boolean;
  bindCurrentIfUnbound?: boolean;
  t?: TFunction;
}): Promise<EnsureProjectResult> {
  await refreshConvIndex();
  const state = useAgentStore.getState();
  const selectedId = state.selectedConversationId;
  const selectedMessages = state.conversationsById[selectedId]?.messages ?? [];
  const welcome = args.t ? [makeWelcomeMsg(args.t)] : selectedMessages;
  const currentMessages = selectedMessages.length > 0 ? selectedMessages : welcome;
  const currentMeta = getConvIndexSync().find((c) => c.id === selectedId);
  const currentBinding = currentMeta?.projectBinding;
  const currentEmpty = !hasUserMessages(currentMessages);

  if (
    args.preferCurrentIfCompatible !== false &&
    currentBinding?.projectId === args.projectId
  ) {
    hydrateScopeFromMeta({
      projectId: args.projectId,
      projectTitle: args.projectTitle,
      vaultId: currentBinding.vaultId,
      bindingVersion: currentBinding.bindingVersion,
      workspacePath: args.workspacePath,
      workspaceType: args.workspaceType,
      focus: currentMeta?.projectFocus,
    });
    return { convId: selectedId, messages: currentMessages, created: false };
  }

  // 空对话可直接绑定/改绑当前 id（有消息后禁止换项目，由 Rust 强制）；
  // 未绑定项目的对话在显式请求 bindCurrentIfUnbound 时，直接原地绑定当前对话，不跳转
  if (currentEmpty || (args.bindCurrentIfUnbound && !currentBinding)) {
    if (args.t && !currentEmpty) {
      await saveConv(selectedId, currentMessages, currentMeta?.title ?? args.t("agent.new_conv"));
    }
    const entry = await bindConversationProject(selectedId, args.projectId);
    hydrateScopeFromMeta({
      projectId: args.projectId,
      projectTitle: args.projectTitle,
      vaultId: entry.projectBinding?.vaultId,
      bindingVersion: entry.projectBinding?.bindingVersion,
      workspacePath: args.workspacePath,
      workspaceType: args.workspaceType,
      focus: entry.projectFocus,
    });
    return { convId: selectedId, messages: currentMessages, created: false };
  }

  // 切换前先保存当前对话，避免有消息的全局/其他项目对话丢失
  if (args.t) {
    await saveConv(selectedId, currentMessages, args.t("agent.new_conv"));
  }

  const latest = findLatestProjectConversation(args.projectId);
  if (latest && latest.id !== selectedId) {
    const cached = useAgentStore.getState().conversationsById[latest.id]?.messages;
    const msgs = cached?.length ? cached : await loadConvMessages(latest.id);
    const nextMessages =
      msgs.length > 0 ? msgs : args.t ? [makeWelcomeMsg(args.t)] : [];
    useAgentStore.getState().selectConversation(latest.id, nextMessages);
    hydrateScopeFromMeta({
      projectId: args.projectId,
      projectTitle: args.projectTitle,
      vaultId: latest.projectBinding?.vaultId,
      bindingVersion: latest.projectBinding?.bindingVersion,
      workspacePath: args.workspacePath,
      workspaceType: args.workspaceType,
      focus: latest.projectFocus,
    });
    return {
      convId: latest.id,
      messages: useAgentStore.getState().conversationsById[latest.id].messages,
      created: false,
    };
  }

  const newId = genId();
  const nextMessages = args.t ? [makeWelcomeMsg(args.t)] : [];
  useAgentStore.getState().selectConversation(newId, nextMessages);
  const entry = await bindConversationProject(newId, args.projectId);
  hydrateScopeFromMeta({
    projectId: args.projectId,
    projectTitle: args.projectTitle,
    vaultId: entry.projectBinding?.vaultId,
    bindingVersion: entry.projectBinding?.bindingVersion,
    workspacePath: args.workspacePath,
    workspaceType: args.workspaceType,
    focus: entry.projectFocus,
  });
  return { convId: newId, messages: nextMessages, created: true };
}

/** 从历史 meta hydrate；无 binding 则清空本地 scope */
export async function hydrateScopeForConversation(
  convId: string,
  projectTitleFallback?: string,
): Promise<void> {
  const meta = getConvIndexSync().find((c) => c.id === convId);
  const binding = meta?.projectBinding;
  if (!binding) {
    useProjectAgentStore.getState().clearLocalScope();
    return;
  }
  const nav = useProjectAgentStore.getState().navigation;
  const detail = await api.getProject(binding.projectId).catch(() => null);
  if (useAgentStore.getState().selectedConversationId !== convId) return;
  const title = detail?.project.title
    ?? (nav?.projectId === binding.projectId ? nav.projectTitle : projectTitleFallback)
    ?? "";
  hydrateScopeFromMeta({
    projectId: binding.projectId,
    projectTitle: title,
    vaultId: binding.vaultId,
    bindingVersion: binding.bindingVersion,
    workspacePath: detail?.project.path ?? detail?.workspaceProfile?.rootPath,
    workspaceType: detail?.workspaceProfile?.workspaceType,
    focus: meta?.projectFocus,
  });
}

/**
 * 发起一条绑定指定项目的新对话（对话列表项目分组标题的「+」入口）。
 * 落盘顺序与「新建对话」一致：先保存当前对话，再新建空对话并绑定该项目。
 */
export async function startProjectConversation(args: {
  projectId: string;
  projectTitle: string;
  workspacePath?: string | null;
  workspaceType?: string | null;
  t: TFunction;
}): Promise<string> {
  await refreshConvIndex();
  const state = useAgentStore.getState();
  await saveConv(
    state.selectedConversationId,
    selectedConversationMessages(),
    args.t("agent.new_conv"),
  );
  const newId = genId();
  state.selectConversation(newId, [makeWelcomeMsg(args.t)]);
  // 先登记豁免标记：紧随其后的全局视图清理 effect 不应把刚建立的绑定解掉。
  explicitProjectStarts.add(newId);
  const entry = await bindConversationProject(newId, args.projectId);
  hydrateScopeFromMeta({
    projectId: args.projectId,
    projectTitle: args.projectTitle,
    vaultId: entry.projectBinding?.vaultId,
    bindingVersion: entry.projectBinding?.bindingVersion,
    workspacePath: args.workspacePath,
    workspaceType: args.workspaceType,
    focus: entry.projectFocus,
  });
  return newId;
}

/** 新建对话后：若仍在项目页，绑定 NavigationContext 项目 */
export async function bindNewConversationIfNavigatingProject(convId: string): Promise<void> {
  const nav = useProjectAgentStore.getState().navigation;
  if (!nav) {
    useProjectAgentStore.getState().clearLocalScope();
    return;
  }
  const entry = await bindConversationProject(convId, nav.projectId);
  hydrateScopeFromMeta({
    projectId: nav.projectId,
    projectTitle: nav.projectTitle,
    vaultId: entry.projectBinding?.vaultId,
    bindingVersion: entry.projectBinding?.bindingVersion,
    focus: entry.projectFocus,
  });
}

/**
 * 解除当前对话项目绑定（仅空对话）。
 * 有用户消息时返回 false，调用方应新建全局对话。
 */
export async function unbindCurrentConversationProject(): Promise<boolean> {
  const state = useAgentStore.getState();
  const id = state.selectedConversationId;
  const messages = state.conversationsById[id]?.messages ?? [];
  if (hasUserMessages(messages)) return false;
  try {
    await unbindConversationProject(id);
  } catch (e) {
    console.error("unbindCurrentConversationProject failed:", e);
    return false;
  }
  explicitProjectStarts.delete(id);
  useProjectAgentStore.getState().clearLocalScope();
  return true;
}

/**
 * 全局 Agent（无项目页导航）下：空对话默认不绑定项目。
 * 避免离开项目页后欢迎态仍残留上次 binding。
 */
export async function ensureGlobalAgentDefaultUnbound(): Promise<void> {
  const nav = useProjectAgentStore.getState().navigation;
  if (nav) return;
  const state = useAgentStore.getState();
  const selectedId = state.selectedConversationId;
  const messages = state.conversationsById[selectedId]?.messages ?? [];
  if (hasUserMessages(messages)) {
    // 已产生用户消息的对话不再需要豁免标记
    explicitProjectStarts.delete(selectedId);
    return;
  }
  // 用户从对话列表显式发起的项目对话：保留绑定，不算「离开项目页的残留」（REQ-93）。
  if (explicitProjectStarts.has(selectedId)) return;
  await refreshConvIndex();
  const meta = getConvIndexSync().find((c) => c.id === selectedId);
  if (!meta) {
    explicitProjectStarts.delete(selectedId);
    return;
  }
  if (!meta.projectBinding && !useProjectAgentStore.getState().scope) return;
  await unbindCurrentConversationProject();
}
