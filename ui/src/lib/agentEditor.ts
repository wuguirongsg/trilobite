/**
 * 应用级会话编辑器服务（S3 第一段：会话选择 + 模型与思考档位）。
 *
 * 为什么需要这一层：草稿、附件、模型档位原本散在 AgentPanel / ConversationLlmSelector /
 * CompanionWorkspace 三处组件 state 里。动作处理器在组件树之外，读不到它们；
 * 若在动作侧另存一份，就会出现两个真相源（用户改了一半、动作改了一半）。
 * 这里只读写既有的 agentStore 与 Host 命令，**不新建第二份输入框状态**。
 *
 * 本期不含附件增删与提交：前者要 Host 解析真实路径与 opaque 引用，后者属 S4
 * （提交受理与队列）。两者都会改动草稿 revision 语义，混在一起会把边界搅乱。
 */

import { invoke } from "@tauri-apps/api/core";

import { useAgentStore } from "../stores/agentStore";
import { conversationOwner } from "./conversationOwner";
import { getLlmCapabilities, resolveSidecarPort } from "./sidecar";
import {
  api,
  type ActiveLlm,
  type ConversationLlmOverride,
  type ReasoningEffort,
} from "./tauri";

/** 会话索引里我们关心的那几列，避免把整个 ConvMeta 拖成 lib → components 依赖。 */
interface ConvMetaRow {
  id: string;
  llmOverride?: ConversationLlmOverride | null;
}

export interface AgentEditorSnapshot {
  conversationId: string;
  draftTextLength: number;
  attachments: number;
  provider: string | null;
  model: string | null;
  effort: ReasoningEffort | null;
  /** 该模型允许的档位；取不到能力时为 null，而不是空数组（空数组会被读成"无可用档位"）。 */
  efforts: ReasoningEffort[] | null;
  selectionRevision: number;
}

export type AgentEditorCode =
  | "not_ready"
  | "not_found"
  | "invalid_args"
  | "unsupported"
  | "policy_denied"
  | "internal_error";

export interface AgentEditorOutcome {
  ok: boolean;
  code?: AgentEditorCode;
  summary?: string;
  snapshot?: AgentEditorSnapshot;
}

/**
 * 选择快照的版本号。
 *
 * 设计 8.3 要求提交时按冻结的快照执行，而不是提交那一刻再读一次——否则用户在等待
 * 期间切换模型，会把内容发到另一个模型上。这里只维护单调计数，S4 提交受理时用它比对：
 * 版本变了就拒绝旧冻结值，而不是悄悄改用新的。
 */
let selectionRevision = 0;

export function currentSelectionRevision(): number {
  return selectionRevision;
}

export function resetAgentEditorForTest(): void {
  selectionRevision = 0;
}

function currentConversationId(): string {
  return useAgentStore.getState().selectedConversationId;
}

function draftSnapshot(conversationId: string) {
  const bucket = useAgentStore.getState().conversationsById[conversationId];
  return {
    draftTextLength: bucket?.draft?.text?.length ?? 0,
    attachments: bucket?.draft?.attachments?.length ?? 0,
  };
}

/** owner 域由 Host 判定，这里只决定问哪个 namespace。 */
async function readConvRows(): Promise<ConvMetaRow[] | null> {
  try {
    return await invoke<ConvMetaRow[]>("list_convs", { owner: conversationOwner() });
  } catch {
    return null;
  }
}

async function readConvOverride(conversationId: string): Promise<ConversationLlmOverride | null> {
  const rows = await readConvRows();
  if (!rows) return null;
  return rows.find((row) => row.id === conversationId)?.llmOverride ?? null;
}

/** 会话未绑定模型时的写入基座：用全局默认，而不是凭空构造。 */
function overrideFromActive(active: ActiveLlm | null): ConversationLlmOverride | null {
  if (!active?.provider || !active.model) return null;
  return {
    provider: active.provider,
    model: active.model,
    baseUrl: active.base_url,
    reasoningEffort: active.reasoning_effort,
    maxOutputTokens: active.max_output_tokens,
    temperature: active.temperature,
    contextWindowTokens: active.context_window_tokens,
    updatedAt: Date.now(),
  };
}

async function readCapabilities(base: ConversationLlmOverride) {
  try {
    const port = await resolveSidecarPort();
    return await getLlmCapabilities(port, base.provider, base.model);
  } catch {
    // 端口未就绪或请求失败：调用方必须按 not_ready 处理，不能当作"没有档位"。
    return null;
  }
}

function snapshotOf(
  conversationId: string,
  base: ConversationLlmOverride | null,
  efforts: ReasoningEffort[] | null,
): AgentEditorSnapshot {
  return {
    conversationId,
    ...draftSnapshot(conversationId),
    provider: base?.provider ?? null,
    model: base?.model ?? null,
    effort: base?.reasoningEffort ?? null,
    efforts,
    selectionRevision,
  };
}

/**
 * 切换选中的会话。
 *
 * 设计 8.1：只改变当前选中项，不迁移会话数据、不修改其绑定；不能把伙伴窗口的会话
 * 当普通主 Agent 会话处理。已选中时不推进版本号——重复同一动作不该让 S4 的冻结值失效。
 */
export async function selectAgentConversation(
  conversationId: string,
): Promise<AgentEditorOutcome> {
  const owner = conversationOwner();
  const looksCompanion = conversationId.startsWith("companion:");
  if (owner === "main_agent" && looksCompanion) {
    return { ok: false, code: "policy_denied", summary: "companion 会话不在主 Agent 的会话域内" };
  }
  if (owner === "companion" && !looksCompanion) {
    return { ok: false, code: "policy_denied", summary: "主 Agent 会话不在伙伴窗口的会话域内" };
  }

  const rows = await readConvRows();
  if (rows === null) {
    return { ok: false, code: "not_ready", summary: "会话索引暂不可读，未切换" };
  }
  if (!rows.some((row) => row.id === conversationId)) {
    return {
      ok: false,
      code: "not_found",
      summary: `会话不存在或不属于当前域：${conversationId}`,
    };
  }

  if (currentConversationId() !== conversationId) {
    useAgentStore.getState().selectConversation(conversationId);
    selectionRevision += 1;
  }

  const base = await readConvOverride(conversationId);
  const caps = base ? await readCapabilities(base) : null;
  return { ok: true, snapshot: snapshotOf(conversationId, base, caps?.efforts ?? null) };
}

/** 把会话绑定到某个具体模型；地址与参数取该模型自己的 profile。 */
export async function setAgentModel(
  provider: string,
  model: string,
  conversationId?: string,
): Promise<AgentEditorOutcome> {
  const cid = conversationId ?? currentConversationId();
  const catalog = await api.getLlmCatalog().catch(() => []);
  const entry = catalog.find((row) => row.provider === provider);
  if (!entry) {
    const known = catalog.map((row) => row.provider).join(" / ");
    return {
      ok: false,
      code: "invalid_args",
      summary: `未知 provider：${provider}；可选：${known || "（无）"}`,
    };
  }
  const profile = entry.profiles?.[model];
  if (!profile) {
    const known = entry.models?.join(" / ") ?? "";
    return {
      ok: false,
      code: "invalid_args",
      summary: `${provider} 下没有模型 ${model}；可选：${known || "（无）"}`,
    };
  }

  const next: ConversationLlmOverride = {
    provider,
    model,
    baseUrl: profile.base_url,
    reasoningEffort: profile.reasoning_effort,
    maxOutputTokens: profile.max_output_tokens,
    temperature: profile.temperature,
    contextWindowTokens: profile.context_window_tokens,
    updatedAt: Date.now(),
  };
  try {
    await api.setConvLlm(cid, next, conversationOwner());
  } catch (error) {
    return { ok: false, code: "internal_error", summary: `写入会话模型失败：${String(error)}` };
  }

  selectionRevision += 1;
  const caps = await readCapabilities(next);
  return { ok: true, snapshot: snapshotOf(cid, next, caps?.efforts ?? null) };
}

/**
 * 设置思考档位。
 *
 * 设计 8.3：以 provider 实际能力判断，不能只比 TypeScript 枚举；不支持就拒绝并列出
 * 合法选项，不静默降档。会话尚未绑定模型时以全局默认作为基座写入。
 */
export async function setAgentEffort(
  effort: string,
  conversationId?: string,
): Promise<AgentEditorOutcome> {
  const cid = conversationId ?? currentConversationId();
  const convOverride = await readConvOverride(cid);
  const base = convOverride
    ?? overrideFromActive(await api.getActiveLlm().catch(() => null));
  if (!base) {
    return { ok: false, code: "not_ready", summary: "取不到当前模型配置，未修改档位" };
  }

  const caps = await readCapabilities(base);
  if (!caps) {
    return {
      ok: false,
      code: "not_ready",
      summary: "sidecar 未就绪，无法确认该模型支持哪些档位",
    };
  }
  if (!caps.supported) {
    return { ok: false, code: "unsupported", summary: `${base.model} 不支持思考档位` };
  }
  if (!caps.efforts.includes(effort as ReasoningEffort)) {
    return {
      ok: false,
      code: "invalid_args",
      summary: `档位 ${effort} 不可用；可选：${caps.efforts.join(" / ") || "（无）"}`,
    };
  }

  const next: ConversationLlmOverride = {
    ...base,
    reasoningEffort: effort as ReasoningEffort,
    updatedAt: Date.now(),
  };
  try {
    await api.setConvLlm(cid, next, conversationOwner());
  } catch (error) {
    return { ok: false, code: "internal_error", summary: `写入会话档位失败：${String(error)}` };
  }

  selectionRevision += 1;
  return { ok: true, snapshot: snapshotOf(cid, next, caps.efforts) };
}

/**
 * 解除会话级模型绑定，回到全局默认。
 *
 * 设计 8.3：必须显式 inherit_global，不能用 null 同时表示"不修改"和"恢复全局"。
 */
export async function inheritGlobalModel(conversationId?: string): Promise<AgentEditorOutcome> {
  const cid = conversationId ?? currentConversationId();
  try {
    await api.setConvLlm(cid, null, conversationOwner());
  } catch (error) {
    return { ok: false, code: "internal_error", summary: `解除会话绑定失败：${String(error)}` };
  }
  selectionRevision += 1;
  const active = await api.getActiveLlm().catch(() => null);
  const caps = active ? await readCapabilities(overrideFromActive(active)!) : null;
  return {
    ok: true,
    snapshot: snapshotOf(cid, overrideFromActive(active), caps?.efforts ?? null),
  };
}
