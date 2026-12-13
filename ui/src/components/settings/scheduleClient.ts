import { invoke } from "@tauri-apps/api/core";

/** 与 sidecar 的 serialize_schedule 对齐；时间戳均为秒。 */
export interface ScheduleToolCall {
  name: string;
  input?: string | null;
  ok?: boolean | null;
  output?: string | null;
}

export interface ScheduleRun {
  /** 运行记录主键；点开执行过程时要拿它去读 chat run 轨迹。 */
  run_id: string;
  /** 这次执行对应的 chat run（REQ-326 起才会有；历史记录是 null）。 */
  chat_run_id?: string | null;
  planned_at: number;
  started_at?: number | null;
  finished_at?: number | null;
  status: string;
  outcome?: string | null;
  attempt?: number;
  summary?: string | null;
  /** prompt | script | instant，来自运行记录 detail。 */
  mode?: string | null;
  tool_count?: number;
  tool_calls?: ScheduleToolCall[];
}

/** 跨日程的执行流水（「已结束」下段），带来源日程标题。 */
export interface ScheduleRunLog {
  run_id: string;
  /** 这次执行对应的 chat run；有它才渲染「执行过程」入口（REQ-326）。 */
  chat_run_id?: string | null;
  schedule_id: string;
  schedule_title: string;
  planned_at: number;
  finished_at?: number | null;
  status: string;
  outcome?: string | null;
  attempt: number;
  summary: string;
}

export interface ScheduleItem {
  id: string;
  title: string;
  intent_text: string;
  action_kind: "prompt" | "script" | "task" | "remind" | string;
  script_body: string | null;
  script_lang: string | null;
  announce_text: string | null;
  instant: boolean;
  execution_reason: string | null;
  interpretation: string | null;
  not_before: number;
  not_after: number | null;
  trigger_policy: string;
  recurrence: Record<string, unknown> | null;
  tz: string;
  tz_local?: string;
  autonomy: "notify_only" | "ask" | "auto" | string;
  allowed_actions: string[] | null;
  status: "active" | "paused" | "done" | "missed" | string;
  next_fire_at: number | null;
  run_count: number;
  retryable: boolean;
  retry_reason: string | null;
  retry_max: number;
  conversation_id: string | null;
  human_readable: string;
  next_fire_local: string | null;
  recent_runs: ScheduleRun[];
  is_overdue?: boolean;
  needs_attention?: boolean;
}

export interface ScheduleStatus {
  running?: boolean;
  enabled?: boolean;
  last_tick_at?: number | null;
  last_error?: string | null;
  inflight?: number;
}

export interface ScheduleOverview {
  ok: boolean;
  enabled: boolean;
  status: ScheduleStatus;
  schedules: ScheduleItem[];
  history: ScheduleItem[];
  /** 跨日程执行流水：循环任务的每次运行都在这，归档日程看不到的那些失败。 */
  recent_runs: ScheduleRunLog[];
  stats: { today: number; blocked: number; missed: number; total: number };
}

export function scheduleOverview(): Promise<ScheduleOverview> {
  return invoke<ScheduleOverview>("schedule_overview");
}

export interface ScheduleCommandResult {
  ok: boolean;
  [key: string]: unknown;
}

export function scheduleCommand(
  action: "create" | "update" | "delete" | "pause" | "resume" | "run" | "enabled" | "runs" | "trace",
  scheduleId: string | null,
  body?: Record<string, unknown> | null,
): Promise<ScheduleCommandResult> {
  return invoke<ScheduleCommandResult>("schedule_command", {
    // `after_seq` 是增量游标，Host 侧从 payload 顶层读，不能塞进 body。
    payload: { action, schedule_id: scheduleId, body: body ?? null, ...(body ?? {}) },
  });
}

export interface ScheduleTracePayload {
  ok: boolean;
  run?: { status?: string; error?: string | null; run_id?: string };
  events?: unknown[];
  has_more?: boolean;
}

/** 日程单次执行的 ReAct 轨迹（只读通道，与 companion 车道的路由分开）。 */
export function scheduleRunTrace(runId: string, afterSeq = 0): Promise<ScheduleTracePayload> {
  return invoke<ScheduleTracePayload>("schedule_command", {
    payload: { action: "trace", schedule_id: runId, after_seq: afterSeq },
  });
}
