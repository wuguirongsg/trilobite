import { invoke } from "@tauri-apps/api/core";

/** 与 sidecar 的 serialize_schedule 对齐；时间戳均为秒。 */
export interface ScheduleToolCall {
  name: string;
  input?: string | null;
  ok?: boolean | null;
  output?: string | null;
}

export interface ScheduleRun {
  planned_at: number;
  started_at?: number | null;
  finished_at?: number | null;
  status: string;
  outcome?: string | null;
  summary?: string | null;
  /** prompt | script | instant，来自运行记录 detail。 */
  mode?: string | null;
  tool_count?: number;
  tool_calls?: ScheduleToolCall[];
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
  action: "create" | "update" | "delete" | "pause" | "resume" | "run" | "enabled" | "runs",
  scheduleId: string | null,
  body?: Record<string, unknown> | null,
): Promise<ScheduleCommandResult> {
  return invoke<ScheduleCommandResult>("schedule_command", {
    payload: { action, schedule_id: scheduleId, body: body ?? null },
  });
}
