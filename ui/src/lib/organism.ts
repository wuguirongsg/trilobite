import { requestSidecarJson, resolveSidecarPort } from "./sidecar";

export type OrganismLifecycle =
  | "disabled"
  | "starting"
  | "observing"
  | "deciding"
  | "probing"
  | "evaluating"
  | "learning"
  | "paused"
  | "budget_wait"
  | "unavailable"
  | "faulted";

export type OrganismAction = "sample" | "compare" | "investigate" | "revisit" | "wait";

export interface OrganismBudget {
  enforced: boolean;
  max_wall_seconds: number | null;
  max_tool_calls: number | null;
  max_llm_calls: number | null;
  max_tokens: number | null;
  min_episode_interval_seconds: number | null;
  hourly_max_episodes: number | null;
  hourly_max_tokens: number | null;
  daily_max_episodes: number | null;
  daily_max_tokens: number | null;
}

export interface OrganismFrontier {
  id: string;
  source_ref: string;
  content_version: string;
  slot_epoch: number;
  status: string;
}

export interface OrganismImpulse {
  id: string;
  episode_id: string;
  frontier_id: string;
  slot_epoch: number;
  action_kind: OrganismAction;
  trigger_origin: string;
  policy_version: string;
  decision_seq: number;
  evidence_refs: string[];
  created_at: number;
}

export interface OrganismOutcomeSummary {
  episode_id: string;
  step: number;
  observation_after: string;
  evidence_hash: string;
  timed_out: boolean;
  error: string;
}

export interface OrganismTimelineEntry {
  at: number;
  kind: string;
  summary: string;
  clock: number;
  episode_id?: string;
  action?: string;
  frontier_id?: string;
  origin?: string;
}

export type OrganismDiscoveryStatus = "pending" | "verified" | "refuted";

export interface OrganismDiscovery {
  id: string;
  question: string;
  status: OrganismDiscoveryStatus;
  evidence_refs: string[];
  counterevidence_refs: string[];
  theme?: string;
  supersedes: string | null;
  created_at: number;
}

export interface OrganismMeasurement {
  episode_id: string;
  schema_version: number;
  lp: number;
  v: number;
  n: number;
  c: number;
  d: number;
  validation_set_id: string;
  reward: number;
  prediction_loss?: number;
  availability: "ok" | "insufficient_data" | "unavailable";
  confidence: number;
}

export interface OrganismLearning {
  baseline: number;
  updates: number;
  last_measurement: OrganismMeasurement | null;
}

export interface OrganismSnapshot {
  mode: string;
  implemented: boolean;
  available: boolean;
  adapter?: string | null;
  lifecycle: OrganismLifecycle;
  paused: boolean;
  policy_version: string;
  scope: string[];
  budget: OrganismBudget;
  budget_enforced: boolean;
  automatic_execution: boolean;
  decisions: number;
  episodes: { total: number; completed: number; in_flight: string | null };
  frontiers: OrganismFrontier[];
  discoveries?: OrganismDiscovery[];
  learning?: OrganismLearning;
  last_impulse: OrganismImpulse | null;
  last_outcome: OrganismOutcomeSummary | null;
  timeline: OrganismTimelineEntry[];
  ticks: number;
  last_tick_at: number;
  next_decision_at?: number | null;
  updated_at: number;
}

export interface OrganismEpisode {
  id: string;
  frontier_id: string;
  action: OrganismAction;
  trigger_origin: string;
  decision_seq: number;
  policy_version: string;
  status: string;
  started_at: number | null;
  finished_at: number | null;
  created_at: number;
}

export interface OrganismEpisodePage {
  items: OrganismEpisode[];
  next_cursor: string | null;
}

export interface OrganismLabRun {
  id: string;
  seed: number;
  scenario: string;
  steps: number;
  object_count: number;
  created_at: number;
  probes: Array<Record<string, unknown>>;
}

export async function fetchOrganismSnapshot(): Promise<OrganismSnapshot> {
  const port = await resolveSidecarPort();
  return requestSidecarJson<OrganismSnapshot>(port, "/autonomy/organism/state");
}

export async function setOrganismConfig(
  enabled: boolean,
  scope: string[] = [],
): Promise<OrganismSnapshot> {
  const port = await resolveSidecarPort();
  return requestSidecarJson<OrganismSnapshot>(port, "/autonomy/organism/config", {
    method: "PUT",
    body: { enabled, scope },
  });
}

export async function pauseOrganism(): Promise<OrganismSnapshot> {
  const port = await resolveSidecarPort();
  return requestSidecarJson<OrganismSnapshot>(port, "/autonomy/organism/pause", {
    method: "POST",
  });
}

export async function resumeOrganism(): Promise<OrganismSnapshot> {
  const port = await resolveSidecarPort();
  return requestSidecarJson<OrganismSnapshot>(port, "/autonomy/organism/resume", {
    method: "POST",
  });
}

export async function fetchOrganismEpisodes(
  limit = 20,
  cursor?: string | null,
): Promise<OrganismEpisodePage> {
  const port = await resolveSidecarPort();
  const params = new URLSearchParams({ limit: String(limit) });
  if (cursor) params.set("cursor", cursor);
  return requestSidecarJson<OrganismEpisodePage>(
    port,
    `/autonomy/organism/episodes?${params.toString()}`,
  );
}

export async function createOrganismLabRun(
  seed: number,
  steps = 20,
  scenario = "default",
): Promise<OrganismLabRun> {
  const port = await resolveSidecarPort();
  return requestSidecarJson<OrganismLabRun>(port, "/autonomy/organism/lab/runs", {
    method: "POST",
    body: { seed, steps, scenario },
  });
}

export async function fetchOrganismLabRun(runId: string): Promise<OrganismLabRun> {
  const port = await resolveSidecarPort();
  return requestSidecarJson<OrganismLabRun>(
    port,
    `/autonomy/organism/lab/runs/${encodeURIComponent(runId)}`,
  );
}
