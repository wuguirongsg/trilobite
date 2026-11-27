import { invoke } from "@tauri-apps/api/core";

/**
 * 系统事件（REQ-EVENT-1）：Host 侧 append-only 事件日志的只读视图。
 *
 * 这些是系统真实发生的事实（对话起止、定时任务执行、设置修改、文件增删改、
 * 需求与任务变更），由发布端确定性写入、不经模型归纳。顺序一律看 `seq`，
 * `occurredAt` 只用于展示与筛选。
 */
export type AppEvent = {
  seq: number;
  eventId: string;
  type: string;
  description: string;
  occurredAt: number;
  recordedAt: number;
  actor: string;
  projectId?: string | null;
  conversationId?: string | null;
  refs: Record<string, unknown>;
  payload: Record<string, unknown>;
  schemaVersion: number;
  causationId?: string | null;
  correlationId?: string | null;
};

export type AppEventFilter = {
  afterSeq?: number;
  types?: string[];
  typePrefix?: string;
  projectId?: string;
  actor?: string;
  since?: number;
  until?: number;
  limit?: number;
  order?: "asc" | "desc";
};

export async function listAppEvents(filter: AppEventFilter = {}): Promise<AppEvent[]> {
  return invoke<AppEvent[]>("list_app_events", { filter });
}

export async function appEventsLatestSeq(): Promise<number> {
  return invoke<number>("app_events_latest_seq");
}

export async function appEventKinds(): Promise<string[]> {
  return invoke<string[]>("app_event_kinds");
}
