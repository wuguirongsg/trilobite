import { requestSidecarJson, resolveSidecarPort } from "./sidecar";

export type AutonomyDrive =
  | "uncertainty"
  | "contradiction"
  | "staleness"
  | "unfinished"
  | "failure"
  | "opportunity";

export interface AutonomyCandidate {
  id: string;
  event_id: string;
  drive: AutonomyDrive;
  title: string;
  reason: string;
  observation_intent: string;
  activation: number;
  expected_information_gain: number;
  created_at: number;
  status: string;
}

export type AutonomyGoalStatus =
  | "proposed"
  | "queued"
  | "active"
  | "waiting"
  | "paused"
  | "completed"
  | "dismissed";

export interface AutonomyGoalBudget {
  max_wall_seconds: number;
  max_tokens: number;
  max_tool_calls: number;
  max_network_requests: number;
}

export interface AutonomyGoal {
  id: string;
  dedupe_key: string;
  drive: AutonomyDrive;
  title: string;
  reason: string;
  observation_intent: string;
  evidence_refs: string[];
  expected_value: number;
  urgency: number;
  estimated_cost: number;
  budget: AutonomyGoalBudget;
  stop_conditions: string[];
  candidate_ids: string[];
  created_at: number;
  updated_at: number;
  next_check_at: number | null;
  status: AutonomyGoalStatus;
}

export interface AutonomyEvent {
  id: string;
  source: string;
  kind: string;
  summary: string;
  salience: number;
  novelty: number;
  confidence: number;
  cost: number;
  risk: number;
  dedupe_key: string;
  payload_ref: string;
  related_goal_ids: string[];
  observed_at: number;
}

export type AutonomyStatus =
  | "offline"
  | "observing"
  | "candidates"
  | "exploring"
  | "paused"
  | "waiting"
  | "attention";

export interface AutonomyObservationStep {
  action: string;
  status: string;
  summary: string;
  evidence_ref: string;
}

export interface AutonomyBudgetUsage {
  wall_seconds: number;
  tokens: number;
  tool_calls: number;
  network_requests: number;
}

export interface AutonomyObservation {
  id: string;
  goal_id: string;
  intent_id: string;
  steps: AutonomyObservationStep[];
  usage: AutonomyBudgetUsage;
  stop_reason: string | null;
  status: string;
  current_step: string | null;
  budget: AutonomyGoalBudget;
  started_at: number;
  finished_at: number | null;
}

export interface AutonomyOutcome {
  id: string;
  goal_id: string;
  intent_id: string;
  evidence_refs: string[];
  uncertainty_before: number;
  uncertainty_after: number;
  goal_progress: number;
  result: "useful" | "inconclusive" | "blocked" | "failed";
  capability_gaps: string[];
  next_check_at: number | null;
  user_attention_required: boolean;
  summary: string;
  created_at: number;
  user_feedback: string | null;
}

export interface AutonomyAttentionItem {
  id: string;
  title: string;
  summary: string;
  kind: string;
  outcome_id: string;
  goal_id: string;
  created_at: number;
  status: string;
  enter_chat: boolean;
}

export interface AutonomySnapshot {
  mode: "observe_only" | string;
  implemented: boolean;
  automatic_execution: boolean;
  paused?: boolean;
  next_wake_at?: number | null;
  wait_reason?: "paused" | "scheduled" | "concurrency" | null;
  drives: Record<AutonomyDrive, number>;
  candidates: AutonomyCandidate[];
  goals: AutonomyGoal[];
  observations?: AutonomyObservation[];
  outcomes?: AutonomyOutcome[];
  attention_items?: AutonomyAttentionItem[];
  recent_events: AutonomyEvent[];
  seen_event_keys: number;
  last_updated_at: number;
}

export interface AutonomyPresentation {
  status: AutonomyStatus;
  count: number;
}

export function deriveAutonomyPresentation(
  snapshot: AutonomySnapshot | null,
): AutonomyPresentation {
  if (!snapshot) return { status: "offline", count: 0 };
  const goals = snapshot.goals ?? [];
  const active = goals.filter((goal) => goal.status === "active").length;
  const running = (snapshot.observations ?? []).filter(
    (item) => item.status === "running",
  ).length;
  if (active > 0 || running > 0) {
    return { status: "exploring", count: Math.max(active, running) };
  }
  const pendingAttention = (snapshot.attention_items ?? []).filter(
    (item) => item.status === "pending",
  ).length;
  if (pendingAttention > 0) {
    return { status: "attention", count: pendingAttention };
  }
  if (snapshot.paused) {
    return { status: "paused", count: 0 };
  }
  const proposed = goals.length > 0
    ? goals.filter((goal) => goal.status === "proposed" || goal.status === "queued").length
    : snapshot.candidates.filter((candidate) => candidate.status === "proposed").length;
  if (proposed > 0) return { status: "candidates", count: proposed };
  const waiting = goals.filter((goal) => goal.status === "waiting").length;
  if (waiting > 0) return { status: "waiting", count: waiting };
  return { status: "observing", count: 0 };
}

export function strongestDrives(
  drives: Record<AutonomyDrive, number>,
  limit = 3,
): Array<[AutonomyDrive, number]> {
  return (Object.entries(drives) as Array<[AutonomyDrive, number]>)
    .sort((left, right) => right[1] - left[1])
    .slice(0, limit);
}

export async function fetchAutonomySnapshot(): Promise<AutonomySnapshot> {
  const port = await resolveSidecarPort();
  return requestSidecarJson<AutonomySnapshot>(port, "/autonomy/state");
}

export async function transitionAutonomyGoal(
  goalId: string,
  action: "pause" | "resume" | "dismiss",
): Promise<AutonomySnapshot> {
  const port = await resolveSidecarPort();
  const result = await requestSidecarJson<{ state: AutonomySnapshot }>(
    port,
    `/autonomy/goals/${encodeURIComponent(goalId)}/${action}`,
    { method: "POST" },
  );
  return result.state;
}

export async function feedbackAutonomyAttention(
  itemId: string,
  action: "adopt" | "ignore",
): Promise<AutonomySnapshot> {
  const port = await resolveSidecarPort();
  return requestSidecarJson<AutonomySnapshot>(
    port,
    `/autonomy/attention/${encodeURIComponent(itemId)}/${action}`,
    { method: "POST" },
  );
}
