import { invoke } from "@tauri-apps/api/core";
import type { TFunction } from "../../i18n";
import { conversationOwner, type ConversationOwner } from "../../lib/conversationOwner";
import { postSidecar, resolveSidecarPort } from "../../lib/sidecar";
import { ensureMessageIdentity, newMessageId } from "./messageIdentity";
import type {
  ConversationProjectScope,
  ConvMeta,
  Message,
  ProjectFocusScope,
} from "./types";

// ── 对话历史 — 全局目录（{appData}/conversations/），与项目工作区无关 ──

// 模块级缓存，供 HistoryPanel 的 useState 初始化器同步读取
let _indexCache: ConvMeta[] = [];

// owner 判定下沉到 lib（动作处理器与编辑器服务也要用），这里保留同名 re-export，
// 既有调用点与测试无需改动。
export type { ConversationOwner };
export { conversationOwner };

function invokeConversation<T>(command: string, args: Record<string, unknown> = {}) {
  return invoke<T>(command, { ...args, owner: conversationOwner() });
}

export function getConvIndexSync(): ConvMeta[] {
  return _indexCache;
}

export async function refreshConvIndex(): Promise<ConvMeta[]> {
  try {
    _indexCache = await invokeConversation<ConvMeta[]>("list_convs");
  } catch {
    _indexCache = [];
  }
  emitConvIndexChanged();
  return _indexCache;
}

// ── 工具函数 ─────────────────────────────────────────────────────────

function emitConvIndexChanged() {
  window.dispatchEvent(new CustomEvent("tlb:conv-index-changed"));
}

export function makeWelcomeMsg(t: TFunction): Message {
  return { role: "assistant", messageId: newMessageId(), content: t("agent.welcome"), createdAt: Date.now() };
}

const TOOL_TRACE_RECENT_TURNS = 4;
const TOOL_TRACE_MAX_ENTRIES = 12;
const TOOL_TRACE_MAX_OUTPUT = 2000;

export function toSidecarChatHistory(messages: Message[]) {
  const firstUser = messages.findIndex((message) => message.role === "user");
  if (firstUser < 0) return [];
  const kept = messages
    .slice(firstUser)
    .filter((message) => message.role === "user" || message.role === "assistant");

  // Bounded tool history: keep the last N turns' outputs, older turns keep only
  // the call names/args so the model still sees that the work happened.
  const tracedIndices = kept
    .map((message, index) =>
      message.role === "assistant" && (message.toolCalls?.length ?? 0) > 0 ? index : -1,
    )
    .filter((index) => index >= 0);
  const recentCutoff =
    tracedIndices.length > TOOL_TRACE_RECENT_TURNS
      ? tracedIndices[tracedIndices.length - TOOL_TRACE_RECENT_TURNS]
      : 0;

  return kept.map((message, index) => {
    const tool_trace =
      message.role === "assistant"
        ? (message.toolCalls ?? [])
            .filter((call) => call.status === "done")
            .slice(-TOOL_TRACE_MAX_ENTRIES)
            .map((call) => ({
              name: call.name,
              input: call.input ?? {},
              output:
                index >= recentCutoff
                  ? (call.output ?? "").slice(0, TOOL_TRACE_MAX_OUTPUT)
                  : "",
              // 旧回合不再只有空输出：带上后端给的一行结论，sidecar 渲染成
              // 「动作 → 结论」，模型不会把「调过」误读成「没结果」。
              evidence: call.evidence ?? "",
              status: call.status,
            }))
        : [];
    return {
      role: message.role as "user" | "assistant",
      content: message.content,
      thought: message.thought,
      // L2：提交回合的结构化载荷必须原样带给 sidecar（它只认这份字段，正文只负责
      // 展示）；其余消息不带这个键。见设计文档 §11。
      ...(message.uiAction ? { ui_action: message.uiAction } : {}),
      deep_analysis: (message.deepAnalysis ?? []).slice(-3).map((run) => ({
        run_id: run.runId,
        method: run.method,
        method_display_name: run.methodDisplayName,
        status: run.status,
        summary: run.summary,
        unresolved_questions: (run.unresolvedQuestions ?? []).slice(0, 20),
        stages: run.stages.slice(0, 10).map((stage) => ({
          id: stage.id,
          title: stage.title,
          status: stage.status,
          summary: stage.summary,
          evidence_refs: (stage.evidenceRefs ?? []).slice(0, 20),
          assumptions: (stage.assumptions ?? []).slice(0, 20),
          unknowns: (stage.unknowns ?? []).slice(0, 20),
        })),
      })),
      mentions: message.mentions ?? [],
      attachments: (message.attachments ?? []).map((attachment) => ({
        path: attachment.path,
        name: attachment.name,
        mime_type: attachment.mimeType,
      })),
      tool_trace,
    };
  });
}

export function genId(): string {
  const id = crypto.randomUUID();
  return conversationOwner() === "companion" ? `companion:${id}` : id;
}

/** Stable snapshot of conversational content; ignores streaming flags and display timestamps. */
export function convContentFingerprint(messages: Message[]): string {
  return JSON.stringify(messages.map((m) => ({
    role: m.role,
    content: m.content,
    thought: m.thought ?? "",
    spokenCommentary: (m.blocks ?? []).flatMap((block) => block.type === "commentary" && block.spokenText
      ? [{ sourceSeq: block.sourceSeq, text: block.spokenText, tone: block.tone }] : []),
    mentions: m.mentions ?? [],
    attachments: (m.attachments ?? []).map((a) => ({ path: a.path, name: a.name })),
    toolCalls: (m.toolCalls ?? []).map((c) => ({
      name: c.name,
      status: c.status,
      output: c.output ?? "",
    })),
  })));
}

const lastSavedFingerprint = new Map<string, string>();

export function rememberConvContent(id: string, messages: Message[]): void {
  lastSavedFingerprint.set(id, convContentFingerprint(messages));
}

export function convContentUnchanged(id: string, messages: Message[]): boolean {
  return lastSavedFingerprint.get(id) === convContentFingerprint(messages);
}

export async function loadConvMessages(id: string): Promise<Message[]> {
  try {
    const raw = await invokeConversation<string>("load_conv", { id });
    const messages = ensureMessageIdentity(JSON.parse(raw) as Message[], id);
    rememberConvContent(id, messages);
    return messages;
  } catch {
    rememberConvContent(id, []);
    return [];
  }
}

function fallbackTitle(messages: Message[], defaultTitle: string): string {
  const firstUser = messages.find((m) => m.role === "user");
  if (!firstUser) return defaultTitle;
  return firstUser.content.slice(0, 30) + (firstUser.content.length > 30 ? "…" : "");
}

const titleRequests = new Set<string>();

export async function requestGeneratedTitle(id: string, messages: Message[], replaceLegacyFallback = false) {
  if (titleRequests.has(id)) return;
  const original = _indexCache.find((conv) => conv.id === id);
  if (!original || (original.titleGenerated && !replaceLegacyFallback)) return;
  const expectedTitle = original.title;
  const history = messages
    .filter((m) => m.role === "user" || m.role === "assistant")
    .map((m) => ({ role: m.role, content: m.content }));
  if (!history.some((m) => m.role === "user")) return;

  titleRequests.add(id);
  try {
    const port = await resolveSidecarPort();
    const response = await postSidecar(port, "/chat/title", { messages: history });
    if (!response.ok) return;
    const data = (await response.json()) as { title?: unknown };
    if (typeof data.title === "string" && data.title.trim() && data.title.trim() !== "新对话") {
      const latest = _indexCache.find((conv) => conv.id === id);
      if (latest?.title === expectedTitle) await updateConvTitle(id, data.title, expectedTitle);
    }
  } catch {
    // 标题生成是体验增强，失败时保留 saveConv 写入的 fallback 标题。
  } finally {
    titleRequests.delete(id);
  }
}

// ── 核心 CRUD ────────────────────────────────────────────────────────

export async function saveConv(id: string, messages: Message[], defaultTitle: string) {
  const userMsgs = messages.filter((m) => m.role === "user");
  if (userMsgs.length === 0) return;

  const toSave = messages.map((m) => ({ ...m, streaming: false }));
  if (convContentUnchanged(id, toSave)) return;

  if (!lastSavedFingerprint.has(id)) {
    try {
      const raw = await invokeConversation<string>("load_conv", { id });
      const onDisk = JSON.parse(raw) as Message[];
      if (convContentFingerprint(onDisk) === convContentFingerprint(toSave)) {
        rememberConvContent(id, toSave);
        return;
      }
    } catch {
      // no existing file — fall through and create
    }
  }

  const existing = _indexCache.find((c) => c.id === id);
  const now = Date.now();
  const title = existing?.titleGenerated
    ? existing.title
    : fallbackTitle(messages, defaultTitle);
  const shouldGenerateTitle = !existing?.titleGenerated;

  try {
    await invokeConversation("save_conv", {
      id,
      title,
      createdAt: existing?.createdAt ?? now,
      updatedAt: now,
      titleGenerated: existing?.titleGenerated ?? false,
      compressed: existing?.compressed ?? false,
      messagesJson: JSON.stringify(toSave),
    });
    rememberConvContent(id, toSave);
    await refreshConvIndex();
  } catch (e) {
    console.error("saveConv failed:", e);
    return;
  }

  if (shouldGenerateTitle) {
    void requestGeneratedTitle(id, toSave);
  }
}

/**
 * 重命名会话。返回是否真的写成功：调用方（如伙伴工作台）需要在失败时告诉用户，
 * 而不是像自动命名那样静默回落。
 */
export async function updateConvTitle(id: string, title: string, expectedTitle?: string): Promise<boolean> {
  const cleanTitle = title.trim();
  if (!cleanTitle) return false;
  try {
    await invokeConversation("update_conv_title", { id, title: cleanTitle, ...(expectedTitle == null ? {} : { expectedTitle }) });
    await refreshConvIndex();
    return true;
  } catch (e) {
    console.error("updateConvTitle failed:", e);
    return false;
  }
}

/**
 * 是否已归档。
 *
 * 归档 = 生命周期状态，不是删除：原始消息文件、索引条目和检索能力都保留，
 * 只是不再出现在左侧活跃列表里。
 */
export function isArchived(meta: Pick<ConvMeta, "status">): boolean {
  return meta.status === "archived";
}

/** 活跃（未归档）会话，保持既有排序不变。 */
export function activeConvs(index: ConvMeta[] = _indexCache): ConvMeta[] {
  return index.filter((conv) => !isArchived(conv));
}

/** 已归档会话，按归档时间倒序（缺省回落到 updatedAt）。 */
export function archivedConvs(index: ConvMeta[] = _indexCache): ConvMeta[] {
  return index
    .filter(isArchived)
    .sort((a, b) => (b.archivedAt ?? b.updatedAt) - (a.archivedAt ?? a.updatedAt));
}

/**
 * 归档单条对话：只改生命周期状态，不删除任何原始记录，仍参与历史检索。
 * 成功后就地更新缓存条目，避免整表 refresh 带来的列表闪动。
 */
export async function archiveConv(id: string): Promise<void> {
  try {
    const entry = await invokeConversation<ConvMeta>("archive_conv", { id });
    applyConvMeta(id, entry, { status: "archived", archivedAt: Date.now() });
  } catch (e) {
    console.error("archiveConv failed:", e);
  }
}

/** 取消归档，把会话恢复回活跃列表。 */
export async function unarchiveConv(id: string): Promise<void> {
  try {
    const entry = await invokeConversation<ConvMeta>("unarchive_conv", { id });
    applyConvMeta(id, entry, { status: null, archivedAt: null });
  } catch (e) {
    console.error("unarchiveConv failed:", e);
  }
}

/**
 * 用命令返回值更新缓存条目；字段缺失时回落到调用方给定的期望值。
 *
 * 必须重建数组而不是就地改对象：HistoryPanel 这类消费者把 `_indexCache` 直接存进
 * React state，就地改对象时数组引用不变，React 视为「同一个数组」而跳过重渲染，
 * 表现为「点了归档但列表没变化」（记录其实已归档）。重建数组同时保留
 * 「只改这一条、不做整表 refresh」的意图，避免列表闪动。
 */
function applyConvMeta(
  id: string,
  entry: ConvMeta | null | undefined,
  fallback: Pick<ConvMeta, "status" | "archivedAt">,
): void {
  _indexCache = _indexCache.map((c) =>
    c.id === id
      ? {
          ...c,
          status: entry?.status ?? fallback.status,
          archivedAt: entry?.archivedAt ?? fallback.archivedAt,
        }
      : c,
  );
  emitConvIndexChanged();
}

/**
 * 归一化会话备注：前后空白裁剪；空串等价于「无备注」（返回 null）。
 * 与 Rust `set_conv_note` 的语义保持一致（trim 后为空即删除）。
 */
export function normalizeConvNote(note: string): string | null {
  const trimmed = note.trim();
  return trimmed.length > 0 ? trimmed : null;
}

/**
 * 设置/清除会话备注（便利贴）。空串等价于删除。
 * 备注由用户手写、按单个对话绑定，删除会话时一并消失。
 */
export async function updateConvNote(id: string, note: string): Promise<void> {
  try {
    const entry = await invokeConversation<ConvMeta>("set_conv_note", { id, note: normalizeConvNote(note) ?? "" });
    const cached = _indexCache.find((c) => c.id === id);
    if (cached) {
      cached.note = entry.note ?? null;
      cached.noteUpdatedAt = entry.noteUpdatedAt ?? null;
    }
    emitConvIndexChanged();
  } catch (e) {
    console.error("updateConvNote failed:", e);
  }
}

/**
 * 设置/取消会话标星（REQ-175）。与 Rust `set_conv_starred` 一致：不改变 `updatedAt`，
 * 因此取消标星后会话按时间序自然回到原位置，不需要额外记录「原位置」。
 * 返回是否写成功，供调用方在失败时保持图标原样。
 */
export async function updateConvStarred(id: string, starred: boolean): Promise<boolean> {
  try {
    const entry = await invokeConversation<ConvMeta>("set_conv_starred", { id, starred });
    const cached = _indexCache.find((c) => c.id === id);
    if (cached) cached.starred = entry.starred ?? null;
    emitConvIndexChanged();
    return true;
  } catch (e) {
    console.error("updateConvStarred failed:", e);
    return false;
  }
}

/**
 * 左侧列表排序（REQ-175）：标星优先置顶，其余按 `updatedAt` 倒序。
 * 标星写入不改 `updatedAt`，所以取消标星即回落原位；
 * 调用方须在「更多 +N」截断之前完成排序，否则标星会话会被折进「更多」。
 */
export function compareConvOrder(a: ConvMeta, b: ConvMeta): number {
  const aStar = a.starred ? 1 : 0;
  const bStar = b.starred ? 1 : 0;
  if (aStar !== bStar) return bStar - aStar;
  return b.updatedAt - a.updatedAt;
}

/** 同步读取某会话的备注（供组件初始化）。 */
export function getConvNoteSync(id: string): string {
  return _indexCache.find((c) => c.id === id)?.note ?? "";
}

export async function markConvCompressed(id: string) {  try {
    await invokeConversation("mark_conv_compressed", { id });
    await refreshConvIndex();
  } catch (e) {
    console.error("markConvCompressed failed:", e);
  }
}

/** 删除会话；同样返回结果，供需要给出错误的调用方使用。 */
export async function deleteConv(id: string): Promise<boolean> {
  try {
    await invokeConversation("delete_conv", { id });
    lastSavedFingerprint.delete(id);
    _indexCache = _indexCache.filter((c) => c.id !== id);
    emitConvIndexChanged();
    return true;
  } catch (e) {
    console.error("deleteConv failed:", e);
    return false;
  }
}

export async function bindConversationProject(
  id: string,
  projectId: string,
  focus?: ProjectFocusScope | null,
): Promise<ConvMeta> {
  const entry = await invokeConversation<ConvMeta>("bind_conversation_project", {
    id,
    projectId,
    focus: focus ?? null,
  });
  await refreshConvIndex();
  return entry;
}

export async function unbindConversationProject(id: string): Promise<ConvMeta> {
  const entry = await invokeConversation<ConvMeta>("unbind_conversation_project", { id });
  await refreshConvIndex();
  return entry;
}

export async function updateConversationProjectFocus(
  id: string,
  focus: ProjectFocusScope,
): Promise<ProjectFocusScope> {
  const next = await invokeConversation<ProjectFocusScope>("update_conversation_project_focus", {
    id,
    focus,
  });
  await refreshConvIndex();
  return next;
}

export async function getConversationProjectScope(
  id: string,
): Promise<ConversationProjectScope> {
  return invokeConversation<ConversationProjectScope>("get_conversation_project_scope", { id });
}

/** 当前 vault 内绑定到指定项目的最近对话（按 updatedAt） */
export function findLatestProjectConversation(projectId: string): ConvMeta | undefined {
  return _indexCache.find((c) => c.projectBinding?.projectId === projectId);
}

// ── 启动时从 localStorage 迁移旧数据 ──────────────────────────────────

const LEGACY_INDEX_KEY = "tlb:conv-index";
const LEGACY_PREFIX = "tlb:conv:";

export async function migrateFromLocalStorage() {
  if (conversationOwner() !== "main_agent") return;
  const raw = localStorage.getItem(LEGACY_INDEX_KEY);
  if (!raw) return;

  let legacyIndex: ConvMeta[];
  try {
    legacyIndex = JSON.parse(raw) as ConvMeta[];
  } catch {
    localStorage.removeItem(LEGACY_INDEX_KEY);
    return;
  }
  if (legacyIndex.length === 0) {
    localStorage.removeItem(LEGACY_INDEX_KEY);
    return;
  }

  for (const meta of legacyIndex) {
    const msgsRaw = localStorage.getItem(LEGACY_PREFIX + meta.id);
    if (!msgsRaw) continue;
    try {
      await invokeConversation("save_conv", {
        id: meta.id,
        title: meta.title,
        createdAt: meta.createdAt,
        updatedAt: meta.updatedAt,
        titleGenerated: meta.titleGenerated ?? false,
        compressed: meta.compressed ?? false,
        messagesJson: msgsRaw,
      });
    } catch {
      // 单条迁移失败不阻断其余条目
    }
    localStorage.removeItem(LEGACY_PREFIX + meta.id);
  }
  localStorage.removeItem(LEGACY_INDEX_KEY);
}

// ── 展示工具 ─────────────────────────────────────────────────────────

export function fmtDate(ts: number, t: TFunction): string {
  const d = new Date(ts);
  const now = new Date();
  const diffDays = Math.floor((now.getTime() - ts) / 86400000);
  if (diffDays === 0) return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  if (diffDays === 1) return t("agent.yesterday");
  if (diffDays < 7) return t("settings.trash.time_days_ago", { n: diffDays });
  return d.toLocaleDateString([], { month: "short", day: "numeric" });
}

/**
 * 悬停提示用的完整时间（日期 + 时刻）。
 *
 * 左侧对话列表不再常驻显示时间，行内的时间被移到 `title` 提示里；
 * 因此这里给出的必须是能独立读懂的时间点，而不是「昨天」这类相对描述。
 */
export function fmtTooltipTime(ts: number): string {
  const d = new Date(ts);
  if (Number.isNaN(d.getTime())) return "";
  return d.toLocaleString([], {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}
