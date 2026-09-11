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
  dedupe_key?: string;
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

export type SituationFreshness = "fresh" | "aging" | "stale";
export type SituationDisposition = "recorded" | "investigable";
export type SituationCoverage = "active" | "quiet" | "unplugged";

export interface SituationFact {
  id: string;
  channel: string;
  kind: string;
  summary: string;
  evidence_ref: string;
  event_id: string;
  dedupe_key: string;
  observed_at: number;
  occurrences: number;
  freshness: SituationFreshness;
  disposition: SituationDisposition;
}

export interface SituationChannel {
  source: string;
  coverage: SituationCoverage;
  fact_count: number;
  last_observed_at: number | null;
}

export interface WebWorldTopic {
  id: string;
  label_zh: string;
  label_en: string;
  source_names: string[];
  selected: boolean;
}

export interface AutonomyWebWorld {
  selected_topics: string[];
  connected: boolean;
  catalog: WebWorldTopic[];
  last_poll_at: number | null;
}

export interface AutonomySituation {
  window_seconds: number;
  compiled_at: number;
  facts: SituationFact[];
  channels: SituationChannel[];
  recorded_count: number;
  stale_count: number;
  gap_count: number;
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
  situation?: AutonomySituation;
  web_world?: AutonomyWebWorld;
  seen_event_keys: number;
  last_updated_at: number;
}

export interface AutonomyPresentation {
  status: AutonomyStatus;
  count: number;
}

export function isInvestigableDedupe(dedupeKey: string | undefined): boolean {
  return Boolean(dedupeKey?.startsWith("test-run:"));
}

export function factsFromEvents(events: AutonomyEvent[]): SituationFact[] {
  return events.map((event) => ({
    id: event.id,
    channel: event.source,
    kind: event.kind,
    summary: event.summary,
    evidence_ref: event.payload_ref || `event:${event.id}`,
    event_id: event.id,
    dedupe_key: event.dedupe_key,
    observed_at: event.observed_at,
    occurrences: 1,
    freshness: "fresh",
    disposition: isInvestigableDedupe(event.dedupe_key) ? "investigable" : "recorded",
  }));
}

export function visibleSituationFacts(snapshot: AutonomySnapshot): SituationFact[] {
  const compiled = snapshot.situation?.facts ?? [];
  if (compiled.length > 0) return compiled;
  return factsFromEvents(snapshot.recent_events ?? []);
}

export function agendaGoals(snapshot: AutonomySnapshot): AutonomyGoal[] {
  return (snapshot.goals ?? []).filter((goal) => isInvestigableDedupe(goal.dedupe_key));
}

export function deriveAutonomyPresentation(
  snapshot: AutonomySnapshot | null,
): AutonomyPresentation {
  if (!snapshot) return { status: "offline", count: 0 };
  const goals = agendaGoals(snapshot);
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
    : snapshot.candidates.filter(
      (candidate) =>
        candidate.status === "proposed" && isInvestigableDedupe(candidate.dedupe_key),
    ).length;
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

export async function setAutonomyInterests(topics: string[]): Promise<AutonomySnapshot> {
  const port = await resolveSidecarPort();
  return requestSidecarJson<AutonomySnapshot>(
    port,
    "/autonomy/interests",
    { method: "PUT", body: { topics } },
  );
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

export interface AutonomyEventRecord {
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

export interface AutonomyEventPage {
  items: AutonomyEventRecord[];
  next_cursor: string | null;
}

export interface AutonomyEventQuery {
  from?: number;
  to?: number;
  source?: string;
  kind?: string;
  disposition?: SituationDisposition;
  q?: string;
  limit?: number;
  cursor?: string | null;
}

export async function fetchAutonomyEvents(
  query: AutonomyEventQuery = {},
): Promise<AutonomyEventPage> {
  const port = await resolveSidecarPort();
  const params = new URLSearchParams();
  if (query.from !== undefined) params.set("from", String(query.from));
  if (query.to !== undefined) params.set("to", String(query.to));
  if (query.source) params.set("source", query.source);
  if (query.kind) params.set("kind", query.kind);
  if (query.disposition) params.set("disposition", query.disposition);
  if (query.q) params.set("q", query.q);
  if (query.limit !== undefined) params.set("limit", String(query.limit));
  if (query.cursor) params.set("cursor", query.cursor);
  const search = params.size ? `?${params.toString()}` : "";
  return requestSidecarJson<AutonomyEventPage>(port, `/autonomy/events${search}`);
}

export async function fetchAutonomyTestLog(runId: string): Promise<string> {
  const port = await resolveSidecarPort();
  const result = await requestSidecarJson<{ run_id: string; content: string }>(
    port,
    `/autonomy/test-logs/${encodeURIComponent(runId)}`,
  );
  return result.content;
}

export type EvidenceTarget =
  | { kind: "url"; href: string }
  | { kind: "test-log"; runId: string }
  | { kind: "workspace"; path: string }
  | { kind: "none"; ref: string };

export function evidenceTarget(
  payloadRef: string,
  eventId: string,
): EvidenceTarget {
  const ref = (payloadRef || "").trim();
  if (!ref || ref.startsWith("event:")) {
    return { kind: "none", ref: ref || `event:${eventId}` };
  }
  if (/^https?:\/\//i.test(ref)) return { kind: "url", href: ref };
  if (ref.startsWith("test-log:")) {
    return { kind: "test-log", runId: ref.slice("test-log:".length) };
  }
  if (/^[a-z][a-z0-9+.-]*:/i.test(ref)) return { kind: "none", ref };
  return { kind: "workspace", path: ref };
}

export function isInvestigableEvent(event: AutonomyEventRecord): boolean {
  return event.dedupe_key.startsWith("test-run:");
}

export function eventDayKey(observedAt: number): string {
  const date = new Date(observedAt * 1000);
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}-${String(
    date.getDate(),
  ).padStart(2, "0")}`;
}

export function groupEventsByDay(
  events: AutonomyEventRecord[],
): Array<{ key: string; items: AutonomyEventRecord[] }> {
  const groups: Array<{ key: string; items: AutonomyEventRecord[] }> = [];
  for (const event of events) {
    const key = eventDayKey(event.observed_at);
    const last = groups[groups.length - 1];
    if (last && last.key === key) last.items.push(event);
    else groups.push({ key, items: [event] });
  }
  return groups;
}
