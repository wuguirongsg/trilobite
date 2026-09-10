import { parseSse, postSidecar, requestSidecarJson, resolveSidecarPort, type SseEvent } from "./sidecar";

export type PlanMode = "research" | "plan" | "write" | "review" | "mixed";
export type PlanStatus = "draft" | "ready" | "running" | "paused" | "completed" | "cancelled" | "failed";
export type PlanStepStatus = "pending" | "in_progress" | "waiting_review" | "completed" | "blocked" | "cancelled";

export interface PlanStep {
  id: string;
  index: number;
  title: string;
  description: string;
  status: PlanStepStatus;
  artifact_refs: string[];
  created_at: number;
  updated_at: number;
}

export interface PlanArtifact {
  id: string;
  kind: "outline" | "draft" | "review" | "research" | "note_patch" | "task_update";
  title: string;
  content: Record<string, unknown>;
  created_at: number;
}

export interface PlanRun {
  id: string;
  title: string;
  goal: string;
  rationale: string;
  mode: PlanMode;
  status: PlanStatus;
  project_id?: string | null;
  chapter_id?: string | null;
  conversation_id?: string | null;
  context_scope: Record<string, unknown>;
  steps: PlanStep[];
  artifacts: PlanArtifact[];
  created_at: number;
  updated_at: number;
}

export type PlanListItem = Omit<PlanRun, "context_scope" | "steps" | "artifacts">;

export interface CreatePlanInput {
  goal: string;
  mode?: PlanMode;
  title?: string;
  project_id?: string;
  chapter_id?: string;
  context_scope?: Record<string, unknown>;
}

// sidecar 已下线 POST /plans/create/run/patch 这条 HTTP 执行通道；Task 6 重写 PlanCard 后会删除此函数。
export async function createAgentPlan(input: CreatePlanInput): Promise<PlanRun> {
  const port = await resolveSidecarPort();
  return requestSidecarJson<PlanRun>(port, "/plans", { method: "POST", body: input });
}

export async function listAgentPlans(): Promise<PlanListItem[]> {
  const port = await resolveSidecarPort();
  return requestSidecarJson<PlanListItem[]>(port, "/plans");
}

export async function loadAgentPlan(planId: string): Promise<PlanRun> {
  const port = await resolveSidecarPort();
  return requestSidecarJson<PlanRun>(port, `/plans/${planId}`);
}

// sidecar 已下线 POST /plans/create/run/patch 这条 HTTP 执行通道；Task 6 重写 PlanCard 后会删除此函数。
export async function updateAgentPlanStepStatus(
  planId: string,
  stepId: string,
  status: PlanStepStatus,
): Promise<PlanRun> {
  const port = await resolveSidecarPort();
  return requestSidecarJson<PlanRun>(port, `/plans/${planId}/steps/${stepId}`, {
    method: "PATCH",
    body: { status },
  });
}

export async function cancelAgentPlan(planId: string): Promise<PlanRun> {
  const port = await resolveSidecarPort();
  return requestSidecarJson<PlanRun>(port, `/plans/${planId}/cancel`, { method: "POST" });
}

/** Cancel the active server task. Plan/step persistence is handled by the caller. */
export async function cancelAgentRun(runId: string): Promise<void> {
  const port = await resolveSidecarPort();
  await requestSidecarJson<{ cancelled: boolean }>(port, `/runs/${encodeURIComponent(runId)}/cancel`, {
    method: "POST",
  });
}

// sidecar 已下线 POST /plans/create/run/patch 这条 HTTP 执行通道；Task 6 重写 PlanCard 后会删除此函数。
export async function runAgentPlanStep(
  planId: string,
  stepId: string,
  instruction: string,
  onEvent: (event: SseEvent) => void | Promise<void>,
  runId = crypto.randomUUID(),
  signal?: AbortSignal,
): Promise<void> {
  const port = await resolveSidecarPort();
  const response = await postSidecar(port, `/plans/${planId}/steps/${stepId}/run`, { instruction, run_id: runId }, { signal });
  if (!response.ok) {
    throw new Error(`${response.status} ${response.statusText}`);
  }
  for await (const event of parseSse(response)) {
    await onEvent(event);
  }
}

/** LangGraph 单会话执行整个计划的所有待办步骤。 */
// sidecar 已下线 POST /plans/create/run/patch 这条 HTTP 执行通道；Task 6 重写 PlanCard 后会删除此函数。
export async function runAgentPlanFull(
  planId: string,
  onEvent: (event: SseEvent) => void | Promise<void>,
  runId = crypto.randomUUID(),
  signal?: AbortSignal,
): Promise<void> {
  const port = await resolveSidecarPort();
  const response = await postSidecar(port, `/plans/${planId}/run`, { run_id: runId }, { signal });
  if (!response.ok) {
    throw new Error(`${response.status} ${response.statusText}`);
  }
  for await (const event of parseSse(response)) {
    await onEvent(event);
  }
}
