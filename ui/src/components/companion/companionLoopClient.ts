/**
 * 伙伴自循环的轻量 SSE 客户端（设计文档 7.2 / 8）。
 *
 * 不复用 chatRunClient（它深度耦合 agentStore 与消息气泡渲染），而是复用底层
 * 原语 parseSse / postSidecar / requestSidecarJson，自带 seq 去重与刷新重连，
 * 把领域事件按 seq 有序交给轨迹视图渲染。
 */

import {
  parseSse,
  postSidecar,
  requestSidecarJson,
  resolveSidecarPort,
  type SseEvent,
} from "../../lib/sidecar";

export interface CompanionLoopEvent extends SseEvent {
  seq?: number;
}

export type LoopEventSink = (event: CompanionLoopEvent) => void;

export interface StartLoopArgs {
  sessionId: string;
  projectId?: string | null;
  messages: Array<{ role: string; content: string }>;
  contextScope?: Record<string, unknown>;
}

export interface LoopRunHandle {
  runId: string;
  abort: () => void;
}

const TERMINAL_TYPES = new Set([
  "companion_loop_stopped",
  "desire_satisfied",
  "companion_loop_error",
]);

/** 启动自循环：POST /companion/loop/start，返回 run_id。 */
export async function startCompanionLoop(args: StartLoopArgs): Promise<string> {
  const port = await resolveSidecarPort();
  const result = await requestSidecarJson<{ status: string; run_id: string }>(
    port,
    "/companion/loop/start",
    {
      method: "POST",
      body: {
        sessionId: args.sessionId,
        projectId: args.projectId ?? null,
        messages: args.messages,
        context_scope: args.contextScope ?? {},
      },
    },
  );
  return result.run_id;
}

export async function pauseCompanionLoop(runId: string): Promise<void> {
  const port = await resolveSidecarPort();
  await requestSidecarJson(port, `/companion/loop/${encodeURIComponent(runId)}/pause`, {
    method: "POST",
  });
}

export async function resumeCompanionLoop(runId: string): Promise<void> {
  const port = await resolveSidecarPort();
  await requestSidecarJson(port, `/companion/loop/${encodeURIComponent(runId)}/resume`, {
    method: "POST",
  });
}

export async function stopCompanionLoop(runId: string): Promise<void> {
  const port = await resolveSidecarPort();
  await requestSidecarJson(port, `/companion/loop/${encodeURIComponent(runId)}/stop`, {
    method: "POST",
  });
}

/**
 * 订阅一个 run 的事件流（after_seq 起），按 seq 去重后回调。
 *
 * - seq 单调去重：重复或回退的事件被丢弃，保证刷新重连不重复渲染；
 * - 收到终态事件后自动结束订阅；
 * - 断线由调用方按需重新调用本函数（传回 lastSeq）即可无缝续读。
 */
export async function subscribeCompanionLoop(
  runId: string,
  afterSeq: number,
  onEvent: LoopEventSink,
  signal?: AbortSignal,
): Promise<number> {
  const port = await resolveSidecarPort();
  const response = await fetch(
    `http://localhost:${port}/chat/runs/${encodeURIComponent(runId)}/events?after_seq=${afterSeq}`,
    { headers: { Accept: "text/event-stream" }, signal },
  );
  if (!response.ok || !response.body) {
    throw new Error(`loop stream failed: ${response.status}`);
  }

  let lastSeq = afterSeq;
  for await (const evt of parseSse(response)) {
    const seq = Number(evt.seq);
    const hasSeq = Number.isFinite(seq) && seq > 0;
    if (hasSeq) {
      if (seq <= lastSeq) continue; // 去重
      lastSeq = seq;
    }
    onEvent(evt as CompanionLoopEvent);
    if (TERMINAL_TYPES.has(evt.type)) break;
  }
  return lastSeq;
}

/** 便捷入口：启动并订阅，返回 run_id 与停止句柄。 */
export async function runCompanionLoop(
  args: StartLoopArgs,
  onEvent: LoopEventSink,
): Promise<LoopRunHandle> {
  const runId = await startCompanionLoop(args);
  const controller = new AbortController();
  void subscribeCompanionLoop(runId, 0, onEvent, controller.signal).catch(() => undefined);
  return {
    runId,
    abort: () => controller.abort(),
  };
}

export { postSidecar };

// ── 内在智能体 A/B 双智能体循环 ───────────────────────────────────────────────

const INNER_TERMINAL_TYPES = new Set([
  "inner_b_terminated",
  "inner_ab_loop_stopped",
  "inner_ab_loop_error",
]);

/** 启动 A/B 循环：POST /companion/inner-loop/start，返回 B/A 两条 run 的会话标识。 */
export async function startInnerLoop(args: {
  sessionId: string;
  goal: string;
  projectId?: string | null;
  contextScope?: Record<string, unknown>;
}): Promise<{ runId: string; bSessionId: string; aSessionId: string }> {
  const port = await resolveSidecarPort();
  const result = await requestSidecarJson<{
    status: string;
    run_id: string;
    b_session_id: string;
    a_session_id: string;
  }>(port, "/companion/inner-loop/start", {
    method: "POST",
    body: {
      sessionId: args.sessionId,
      goal: args.goal,
      projectId: args.projectId ?? null,
      context_scope: args.contextScope ?? {},
    },
  });
  return { runId: result.run_id, bSessionId: result.b_session_id, aSessionId: result.a_session_id };
}

/** 历史 A/B 循环 run 的摘要（供「自驱轨迹」页左侧列表回看）。 */
export interface InnerRunSummary {
  run_id: string;
  conversation_id: string;
  status: string;
  created_at: number;
  finished_at?: number | null;
  last_event_seq: number;
  goal: string;
}

/**
 * 列出 A/B 自驱循环的历史 run（含已完成/已取消的终态），供回看与续跑。
 *
 * 与「活动 run」互补：这里专供自驱轨迹页把过去跑过的循环重新显示出来。
 */
export async function listInnerRuns(args?: {
  conversationId?: string | null;
  limit?: number;
  offset?: number;
}): Promise<InnerRunSummary[]> {
  const port = await resolveSidecarPort();
  const params = new URLSearchParams();
  if (args?.conversationId) params.set("conversation_id", args.conversationId);
  params.set("limit", String(args?.limit ?? 50));
  params.set("offset", String(args?.offset ?? 0));
  const result = await requestSidecarJson<{ runs: InnerRunSummary[] }>(
    port,
    `/chat/inner-runs?${params.toString()}`,
  );
  return result.runs ?? [];
}

export async function pauseInnerLoop(runId: string): Promise<void> {
  const port = await resolveSidecarPort();
  await requestSidecarJson(port, `/companion/inner-loop/${encodeURIComponent(runId)}/pause`, {
    method: "POST",
  });
}

export async function resumeInnerLoop(runId: string): Promise<void> {
  const port = await resolveSidecarPort();
  await requestSidecarJson(port, `/companion/inner-loop/${encodeURIComponent(runId)}/resume`, {
    method: "POST",
  });
}

/**
 * 从一次已结束的 A/B 循环继续：新建 run，且新 run 的 B 会先读父 run 进度。
 *
 * 与 resume 的区别：resume 只对「暂停中且进程内 handle 仍存活」的循环有效；
 * continue 面向任意终态历史 run，由服务端聚合父 run 摘要注入新 run。
 */
export async function continueInnerLoop(parentRunId: string): Promise<{
  runId: string;
  parentRunId: string;
  bSessionId: string;
  aSessionId: string;
}> {
  const port = await resolveSidecarPort();
  const result = await requestSidecarJson<{
    run_id: string;
    parent_run_id: string;
    b_session_id: string;
    a_session_id: string;
  }>(port, `/companion/inner-loop/${encodeURIComponent(parentRunId)}/continue`, {
    method: "POST",
  });
  return {
    runId: result.run_id,
    parentRunId: result.parent_run_id,
    bSessionId: result.b_session_id,
    aSessionId: result.a_session_id,
  };
}

export async function stopInnerLoop(runId: string): Promise<void> {
  const port = await resolveSidecarPort();
  await requestSidecarJson(port, `/companion/inner-loop/${encodeURIComponent(runId)}/stop`, {
    method: "POST",
  });
}

/**
 * 订阅 A/B 循环的事件流，按 seq 去重后回调（复用 subscribeCompanionLoop 的原语与语义）。
 */
export async function subscribeInnerLoop(
  runId: string,
  afterSeq: number,
  onEvent: LoopEventSink,
  signal?: AbortSignal,
): Promise<number> {
  const port = await resolveSidecarPort();
  const response = await fetch(
    `http://localhost:${port}/chat/runs/${encodeURIComponent(runId)}/events?after_seq=${afterSeq}`,
    { headers: { Accept: "text/event-stream" }, signal },
  );
  if (!response.ok || !response.body) {
    throw new Error(`inner loop stream failed: ${response.status}`);
  }
  let lastSeq = afterSeq;
  for await (const evt of parseSse(response)) {
    const seq = Number(evt.seq);
    const hasSeq = Number.isFinite(seq) && seq > 0;
    if (hasSeq) {
      if (seq <= lastSeq) continue;
      lastSeq = seq;
    }
    onEvent(evt as CompanionLoopEvent);
    if (INNER_TERMINAL_TYPES.has(evt.type)) break;
  }
  return lastSeq;
}
