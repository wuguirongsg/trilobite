import { requestSidecarJson, resolveSidecarPort } from "./sidecar";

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

export async function listAgentPlans(): Promise<PlanListItem[]> {
  const port = await resolveSidecarPort();
  return requestSidecarJson<PlanListItem[]>(port, "/plans");
}

export async function loadAgentPlan(planId: string): Promise<PlanRun> {
  const port = await resolveSidecarPort();
  return requestSidecarJson<PlanRun>(port, `/plans/${planId}`);
}

export async function cancelAgentPlan(planId: string): Promise<PlanRun> {
  const port = await resolveSidecarPort();
  return requestSidecarJson<PlanRun>(port, `/plans/${planId}/cancel`, { method: "POST" });
}
