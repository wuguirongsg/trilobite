import { loadAgentPlan } from "../../lib/agentPlans";
import type { TFunction } from "../../i18n";
import {
  parseSse,
  postSidecar,
  resolveSidecarPort,
  SidecarNotReadyError,
  type InferenceConfigEvent,
  type SseEvent,
} from "../../lib/sidecar";
import { useAgentStore } from "../../stores/agentStore";
import type { ProjectAgentScope } from "../../stores/projectAgentStore";
import { markConvCompressed, saveConv, toSidecarChatHistory } from "./convStorage";
import { applyDeepAnalysisEvent } from "./deepAnalysis";
import { newMessageId } from "./messageIdentity";
import {
  appendPlanSnapshot,
  applyReflection,
  applyThought,
  applyToken,
  applyToolEnd,
  applyToolStart,
  parsePlanId,
  patchMessageBlocks,
  PLAN_LIFECYCLE_TOOLS,
} from "./streamBlocks";
import type { Message } from "./types";

export interface ChatRunInference {
  reasoning_effort: string;
  max_output_tokens: number | null;
  temperature: number | null;
}

export interface StartChatRunArgs {
  conversationId: string;
  userMessage: Message;
  historyMessages: Message[];
  inference: ChatRunInference;
  enabledSkills: string[];
  projectScope: ProjectAgentScope | null;
  t: TFunction;
}

interface ActiveChatRun {
  runId: string;
  conversationId: string;
  targetMessageId: string;
  controller: AbortController;
  port: number | null;
  stopped: boolean;
}

const activeRuns = new Map<string, ActiveChatRun>();

export function stopChatRun(runId: string): void {
  const run = activeRuns.get(runId);
  if (!run) return;
  run.stopped = true;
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

export async function startChatRun(args: StartChatRunArgs): Promise<void> {
  const {
    conversationId,
    userMessage,
    historyMessages,
    inference,
    enabledSkills,
    projectScope,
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
  };
  activeRuns.set(runId, run);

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

  const persist = () =>
    saveConv(
      conversationId,
      useAgentStore.getState().conversationsById[conversationId]?.messages ?? [],
      t("agent.new_conv"),
    );

  const appendError = async (message: string) => {
    patchTarget(conversationId, targetMessageId, (current) => ({
      ...current,
      content: `⚠️ ${message}`,
      streaming: false,
    }));
    await persist();
  };

  const finalize = async () => {
    const current = targetMessage(conversationId, targetMessageId);
    if (current?.streaming) {
      const stopped = run.stopped;
      patchTarget(conversationId, targetMessageId, (message) => {
        if (stopped) {
          const note = `${message.content ? "\n\n" : ""}_已停止执行。_`;
          return {
            ...patchMessageBlocks(message, applyToken(message.blocks, note)),
            streaming: false,
          };
        }
        return { ...message, streaming: false };
      });
      await persist();
    }
    useAgentStore.getState().finishRun(runId);
    activeRuns.delete(runId);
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
    useAgentStore.getState().finishRun(runId);
    activeRuns.delete(runId);
    return;
  }
  run.port = port;
  store.updateRun(runId, { port });

  const userCount = historyMessages.filter((m) => m.role === "user").length;
  if (userCount <= 1) {
    await persist();
  }

  let response: Response;
  try {
    response = await postSidecar(
      port,
      "/chat",
      {
        messages: toSidecarChatHistory(historyMessages),
        session_id: conversationId,
        run_id: runId,
        turn_id: turnId,
        inference: {
          reasoning_effort: inference.reasoning_effort,
          max_output_tokens: inference.max_output_tokens,
          temperature: inference.temperature,
        },
        enabled_skills: enabledSkills,
        project_id: projectScope?.projectId ?? null,
        chapter_id: projectScope?.chapterId ?? null,
        context_scope: buildContextScope(projectScope),
      },
      { signal: run.controller.signal },
    );
  } catch (e) {
    if (!run.stopped) {
      await appendError(t("agent.err_connect", { error: String(e) }));
      useAgentStore.getState().finishRun(runId);
      activeRuns.delete(runId);
      return;
    }
    await finalize();
    return;
  }

  const handleEvent = async (evt: SseEvent) => {
    const type = evt.type;
    if (type === "inference_config") {
      patchTarget(conversationId, targetMessageId, (last) => ({
        ...last,
        inference: evt as unknown as InferenceConfigEvent,
      }));
    } else if (type === "token") {
      patchTarget(conversationId, targetMessageId, (last) =>
        patchMessageBlocks(last, applyToken(last.blocks, evt.content as string)),
      );
    } else if (type === "thought") {
      patchTarget(conversationId, targetMessageId, (last) =>
        patchMessageBlocks(last, applyThought(last.blocks, String(evt.content ?? ""))),
      );
    } else if (type === "reflection") {
      const kind = String(evt.kind ?? "invariant");
      const text = String(evt.content ?? "");
      const labeled =
        kind === "task_review" && !text.includes("任务复盘")
          ? `任务复盘：${text}`
          : text;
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
    } else if (type === "tool_start") {
      patchTarget(conversationId, targetMessageId, (last) =>
        patchMessageBlocks(last, applyToolStart(last.blocks, {
          name: evt.name as string,
          input: (evt.input as Record<string, unknown>) ?? {},
          status: "running",
        })),
      );
    } else if (type === "tool_end") {
      const toolName = evt.name as string;
      const toolOutput = evt.output as string | undefined;
      patchTarget(conversationId, targetMessageId, (last) =>
        patchMessageBlocks(last, applyToolEnd(last.blocks, toolName, toolOutput)),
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
    } else if (type === "queued") {
      useAgentStore.getState().updateRun(runId, { status: "queued" });
    } else if (type === "running") {
      useAgentStore.getState().updateRun(runId, { status: "running" });
    } else if (type === "auth_required") {
      useAgentStore.getState().pushPendingAuth(runId, {
        requestId: evt.request_id as string,
        name: evt.name as string,
        detail: evt.detail as string,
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
      patchTarget(conversationId, targetMessageId, (last) => ({ ...last, streaming: false }));
      await persist();
      window.dispatchEvent(new CustomEvent("tlb:notes-changed"));
    } else if (type === "error") {
      await appendError((evt.message as string) ?? t("errors.unknown"));
    }
  };

  try {
    for await (const evt of parseSse(response)) {
      await handleEvent(evt);
    }
  } catch (e) {
    if (!run.stopped) {
      await appendError(t("agent.err_chat_failed", { error: String(e) }));
    }
  } finally {
    await finalize();
  }
}
