import { invoke } from "@tauri-apps/api/core";
import type { ConvMeta } from "../agent/types";

export interface CompanionMessage {
  phase_id?: string;
  message_id: string;
  conversation_id: string;
  task_id: string | null;
  thread_id: string;
  seq: number;
  channel: "user_b" | "a_b";
  sender: "user" | "agent_b" | "agent_a";
  recipient: "user" | "agent_b" | "agent_a";
  kind: string;
  content: string;
  task_revision: number;
  project_id: string | null;
  binding_version: number | null;
  created_at: number;
  conversation_seq?: number;
}

export interface CompanionTask {
  task_id: string;
  conversation_id: string;
  project_id: string | null;
  binding_version: number | null;
  objective: string;
  title?: string;
  title_generated?: boolean;
  attempt?: number;
  previous_task_id?: string | null;
  retry_reason?: string;
  success_signal: string;
  revision: number;
  status: string;
  origin?: "user" | "desire" | null;
  desire_id?: string | null;
  goal_source?: "user" | "default" | "";
  created_at: number;
}

export const COMPANION_HOME_ID = "companion:b:home";

export interface CompanionRuntimeSettings { max_parallel_a_per_goal: number }
export function companionRuntimeSettings(maxParallelAPerGoal: number | null = null): Promise<CompanionRuntimeSettings> {
  return invoke("companion_runtime_settings", { maxParallelAPerGoal });
}

export interface CompanionDesire {
  conversation_id: string;
  desire_id: string | null;
  statement: string;
  why_now: string;
  success_signal: string;
  tension: number;
  evidence: Array<Record<string, unknown>>;
  status: "no_goal" | "active" | "running" | "paused" | "satisfied";
  enabled: boolean;
  scheduler_enabled?: boolean;
  pause_reason: string;
  cycle_no: number;
  waiting_task_id: string | null;
  next_wake_at: number | null;
  updated_at: number | null;
  source?: "user" | "default";
  execution_state?: "stopped" | "waiting_a" | "paused_a" | "stopping_a" | "waiting_resource" | "waiting_decision" | "policy_blocked" | "running" | "waiting_evidence" | "waiting_condition" | "waiting_user" | "ready" | "scheduled";
  goal_agenda?: CompanionGoalAgenda;
}

export interface CompanionGoalNode {
  node_id: string; goal_id: string; parent_id: string | null; depth: number;
  title: string; success_signal: string; project_id: string | null;
  status: string; reason: string; task_id: string | null; attempts: number;
  evidence: string[]; dependencies: string[];
  access_mode?: "exclusive" | "read_only";
}
export interface CompanionGoalPolicy {
  version: number; project_ids: string[]; path_prefixes: string[]; sources: string[];
  file_write: "allow" | "ask" | "deny"; max_tool_calls: number; expires_at: number | null;
}
export interface CompanionGoalDecision {
  decision_id: string; goal_id: string; goal_statement?: string; phase_id: string; node_id: string | null; task_id: string | null;
  status: string; version: number; policy_version: number; reason: string; note: string;
  action: { tool: string; args: Record<string, unknown>; project_id: string; path?: string | null;
    base_hash?: string | null; class: string; supported: boolean;
    preparation?: { kind: string; available: boolean; detail: string } };
  proposal_complete?: boolean; review_kind?: "plan" | "execution";
  proposal?: { title?: string; problem?: string; change?: string; targeted_tests?: string[] };
  source_variant?: { generation_id: string; parent: string; status: string; change_set?: string[];
    diff?: string; error?: string; activation?: string; rollback_to?: string;
    evaluations?: { baseline?: Array<{ name: string; ok: boolean; output: string }>;
      candidate?: Array<{ name: string; ok: boolean; output: string }> } };
  evidence: string[]; benefit: string; verification: string; rollback: string;
  created_at: number; expires_at: number;
  execution_receipt?: { action_id: string; status: string; rollback_point?: string | null };
  history?: Array<{ action: string; actor: string; detail_json: string; created_at: number }>;
}
export interface CompanionGoal {
  conversation_id?: string;
  goal_id: string; source: "user" | "default"; statement: string; success_signal: string;
  status: string; version: number; priority: number; project_id: string | null;
  reason: string; stage: string; nodes: CompanionGoalNode[];
  policy?: CompanionGoalPolicy;
  a_capacity?: { limit: number; running: number; queued: number; available: number; dispatch_slots: number; waiting_reasons: string[]; model_waiting?: number };
  /** 每个目标的进展水位。与 execution_state 互补：那个只描述焦点目标的等待原因，
   *  这个补「多久没动了」。alive/progressing/legal_wait/stalled。 */
  progress?: {
    state: "alive" | "progressing" | "legal_wait" | "stalled";
    waiting_for?: { kind: string; reason: string };
    since_progress_seconds?: number | null;
    last_progress_at?: number | null;
  };
  /** 这个目标累计花掉的模型调用与 token。
   *  measured_runs 是其中真正有成本数据的轮次数：它小于 runs 时，说明有轮次
   *  没有结算出成本（NULL），此时 token 之和是「已知部分的合计」而非全量。 */
  cost?: {
    runs: number; model_calls: number; input_tokens: number; output_tokens: number;
    cache_read_tokens: number; measured_runs: number;
  };
  phase_id?: string;
  phase_history?: Array<{ phase_id: string; revision: number; reason: string; archived_at: number | null;
    snapshot?: { goal?: { statement?: string; success_signal?: string }; nodes?: Array<{ node_id: string; title: string; status: string; task_id: string | null }> } }>;
}
export interface CompanionGoalAgenda {
  scheduling?: {
    user_weight: number; default_weight: number; aging_every: number;
    lanes: Record<"b" | "a", {
      dispatch_seq: number; user_streak: number; next_group_when_both_ready: "user" | "default";
      totals: Partial<Record<"user" | "default", { admissions: number; tool_calls: number; elapsed_seconds: number }>>;
      last_dispatch: { reason: string; source: string; status: string; wait_turns: number } | null;
    }>;
  };
  decisions?: CompanionGoalDecision[]; pending_decision_count?: number;
  focus_goal_id?: string;
  revision: string; goals: CompanionGoal[]; observation_count: number; a_concurrency_limit: number;
  evaluations: Array<{ seq: number; goal_id: string; node_id: string | null; kind: string; reason: string; run_id: string | null }>;
  issues: Array<{ issue_id: string; goal_id: string; title: string; category: string; rationale: string; verification: string }>;
  queue?: { running: number; queued: number };
}
export interface CompanionGoalMutation {
  operation: "create" | "update" | "confirm" | "pause" | "resume" | "end" | "policy" | "decision";
  goal_id?: string; version?: number; statement?: string; success_signal?: string;
  project_id?: string | null; priority?: number;
  policy?: Omit<CompanionGoalPolicy, "version">; decision_id?: string; action?: string; note?: string;
}
export async function mutateCompanionGoal(payload: CompanionGoalMutation): Promise<CompanionDesire> {
  const result = await invoke<{ state: CompanionDesire }>("mutate_companion_goal", { payload });
  return result.state;
}

export async function ensureCompanionBHome(): Promise<ConvMeta> {
  return invoke("ensure_companion_b_home");
}

export async function getCompanionDesire(id = COMPANION_HOME_ID): Promise<CompanionDesire> {
  const result = await invoke<{ state: CompanionDesire }>("get_companion_desire", { id });
  return result.state;
}

export async function controlCompanionDesire(action: "pause" | "resume"): Promise<CompanionDesire> {
  const result = await invoke<{ state: CompanionDesire }>("control_companion_desire", {
    id: COMPANION_HOME_ID, action,
  });
  return result.state;
}

export interface CompanionRun {
  run_id: string;
  conversation_id: string;
  turn_id: string;
  status: string;
  error?: string | null;
  created_at: number;
  last_event_seq: number;
  review_revision?: string;
  lane_kind: "companion_a" | "companion_b";
  task_id: string | null;
}

export interface CompanionRunEvent {
  type: string;
  seq: number;
  [key: string]: unknown;
}

export interface CompanionReviewEntry {
  seq: number; kind: string; created_at: number;
  event?: string; reference?: string; offset?: number; chars?: number;
  next_offset?: number | null; preview?: string; error?: string;
  action?: string; reason?: string; task?: string; wake_condition?: string;
  duration_ms?: number; timeout_seconds?: number; error_summary?: string;
  text_chars?: number; reasoning_chars?: number; tool_argument_chars?: number;
}
export interface CompanionReviewTrace {
  review_id: string; purpose: string; status: string; created_at: number;
  finished_at: number | null; error: string; entries: CompanionReviewEntry[];
  earlier_entries_omitted: boolean;
}
export interface CompanionRunTracePage {
  events: CompanionRunEvent[]; reviews?: CompanionReviewTrace[]; has_more?: boolean;
}

export function isBConversation(meta: ConvMeta): boolean {
  return meta.owner === "companion" && meta.id.startsWith("companion:b:");
}

export function mergeCompanionMessages(
  previous: CompanionMessage[], incoming: CompanionMessage[],
): CompanionMessage[] {
  const byId = new Map(previous.map((message) => [message.message_id, message]));
  for (const message of incoming) byId.set(message.message_id, message);
  return [...byId.values()].sort((a, b) => a.seq - b.seq);
}

export async function createCompanionBConversation(): Promise<ConvMeta> {
  return invoke("create_companion_b_conversation");
}

export async function listCompanionTasks(conversationId: string): Promise<CompanionTask[]> {
  const result = await invoke<{ tasks: CompanionTask[] }>("list_companion_tasks", { id: conversationId });
  return result.tasks;
}

export async function listCompanionRuns(
  conversationId: string, lane: "a" | "b", taskId?: string,
): Promise<CompanionRun[]> {
  const result = await invoke<{ runs: CompanionRun[] }>("list_companion_runs", {
    id: conversationId, lane, taskId: taskId ?? null,
  });
  return result.runs;
}

export async function listCompanionRunEvents(
  conversationId: string, runId: string, afterSeq: number,
): Promise<CompanionRunEvent[]> {
  return (await readCompanionRunTrace(conversationId, runId, afterSeq)).events;
}

export async function readCompanionRunTrace(
  conversationId: string, runId: string, afterSeq: number,
): Promise<CompanionRunTracePage> {
  const result = await invoke<CompanionRunTracePage>("list_companion_run_events", {
    id: conversationId, runId, afterSeq,
  });
  return result;
}

export async function controlCompanionTask(
  conversationId: string, taskId: string, action: "pause" | "resume",
): Promise<CompanionTask> {
  const result = await invoke<{ task: CompanionTask }>("control_companion_task", {
    id: conversationId, taskId, action,
  });
  return result.task;
}

export async function submitCompanionUserMessage(args: {
  conversationId: string;
  content: string;
  requestId: string;
}): Promise<CompanionMessage> {
  const result = await invoke<{ message: CompanionMessage }>("submit_companion_user_message", {
    id: args.conversationId,
    content: args.content,
    requestId: args.requestId,
  });
  return result.message;
}

export async function listCompanionMessages(args: {
  conversationId: string;
  threadId: string;
  afterSeq?: number;
  limit?: number;
}): Promise<CompanionMessage[]> {
  const result = await invoke<{ messages: CompanionMessage[] }>("list_companion_messages", {
    id: args.conversationId,
    threadId: args.threadId,
    afterSeq: args.afterSeq ?? 0,
    limit: args.limit ?? 100,
  });
  return result.messages;
}

export async function listCompanionAReplies(args: {
  conversationId: string;
  afterCursor?: number;
  limit?: number;
}): Promise<CompanionMessage[]> {
  const result = await invoke<{ messages: CompanionMessage[] }>("list_companion_a_replies", {
    id: args.conversationId,
    afterCursor: args.afterCursor ?? 0,
    limit: args.limit ?? 100,
  });
  return result.messages;
}
