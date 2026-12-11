import type { AuthRequest } from "./types";
import { narrateRun, stopRunSpeech, stopVoice } from "../../lib/voice/controller";
import { notifyAgentAudio } from "../../lib/audio/agentAudio";
import { loadAgentPlan } from "../../lib/agentPlans";
import type { TFunction } from "../../i18n";
import {
  parseSse,
  postSidecar,
  requestSidecarJson,
  resolveSidecarPort,
  sidecarUrl,
  SidecarNotReadyError,
  type InferenceConfigEvent,
  type SseEvent,
} from "../../lib/sidecar";
import { useAgentStore } from "../../stores/agentStore";
import type { ProjectAgentScope } from "../../stores/projectAgentStore";
import type { ConversationLlmOverride } from "../../lib/tauri";
import { setUiLogContext } from "../../lib/uiLogger";
import {
  loadConvMessages,
  markConvCompressed,
  saveConv,
  toSidecarChatHistory,
} from "./convStorage";
import { applyDeepAnalysisEvent } from "./deepAnalysis";
import { newMessageId } from "./messageIdentity";
import {
  ANALYSIS_CHECKPOINT_TOOL,
  ANALYSIS_OUTLINE_TOOLS,
  appendAnalysisOutlineSnapshot,
  appendAnalysisSnapshot,
  appendPlanSnapshot,
  appendUiSurfaceSnapshot,
  applyReflection,
  applyThought,
  applyToken,
  applyToolEnd,
  applyToolStart,
  parseAnalysisCheckpoint,
  parseAnalysisOutline,
  parsePlanId,
  parseToolLabel,
  parseUiSurface,
  patchMessageBlocks,
  PLAN_LIFECYCLE_TOOLS,
  RENDER_UI_TOOL,
} from "./streamBlocks";
import type { ContextUsage, Message, MessageContextUsage, ToolDisplay } from "./types";
import type { PromptBreakdown } from "./types";

export interface ChatRunInference {
  reasoning_effort: string;
  max_output_tokens: number | null;
  temperature: number | null;
  context_window_tokens?: number | null;
}

export interface StartChatRunArgs {
  conversationId: string;
  userMessage: Message;
  historyMessages: Message[];
  inference: ChatRunInference;
  enabledSkills: string[];
  /** 该对话的模型绑定（REQ-29）；缺省时服务端回落全局默认。 */
  llmOverride?: ConversationLlmOverride | null;
  projectScope: ProjectAgentScope | null;
  visibleBrowser?: boolean;
  /**
   * 「立即发送」：先取消该 run，等它释放执行 lane，再启动本轮（REQ-179）。
   * 取消与等待都由服务端完成，前端不先 abort——否则本地以为结束了、
   * sidecar 还在收尾，两边对「是否 busy」的判断会错开。
   */
  replaceRunId?: string | null;
  t: TFunction;
}

export interface PendingChatRun {
  runId: string;
  conversationId: string;
  turnId: string;
}

interface ActiveChatRun {
  runId: string;
  conversationId: string;
  targetMessageId: string;
  controller: AbortController;
  port: number | null;
  stopped: boolean;
  lastSeq: number;
}

const TERMINAL_EVENTS = new Set(["done", "error", "cancelled"]);
const INTERRUPTED_STATUSES = new Set(["interrupted", "failed", "cancelled"]);
const PENDING_RUNS_KEY = "tlb:pending-chat-runs";
const STREAM_CHUNK_FLUSH_MS = 50;

const activeRuns = new Map<string, ActiveChatRun>();
let restoreInFlight = false;

function storage(): Storage | null {
  return typeof localStorage === "undefined" ? null : localStorage;
}

function readPendingRuns(): PendingChatRun[] {
  const store = storage();
  if (!store) return [];
  try {
    const raw = store.getItem(PENDING_RUNS_KEY);
    return raw ? (JSON.parse(raw) as PendingChatRun[]) : [];
  } catch {
    return [];
  }
}

function writePendingRun(ref: PendingChatRun): void {
  const store = storage();
  if (!store) return;
  const list = readPendingRuns().filter((item) => item.runId !== ref.runId);
  list.push(ref);
  store.setItem(PENDING_RUNS_KEY, JSON.stringify(list));
}

function clearPendingRun(runId: string): void {
  const store = storage();
  if (!store) return;
  const list = readPendingRuns().filter((item) => item.runId !== runId);
  store.setItem(PENDING_RUNS_KEY, JSON.stringify(list));
}

export function stopChatRun(runId: string): void {
  const run = activeRuns.get(runId);
  if (!run) return;
  run.stopped = true;
  stopRunSpeech(runId);
  stopVoice(run.conversationId);
  if (run.port != null) {
    void postSidecar(
      run.port,
      `/runs/${encodeURIComponent(runId)}/cancel`,
      {},
    ).catch(() => undefined);
  }
  run.controller.abort();
}

export function stopConversationRun(conversationId: string): boolean {
  const runId = useAgentStore.getState().activeRunByConversation[conversationId];
  if (!runId) return false;
  stopChatRun(runId);
  return true;
}

function patchTarget(
  conversationId: string,
  targetMessageId: string,
  updater: (message: Message) => Message,
): void {
  useAgentStore.getState().setMessages(conversationId, (prev) =>
    prev.map((message) =>
      message.messageId === targetMessageId ? updater(message) : message,
    ),
  );
}

function targetMessage(
  conversationId: string,
  targetMessageId: string,
): Message | undefined {
  return useAgentStore
    .getState()
    .conversationsById[conversationId]?.messages.find(
      (message) => message.messageId === targetMessageId,
    );
}

async function persistConversation(conversationId: string, t: TFunction): Promise<void> {
  await saveConv(
    conversationId,
    useAgentStore.getState().conversationsById[conversationId]?.messages ?? [],
    t("agent.new_conv"),
  );
}

function buildContextScope(scope: ProjectAgentScope | null) {
  if (!scope) return {};
  return {
    project_title: scope.projectTitle,
    workspace_path: scope.workspacePath ?? undefined,
    workspace_type: scope.workspaceType ?? undefined,
    chapter_title: scope.chapterTitle ?? undefined,
    material_ids: scope.materialIds,
    material_title: scope.materialTitle ?? undefined,
    context_ids: scope.contextIds,
    task_ids: scope.taskIds,
    task_title: scope.taskTitle ?? undefined,
  };
}

function appendNote(message: Message, note: string): Message {
  const text = `${message.content ? "\n\n" : ""}${note}`;
  return {
    ...patchMessageBlocks(message, applyToken(message.blocks, text)),
    streaming: false,
  };
}

/**
 * 结束一次助手回复的收口补丁：统一打上 streaming=false 与 completedAt。
 *
 * `completedAt` 记录「回复完成」的时间，气泡时间标签改用它显示；同一个 run 可能有
 * 多条收口路径（done 事件、停止、错误、finalizeRun 兜底），这里保证每条路径一致写入，
 * 且不会在已收口后被重复刷新。`appendNote`（停止提示）与 `patchMessageBlocks`
 * 都会保留 `...message`，所以对它们的结果再套一层即可覆盖到全部出口。
 */
function withCompletedAt(message: Message, at = Date.now()): Message {
  return { ...message, streaming: false, completedAt: message.completedAt ?? at };
}

async function applyRunEvent(
  conversationId: string,
  targetMessageId: string,
  runId: string,
  evt: SseEvent,
  t: TFunction,
): Promise<void> {
  const type = evt.type;

  // 运行时音效（REQ-AUDIO-1）：只对当前选中的会话发声，事件只改配器。
  notifyAgentAudio({
    type,
    conversationId,
    ok: evt.ok !== false,
    toolName: typeof evt.name === "string" ? evt.name : undefined,
  });

  if (type === "inference_config") {
    patchTarget(conversationId, targetMessageId, (last) => ({
      ...last,
      inference: evt as unknown as InferenceConfigEvent,
    }));
  } else if (type === "context_usage") {
    const rawCurrent = (evt.current as Record<string, unknown>) ?? {};
    const rawTotal = (evt.run_total as Record<string, unknown>) ?? {};
    const current: ContextUsage = {
      input_tokens: Number(rawCurrent.input_tokens ?? 0),
      output_tokens: typeof rawCurrent.output_tokens === "number" ? rawCurrent.output_tokens : null,
      total_tokens: typeof rawCurrent.total_tokens === "number" ? rawCurrent.total_tokens : null,
      source: rawCurrent.source === "exact" ? "exact" : "estimate",
      ...(typeof rawCurrent.percent === "number" ? { percent: rawCurrent.percent } : {}),
    };
    const runTotal: MessageContextUsage["runTotal"] = {
      input_tokens: Number(rawTotal.input_tokens ?? 0),
      output_tokens: Number(rawTotal.output_tokens ?? 0),
      total_tokens: Number(rawTotal.total_tokens ?? 0),
    };
    // 拆解是估算口径：exact 用量下它与 input_tokens 之和可能不同，两者不互相校平。
    const rawBreakdown = (evt.breakdown as Record<string, unknown> | undefined) ?? null;
    const breakdown: PromptBreakdown | undefined = rawBreakdown
      ? {
          system: Number(rawBreakdown.system ?? 0),
          tools: Number(rawBreakdown.tools ?? 0),
          ledger: Number(rawBreakdown.ledger ?? 0),
          current: Number(rawBreakdown.current ?? 0),
          history: Number(rawBreakdown.history ?? 0),
        }
      : undefined;
    patchTarget(conversationId, targetMessageId, (last) => ({
      ...last,
      contextUsage: {
        windowTokens: typeof evt.window_tokens === "number" ? evt.window_tokens : null,
        windowSource: typeof evt.window_source === "string"
          ? (evt.window_source as MessageContextUsage["windowSource"])
          : null,
        current,
        runTotal,
        breakdown,
      },
    }));
  } else if (type === "token") {
    patchTarget(conversationId, targetMessageId, (last) =>
      patchMessageBlocks(last, applyToken(last.blocks, evt.content as string)),
    );
  } else if (type === "thought") {
    patchTarget(conversationId, targetMessageId, (last) =>
      patchMessageBlocks(last, applyThought(last.blocks, String(evt.content ?? ""))),
    );
  } else if (type === "commentary") {
    patchTarget(conversationId, targetMessageId, (last) => patchMessageBlocks(last,
      [...(last.blocks ?? []), { type: "commentary", text: String(evt.content ?? ""),
        sourceSeq: typeof evt.seq === "number" ? evt.seq : undefined, expressionPending: evt.expression_pending === true }],
    ));
  } else if (type === "reflection") {
    const kind = String(evt.kind ?? "invariant");
    const text = String(evt.content ?? "");
    const labeled =
      kind === "task_review" && !text.includes("任务复盘") ? `任务复盘：${text}` : text;
    patchTarget(conversationId, targetMessageId, (last) =>
      patchMessageBlocks(last, applyReflection(last.blocks, labeled, kind)),
    );
  } else if (type.startsWith("deep_analysis_")) {
    patchTarget(conversationId, targetMessageId, (last) => ({
      ...last,
      deepAnalysis: applyDeepAnalysisEvent(last.deepAnalysis ?? [], evt),
    }));
  } else if (type === "world_grounding") {
    const facts = Array.isArray(evt.facts)
      ? (evt.facts as Array<Record<string, unknown>>).map((fact) => ({
          summary: String(fact.summary ?? ""),
          url: String(fact.url ?? ""),
          topic_id: String(fact.topic_id ?? ""),
        }))
      : [];
    patchTarget(conversationId, targetMessageId, (last) => ({
      ...last,
      worldGrounding: {
        offered: Boolean(evt.offered),
        silent: Boolean(evt.silent),
        facts,
      },
    }));
  } else if (type === "project_instructions_loaded") {
    const sources = Array.isArray(evt.sources)
      ? (evt.sources as Array<Record<string, unknown>>).map((source) => ({
          path: String(source.path ?? ""),
          bytes: Number(source.bytes ?? 0),
          truncated: Boolean(source.truncated),
        }))
      : [];
    patchTarget(conversationId, targetMessageId, (last) => ({
      ...last,
      projectInstructions: {
        repoRoot: String(evt.repoRoot ?? ""),
        cwd: String(evt.cwd ?? ""),
        truncated: Boolean(evt.truncated),
        warnings: Array.isArray(evt.warnings) ? evt.warnings.map((w) => String(w)) : [],
        sources,
      },
    }));
  } else if (type === "repo_status") {
    const vcs = (evt.vcs as Record<string, unknown>) ?? {};
    patchTarget(conversationId, targetMessageId, (last) => ({
      ...last,
      repoStatus: {
        repoRoot: String(evt.repoRoot ?? ""),
        vcs: {
          kind: String(vcs.kind ?? "none"),
          branch: String(vcs.branch ?? ""),
          head: String(vcs.head ?? ""),
          dirty: Number(vcs.dirty ?? 0),
          dirtyPaths: Array.isArray(vcs.dirtyPaths) ? vcs.dirtyPaths.map((p) => String(p)) : [],
        },
        manifests: Array.isArray(evt.manifests) ? evt.manifests.map((m) => String(m)) : [],
        candidateCommands: Array.isArray(evt.candidateCommands)
          ? (evt.candidateCommands as Array<Record<string, unknown>>).map((c) => ({
              kind: String(c.kind ?? ""),
              command: String(c.command ?? ""),
              source: String(c.source ?? ""),
            }))
          : [],
        warnings: Array.isArray(evt.warnings) ? evt.warnings.map((w) => String(w)) : [],
      },
    }));
  } else if (type === "project_binding_suggested") {
    const project = (evt.project as Record<string, unknown>) ?? {};
    const projectId = String(project.id ?? "");
    if (!projectId) return;
    patchTarget(conversationId, targetMessageId, (last) => ({
      ...last,
      projectBindingSuggestion: {
        projectId,
        title: String(project.title ?? t("agent.project_untitled")),
        kind: String(project.kind ?? "general"),
        goal: String(project.goal ?? ""),
        status: String(project.status ?? ""),
        stage: String(project.stage ?? ""),
        reason: String(evt.reason ?? ""),
      },
    }));
  } else if (type === "project_selection_required") {
    const projects = Array.isArray(evt.projects)
      ? (evt.projects as Array<Record<string, unknown>>)
        .map((project) => ({
          projectId: String(project.id ?? ""),
          title: String(project.title ?? t("agent.project_untitled")),
          kind: String(project.kind ?? "general"),
          goal: String(project.goal ?? ""),
          status: String(project.status ?? ""),
          stage: String(project.stage ?? ""),
        }))
        .filter((project) => project.projectId)
      : [];
    if (!projects.length) return;
    patchTarget(conversationId, targetMessageId, (last) => ({
      ...last,
      projectBindingSelection: {
        reason: String(evt.reason ?? t("agent.project_pick_first")),
        projects,
      },
    }));
  } else if (type === "tool_start") {
    patchTarget(conversationId, targetMessageId, (last) =>
      patchMessageBlocks(last, applyToolStart(last.blocks, {
        name: evt.name as string,
        callId: typeof evt.call_id === "string" ? evt.call_id : undefined,
        input: (evt.input as Record<string, unknown>) ?? {},
        mcpLabel: parseMcpLabel(evt.mcp_display),
        status: "running",
      })),
    );
  } else if (type === "tool_end") {
    const toolName = evt.name as string;
    const toolOutput = evt.output as string | undefined;
    const toolOk = evt.ok !== false;
    const toolDisplay = evt.display as ToolDisplay | undefined;
    const toolCallId = typeof evt.call_id === "string" ? evt.call_id : undefined;
    const toolEvidence = typeof evt.evidence === "string" ? evt.evidence : undefined;
    patchTarget(conversationId, targetMessageId, (last) =>
      patchMessageBlocks(
        last,
        applyToolEnd(last.blocks, toolName, toolOutput, toolOk, toolDisplay, toolCallId, toolEvidence),
      ),
    );
    if (PLAN_LIFECYCLE_TOOLS.has(toolName) && toolOutput) {
      const planId = parsePlanId(toolOutput);
      if (planId) {
        window.dispatchEvent(new CustomEvent("tlb:plan-updated", { detail: { planId } }));
        try {
          const snapshot = await loadAgentPlan(planId);
          patchTarget(conversationId, targetMessageId, (last) =>
            patchMessageBlocks(last, appendPlanSnapshot(last.blocks, planId, snapshot)),
          );
        } catch {
        }
      }
    }
    if (ANALYSIS_OUTLINE_TOOLS.has(toolName) && toolOutput) {
      const outline = parseAnalysisOutline(toolOutput);
      if (outline) {
        patchTarget(conversationId, targetMessageId, (last) =>
          patchMessageBlocks(last, appendAnalysisOutlineSnapshot(last.blocks, outline)),
        );
      }
    }
    if (toolName === ANALYSIS_CHECKPOINT_TOOL && toolOutput) {
      const snapshot = parseAnalysisCheckpoint(toolOutput);
      if (snapshot) {
        patchTarget(conversationId, targetMessageId, (last) =>
          patchMessageBlocks(last, appendAnalysisSnapshot(last.blocks, snapshot)),
        );
      }
    }
    if (toolName === RENDER_UI_TOOL && toolOutput) {
      const surface = parseUiSurface(toolOutput);
      if (surface) {
        patchTarget(conversationId, targetMessageId, (last) =>
          patchMessageBlocks(last, appendUiSurfaceSnapshot(last.blocks, surface)),
        );
      }
    }
  } else if (type === "queued") {
    useAgentStore.getState().updateRun(runId, { status: "queued" });
  } else if (type === "running") {
    useAgentStore.getState().updateRun(runId, { status: "running" });
  } else if (type === "evolution_state") {
    const phase = String(evt.phase ?? "");
    const active = evt.active === true;
    const validPhase = phase === "modifying" || phase === "validating" || phase === "promoting";
    useAgentStore.getState().updateRun(runId, {
      evolution: active && validPhase
        ? { phase, detail: String(evt.detail ?? "") }
        : undefined,
    });
  } else if (type === "auth_required") {
    useAgentStore.getState().pushPendingAuth(runId, {
      requestId: evt.request_id as string,
      name: evt.name as string,
      detail: evt.detail as string,
      mcp: parseMcpApproval(evt.mcp),
    });
    useAgentStore.getState().updateRun(runId, { status: "awaiting_auth" });
  } else if (type === "skills_preloaded") {
    useAgentStore
      .getState()
      .setLoadedSkills(conversationId, (evt.skills as { id: string; name: string }[]) ?? []);
  } else if (type === "skill_loaded") {
    useAgentStore.getState().addLoadedSkill(conversationId, {
      id: evt.skill_id as string,
      name: evt.skill_name as string,
    });
  } else if (type === "tool_packs_loaded") {
    useAgentStore
      .getState()
      .mergeLoadedPacks(conversationId, (evt.packs as { id: string; name: string }[]) ?? []);
  } else if (type === "history_compressed") {
    await markConvCompressed(conversationId);
  } else if (type === "done") {
    patchTarget(conversationId, targetMessageId, (last) => withCompletedAt(last));
    await persistConversation(conversationId, t);
    window.dispatchEvent(new CustomEvent("tlb:notes-changed"));
  } else if (type === "cancelled") {
    patchTarget(conversationId, targetMessageId, (last) => withCompletedAt(appendNote(last, "_已停止执行。_")));
    await persistConversation(conversationId, t);
  } else if (type === "error") {
    patchTarget(conversationId, targetMessageId, (last) => withCompletedAt({
      ...last,
      content: `⚠️ ${(evt.message as string) ?? t("errors.unknown")}`,
    }));
    await persistConversation(conversationId, t);
  }
}

async function finalizeRun(
  conversationId: string,
  targetMessageId: string,
  runId: string,
  t: TFunction,
  wasStopped: boolean,
): Promise<void> {
  // 运行时音效（REQ-AUDIO-1）：这是所有结束路径的唯一出口。
  // 手动停止（abort）与流异常都不会产生 done / cancelled 事件，
  // 只依赖 SSE 事件的话音乐就会一直响。
  notifyAgentAudio({ type: "stopped", conversationId });

  const current = targetMessage(conversationId, targetMessageId);
  if (current?.streaming) {
    patchTarget(conversationId, targetMessageId, (message) => withCompletedAt(
      wasStopped ? appendNote(message, "_已停止执行。_") : message,
    ));
    await persistConversation(conversationId, t);
  }
  useAgentStore.getState().finishRun(runId);
  activeRuns.delete(runId);
  clearPendingRun(runId);
  setUiLogContext({ run_id: undefined });
}

async function consumeRunStream(args: {
  runId: string;
  conversationId: string;
  targetMessageId: string;
  response: Response;
  voiceLive?: boolean;
  t: TFunction;
}): Promise<void> {
  const { runId, conversationId, targetMessageId, response, t } = args;
  const run = activeRuns.get(runId);
  let bufferedType: "token" | "thought" | null = null;
  let bufferedContent = "";
  let flushTimer: ReturnType<typeof setTimeout> | null = null;

  const flushBufferedChunks = async () => {
    if (flushTimer != null) {
      clearTimeout(flushTimer);
      flushTimer = null;
    }
    if (!bufferedType || !bufferedContent) return;
    const evt: SseEvent = { type: bufferedType, content: bufferedContent };
    bufferedType = null;
    bufferedContent = "";
    await applyRunEvent(conversationId, targetMessageId, runId, evt, t);
  };

  const bufferStreamChunk = async (evt: SseEvent) => {
    const type = evt.type as "token" | "thought";
    const content = String(evt.content ?? "");
    if (!content) return;
    if (bufferedType && bufferedType !== type) {
      await flushBufferedChunks();
    }
    bufferedType = type;
    bufferedContent += content;
    if (flushTimer == null) {
      flushTimer = setTimeout(() => {
        void flushBufferedChunks();
      }, STREAM_CHUNK_FLUSH_MS);
    }
  };

  try {
    for await (const evt of parseSse(response)) {
      const seq = Number(evt.seq);
      const hasSeq = Number.isFinite(seq) && seq > 0;
      if (hasSeq && run) {
        if (seq <= run.lastSeq) {
          if (TERMINAL_EVENTS.has(evt.type)) break;
          continue;
        }
        run.lastSeq = seq;
      }
      if (evt.type === "token" || evt.type === "thought") {
        await bufferStreamChunk(evt);
        continue;
      }
      await flushBufferedChunks();
      await applyRunEvent(conversationId, targetMessageId, runId, evt, t);
      if (args.voiceLive && hasSeq && evt.type === "commentary" && typeof evt.created_at_ms === "number") {
        void narrateRun(runId, conversationId, seq, "commentary", evt.created_at_ms);
      }
      if (args.voiceLive && hasSeq && (evt.type === "done" || evt.type === "error" || evt.type === "auth_required")) {
        void narrateRun(runId, conversationId, seq, evt.type);
      }
      if (evt.type === "cancelled") stopVoice(conversationId);
      if (TERMINAL_EVENTS.has(evt.type)) break;
    }
  } catch (e) {
    await flushBufferedChunks();
    if (!activeRuns.get(runId)?.stopped) {
      patchTarget(conversationId, targetMessageId, (last) => withCompletedAt({
        ...last,
        content: `⚠️ ${t("agent.err_chat_failed", { error: String(e) })}`,
      }));
      await persistConversation(conversationId, t);
    }
  } finally {
    await flushBufferedChunks();
    await finalizeRun(conversationId, targetMessageId, runId, t, activeRuns.get(runId)?.stopped ?? false);
  }
}

export interface PreparedChatRun {
  runId: string;
  conversationId: string;
  targetMessageId: string;
  turnId: string;
  /** 已确认可达的 sidecar 端口：受理之后才消费，端口不会再变。 */
  port: number;
  /** `/chat` 返回的 SSE 响应。拿到它就等于「服务端已受理」。 */
  response: Response;
}

/**
 * 第一阶段：把消息交出去，拿到受理。
 *
 * 返回 null 表示**没有发出去**——sidecar 没起来、连不上、或被服务端拒收。
 * 这种情况下占位消息已经写成错误并收尾，调用方不需要再做清理。
 *
 * 为什么要单独暴露这一阶段：应用内动作只需要「发出去了」这个事实。
 * 让它 await 到终态就会和本轮对话互相等待——工具在等新回复，
 * 新回复要等这一轮结束，而这一轮正卡在工具上。
 */
export async function prepareChatRun(args: StartChatRunArgs): Promise<PreparedChatRun | null> {
  const {
    conversationId,
    userMessage,
    historyMessages,
    inference,
    enabledSkills,
    projectScope,
    visibleBrowser,
    replaceRunId,
    llmOverride,
    t,
  } = args;
  const store = useAgentStore.getState();
  const runId = crypto.randomUUID();
  const turnId = userMessage.turnId ?? newMessageId();
  const targetMessageId = newMessageId();
  const run: ActiveChatRun = {
    runId,
    conversationId,
    targetMessageId,
    controller: new AbortController(),
    port: null,
    stopped: false,
    lastSeq: 0,
  };
  activeRuns.set(runId, run);
  writePendingRun({ runId, conversationId, turnId });
  setUiLogContext({ run_id: runId, conversation_id: conversationId, session_id: conversationId });

  store.setMessages(conversationId, [
    ...historyMessages,
    {
      role: "assistant",
      messageId: targetMessageId,
      turnId,
      runId,
      content: "",
      thought: "",
      toolCalls: [],
      blocks: [],
      streaming: true,
      createdAt: Date.now(),
    },
  ]);
  store.setLoadedSkills(conversationId, []);
  store.setLoadedPacks(conversationId, []);
  store.startRun({ runId, conversationId, targetMessageId, status: "running" });

  const appendError = async (message: string) => {
    patchTarget(conversationId, targetMessageId, (current) => withCompletedAt({
      ...current,
      content: `⚠️ ${message}`,
    }));
    await persistConversation(conversationId, t);
    useAgentStore.getState().finishRun(runId);
    activeRuns.delete(runId);
    clearPendingRun(runId);
  };

  let port: number;
  try {
    port = await resolveSidecarPort();
  } catch (e) {
    const message =
      e instanceof SidecarNotReadyError && e.reason === "no_port"
        ? t("agent.err_no_port")
        : t("agent.err_not_started");
    await appendError(message);
    return null;
  }
  run.port = port;
  store.updateRun(runId, { port });

  const userCount = historyMessages.filter((m) => m.role === "user").length;
  if (userCount <= 1) {
    await persistConversation(conversationId, t);
  }

  let response: Response;
  try {
    response = await postSidecar(
      port,
      replaceRunId
        ? `/chat/runs/${encodeURIComponent(replaceRunId)}/replace`
        : "/chat",
      {
        messages: toSidecarChatHistory(historyMessages),
        session_id: conversationId,
        run_id: runId,
        turn_id: turnId,
        inference: {
          reasoning_effort: inference.reasoning_effort,
          max_output_tokens: inference.max_output_tokens,
          temperature: inference.temperature,
          context_window_tokens: inference.context_window_tokens ?? null,
        },
        llm_override: llmOverride ?? null,
        enabled_skills: enabledSkills,
        project_id: projectScope?.projectId ?? null,
        chapter_id: projectScope?.chapterId ?? null,
        context_scope: buildContextScope(projectScope),
        visible_browser: Boolean(visibleBrowser),
      },
      { signal: run.controller.signal },
    );
  } catch (e) {
    if (!run.stopped) {
      await appendError(t("agent.err_connect", { error: String(e) }));
      return null;
    }
    await finalizeRun(conversationId, targetMessageId, runId, t, true);
    return null;
  }

  return { runId, conversationId, targetMessageId, turnId, port, response };
}

/** 第二阶段：消费事件流直到终态。受理之后调用，调用方不 await 即可后台推进。 */
export async function consumePreparedChatRun(
  prepared: PreparedChatRun,
  t: TFunction,
): Promise<void> {
  await consumeRunStream({
    runId: prepared.runId,
    conversationId: prepared.conversationId,
    targetMessageId: prepared.targetMessageId,
    response: prepared.response,
    t,
    voiceLive: true,
  });
}

/**
 * 提交一条用户消息并等它跑完——UI 一直以来的用法，行为保持不变。
 *
 * 需要「只提交不等待」的调用方（应用内动作）用 prepareChatRun，
 * 不要在这里加超时来假装受理：那只是把 deadlock 变成「超时后重复发送」。
 */
export async function startChatRun(args: StartChatRunArgs): Promise<void> {
  const prepared = await prepareChatRun(args);
  if (!prepared) return;
  await consumePreparedChatRun(prepared, args.t);
}

async function ensureConversationMessages(conversationId: string): Promise<Message[]> {
  const state = useAgentStore.getState();
  const existing = state.conversationsById[conversationId];
  if (existing) return existing.messages;
  const loaded = await loadConvMessages(conversationId);
  useAgentStore.getState().ensureConversation(conversationId, loaded);
  return loaded;
}

async function fetchRunRecord(port: number, runId: string): Promise<{ status: string } | null> {
  try {
    return await requestSidecarJson<{ status: string }>(
      port,
      `/chat/runs/${encodeURIComponent(runId)}`,
    );
  } catch {
    return null;
  }
}

export async function reconnectChatRun(ref: PendingChatRun, t: TFunction): Promise<void> {
  if (activeRuns.has(ref.runId)) return;
  let port: number;
  try {
    port = await resolveSidecarPort();
  } catch {
    clearPendingRun(ref.runId);
    return;
  }
  const messages = await ensureConversationMessages(ref.conversationId);
  const existing = messages.find(
    (message) => message.runId === ref.runId && message.role === "assistant",
  );
  let targetMessageId = existing?.messageId;
  if (!existing) {
    targetMessageId = newMessageId();
    useAgentStore.getState().setMessages(ref.conversationId, [
      ...messages,
      {
        role: "assistant",
        messageId: targetMessageId,
        turnId: ref.turnId,
        runId: ref.runId,
        content: "",
        thought: "",
        toolCalls: [],
        blocks: [],
        streaming: true,
        createdAt: Date.now(),
      },
    ]);
  } else {
    patchTarget(ref.conversationId, targetMessageId as string, (message) => ({
      ...message,
      content: "",
      thought: "",
      toolCalls: [],
      blocks: [],
      streaming: true,
    }));
  }
  if (!targetMessageId) return;

  activeRuns.set(ref.runId, {
    runId: ref.runId,
    conversationId: ref.conversationId,
    targetMessageId,
    controller: new AbortController(),
    port,
    stopped: false,
    lastSeq: 0,
  });
  useAgentStore.getState().startRun({
    runId: ref.runId,
    conversationId: ref.conversationId,
    targetMessageId,
    status: "running",
    port,
  });

  let response: Response;
  try {
    response = await fetch(
      sidecarUrl(port, `/chat/runs/${encodeURIComponent(ref.runId)}/events?after_seq=0`),
    );
  } catch {
    clearPendingRun(ref.runId);
    useAgentStore.getState().finishRun(ref.runId);
    activeRuns.delete(ref.runId);
    return;
  }

  await consumeRunStream({
    runId: ref.runId,
    conversationId: ref.conversationId,
    targetMessageId,
    response,
    t,
  });

  const record = await fetchRunRecord(port, ref.runId);
  if (record && INTERRUPTED_STATUSES.has(record.status)) {
    patchTarget(ref.conversationId, targetMessageId, (message) =>
      appendNote(message, `_运行已中断（${record.status}）。_`),
    );
    await persistConversation(ref.conversationId, t);
  }
}

export async function restoreChatRuns(t: TFunction): Promise<void> {
  if (restoreInFlight) return;
  const refs = readPendingRuns();
  if (refs.length === 0) return;
  let port: number;
  restoreInFlight = true;
  try {
    try {
      port = await resolveSidecarPort();
    } catch {
      return;
    }
    for (const ref of refs) {
      if (activeRuns.has(ref.runId)) continue;
      const record = await fetchRunRecord(port, ref.runId);
      if (!record) {
        clearPendingRun(ref.runId);
        continue;
      }
      await reconnectChatRun(ref, t);
    }
  } finally {
    restoreInFlight = false;
  }
}

function parseMcpApproval(raw: unknown): AuthRequest["mcp"] {
  if (!raw || typeof raw !== "object") return undefined;
  const m = raw as Record<string, unknown>;
  const tier = m.tier === "read" || m.tier === "write" || m.tier === "external" ? m.tier : "external";
  return {
    tier,
    serverName: String(m.server_name ?? ""),
    tool: String(m.tool ?? ""),
    allowSession: m.allow_session === true,
    allowAlways: m.allow_always === true,
  };
}

/** MCP 工具的人类可读标签（后端事件字段 `mcp_display`）；缺失或非法时返回 undefined。 */
function parseMcpLabel(raw: unknown): { server: string; title: string } | undefined {
  return parseToolLabel(raw);
}