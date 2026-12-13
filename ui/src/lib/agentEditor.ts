/**
 * 应用级会话编辑器服务（S3 第一段：会话选择 + 模型与思考档位）。
 *
 * 为什么需要这一层：草稿、附件、模型档位原本散在 AgentPanel / ConversationLlmSelector /
 * CompanionWorkspace 三处组件 state 里。动作处理器在组件树之外，读不到它们；
 * 若在动作侧另存一份，就会出现两个真相源（用户改了一半、动作改了一半）。
 * 这里只读写既有的 agentStore 与 Host 命令，**不新建第二份输入框状态**。
 *
 * 本期含附件增删（S3 第二段），仍不含提交：提交属 S4（受理与队列），
 * 那条链路要冻结快照、清草稿、进待发队列，与"改选择"不是一个风险量级。
 */

import { invoke } from "@tauri-apps/api/core";

import { useAgentStore } from "../stores/agentStore";
import { useFileStore } from "../stores/fileStore";
import { conversationOwner } from "./conversationOwner";
import { guessMime } from "./fileAttachments";
import { getLlmCapabilities, resolveSidecarPort } from "./sidecar";
import {
  api,
  type ActiveLlm,
  type ConversationLlmOverride,
  type ReasoningEffort,
} from "./tauri";
import { preserveReasoningEffort } from "./conversationReasoning";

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
  | "revision_conflict"
  | "internal_error";

export interface AgentEditorOutcome {
  ok: boolean;
  code?: AgentEditorCode;
  summary?: string;
  snapshot?: AgentEditorSnapshot;
  /**
   * 附件身份：名称、类型、大小、引用。**不回正文**——
   * 设计 8.2 要求状态里不出现内容，否则一次「添加附件」就把文件读进了模型上下文。
   */
  attachment?: {
    path: string;
    name: string;
    mimeType: string;
    size: number;
  };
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

  const previous = await readConvOverride(cid);
  const next: ConversationLlmOverride = {
    provider,
    model,
    baseUrl: profile.base_url,
    // 切换模型不应把用户在当前会话里选过的档位改回模型默认。
    reasoningEffort: preserveReasoningEffort(
      previous?.reasoningEffort,
      null,
      profile.reasoning_effort,
    ),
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


/** 主 Agent 草稿的附件上限。伙伴气泡另有 5 的限额，语义不同，不要合并成同一个常量。 */
const MAX_AGENT_ATTACHMENTS = 10;

/** 单个附件上限，与内嵌预览的 32 MB 对齐：超过这个体积本来也预览不了。 */
const MAX_ATTACHMENT_BYTES = 32 * 1024 * 1024;

function isAbsoluteOrUrl(value: string): boolean {
  return (
    value.startsWith("/") ||
    value.startsWith("\\") ||
    /^[A-Za-z]:[\\/]/.test(value) ||
    value.includes("://")
  );
}

/**
 * 添加附件。只接受**工作区相对路径**。
 *
 * 为什么拒绝绝对路径：这条通道由模型触发，收绝对路径等于把整个文件系统变成可读区。
 * 用户自己在文件对话框里挑文件不走这里（那是显式授权的一次性动作），
 * 工具通道必须守在项目根内。真实路径、符号链接、是不是文件都由 Host 判定，
 * 前端只负责把结果说清楚。
 */
export async function addAgentAttachment(
  sourcePath: string,
  conversationId?: string,
): Promise<AgentEditorOutcome> {
  const cid = conversationId ?? currentConversationId();
  const raw = sourcePath.trim();
  if (!raw) {
    return { ok: false, code: "invalid_args", summary: "路径为空" };
  }
  if (isAbsoluteOrUrl(raw)) {
    return {
      ok: false,
      code: "policy_denied",
      summary: "只接受工作区相对路径；绝对路径与 URL 不作为本地附件",
    };
  }

  const projectId = useFileStore.getState().projectId;
  let meta: { absolute_path: string; name: string; size: number };
  try {
    meta = await api.workspaceFileMeta(raw, projectId);
  } catch (error) {
    // Host 的错误文本比前端猜得准（not a file / is a directory / 越出项目根），原样转述。
    return { ok: false, code: "not_found", summary: String(error) };
  }
  if (meta.size > MAX_ATTACHMENT_BYTES) {
    const limit = MAX_ATTACHMENT_BYTES / 1024 / 1024;
    return {
      ok: false,
      code: "invalid_args",
      summary: `${meta.name} 有 ${(meta.size / 1024 / 1024).toFixed(1)} MB，超过 ${limit} MB 上限`,
    };
  }

  const current = useAgentStore.getState().conversationsById[cid]?.draft?.attachments ?? [];
  // 名称与类型取 Host 解析后的真实文件名：入参可能带着多余分隔符，拼出来的名字会误导用户。
  const mimeType = guessMime(meta.name);
  if (current.some((item) => item.path === meta.absolute_path)) {
    // 幂等：同一次动作重放不该变成两份附件，也不该报失败。
    return {
      ok: true,
      summary: `${meta.name} 已在附件里`,
      attachment: { path: meta.absolute_path, name: meta.name, mimeType, size: meta.size },
    };
  }
  if (current.length >= MAX_AGENT_ATTACHMENTS) {
    return {
      ok: false,
      code: "invalid_args",
      summary: `附件已达 ${MAX_AGENT_ATTACHMENTS} 个上限，先移除再添加`,
    };
  }

  useAgentStore.getState().setDraft(cid, {
    attachments: [...current, { path: meta.absolute_path, name: meta.name, mimeType }],
  });
  selectionRevision += 1;
  return {
    ok: true,
    summary: `已添加附件 ${meta.name}（${Math.max(1, Math.round(meta.size / 1024))} KB）`,
    attachment: { path: meta.absolute_path, name: meta.name, mimeType, size: meta.size },
  };
}

/**
 * 移除附件。先按完整路径精确匹配，再按名称匹配；同名歧义不猜。
 *
 * 按路径而不是按下标记事：动作在组件树之外执行，索引在两次动作之间可能已经变了。
 */
export async function removeAgentAttachment(
  target: string,
  conversationId?: string,
): Promise<AgentEditorOutcome> {
  const cid = conversationId ?? currentConversationId();
  const raw = target.trim();
  if (!raw) {
    return { ok: false, code: "invalid_args", summary: "要移除的附件路径或名称为空" };
  }
  const current = useAgentStore.getState().conversationsById[cid]?.draft?.attachments ?? [];
  let index = current.findIndex((item) => item.path === raw);
  if (index < 0) {
    const matches = current
      .map((item, position) => ({ item, position }))
      .filter((entry) => entry.item.name === raw);
    if (matches.length > 1) {
      return {
        ok: false,
        code: "invalid_args",
        summary: `有 ${matches.length} 个同名附件，请用完整路径指定`,
      };
    }
    index = matches.length === 1 ? matches[0].position : -1;
  }
  if (index < 0) {
    return { ok: false, code: "not_found", summary: `草稿里没有这个附件：${raw}` };
  }
  const removed = current[index];
  useAgentStore.getState().setDraft(cid, {
    attachments: current.filter((_, position) => position !== index),
  });
  selectionRevision += 1;
  return { ok: true, summary: `已移除附件 ${removed.name}` };
}


/**
 * 草稿文本指纹：内容一变，就不是同一个 revision。
 *
 * 设计 8.1 要求「替换文本必须携带精确 revision」。这里用内容指纹而不是递增计数，
 * 是因为**用户手动打字不会经过本模块**——计数只在工具写入时自增，用户改过之后
 * 模型手里的旧计数仍然"匹配"，替换就会覆盖掉用户刚写的内容。
 * 指纹对写入来源无要求：谁改的都会让指纹变。
 */
export function draftRevisionOf(text: string): string {
  let hash = 0;
  for (let index = 0; index < text.length; index += 1) {
    hash = (hash * 31 + text.charCodeAt(index)) | 0;
  }
  return `${text.length}:${(hash >>> 0).toString(36)}`;
}

export function currentDraftRevision(conversationId?: string): string {
  const cid = conversationId ?? currentConversationId();
  const text = useAgentStore.getState().conversationsById[cid]?.draft?.text ?? "";
  return draftRevisionOf(text);
}

/**
 * 追加草稿文本（默认行为）。
 *
 * 追加不要求 revision：它不会覆盖用户已有的内容。两段之间自动补一个换行，
 * 否则「第一句」+「第二句」会粘成「第一句第二句」。
 */
export async function appendAgentDraftText(
  text: string,
  conversationId?: string,
): Promise<AgentEditorOutcome> {
  const cid = conversationId ?? currentConversationId();
  if (!text.trim()) {
    return { ok: false, code: "invalid_args", summary: "文本为空" };
  }
  const current = useAgentStore.getState().conversationsById[cid]?.draft?.text ?? "";
  const next = current ? (current.endsWith("\n") ? `${current}${text}` : `${current}\n${text}`) : text;
  useAgentStore.getState().setDraft(cid, { text: next });
  return {
    ok: true,
    summary: `已追加 ${text.length} 个字符到草稿（未发送）`,
    snapshot: {
      conversationId: cid,
      draftTextLength: next.length,
      attachments: useAgentStore.getState().conversationsById[cid]?.draft?.attachments?.length ?? 0,
      provider: null,
      model: null,
      effort: null,
      efforts: null,
      selectionRevision,
    },
  };
}

/**
 * 整段替换草稿文本。必须带 expectedRevision，且必须与当前指纹一致。
 *
 * 设计 8.1：不因打开页面或执行动作而清空草稿。用户在本模块之外改了内容，
 * 这里就拒绝——宁可让模型重读一次，也不能把用户刚写的顶掉。
 */
export async function replaceAgentDraftText(
  text: string,
  expectedRevision: string,
  conversationId?: string,
): Promise<AgentEditorOutcome> {
  const cid = conversationId ?? currentConversationId();
  const current = useAgentStore.getState().conversationsById[cid]?.draft?.text ?? "";
  const actual = draftRevisionOf(current);
  if (!expectedRevision) {
    return { ok: false, code: "invalid_args", summary: "替换草稿必须携带 expected_revision" };
  }
  if (expectedRevision !== actual) {
    return {
      ok: false,
      code: "revision_conflict",
      summary: "草稿在此期间被改过，未替换；请按当前内容重试",
    };
  }
  useAgentStore.getState().setDraft(cid, { text });
  return {
    ok: true,
    summary: `已替换草稿（${text.length} 个字符，未发送）`,
    snapshot: {
      conversationId: cid,
      draftTextLength: text.length,
      attachments: useAgentStore.getState().conversationsById[cid]?.draft?.attachments?.length ?? 0,
      provider: null,
      model: null,
      effort: null,
      efforts: null,
      selectionRevision,
    },
  };
}
