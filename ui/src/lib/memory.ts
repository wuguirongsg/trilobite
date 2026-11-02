import { resolveSidecarPort, requestSidecarJson, SidecarNotReadyError } from "./sidecar";

export type MemoryErrorReason = "not_started" | "no_port" | "unknown";

export function memoryErrorReason(error: unknown): MemoryErrorReason {
  if (error instanceof SidecarNotReadyError) return error.reason;
  return "unknown";
}

// ── 事件记忆（结构化历史事件 + 总体概览）────────────────────────────────────

export interface EventMemoryItem {
  event_id: string;
  title: string;
  description: string;
  kind: string;
  actor: string;
  evidence_state: string;
  project_id?: string | null;
  occurred_at?: number | null;
  status?: string;
}

export interface EventMemoryPage {
  items: EventMemoryItem[];
  next_cursor?: string | null;
  has_more?: boolean;
  index_state?: string | null;
  degraded?: boolean;
}

export interface EventMemoryOverview {
  scope: string;
  state: "ready" | "empty" | "invalidated";
  text: string;
  version?: string | null;
  updated_at?: number | null;
  chars: number;
  max_chars: number;
  watermark: number;
  pending_events: boolean;
  generator?: string | null;
  error?: string | null;
}

export interface EventMemoryQueueStats {
  states: Record<string, number>;
  failed: Array<{ source_kind: string; source_id: string; attempts: number; error?: string | null; updated_at?: number }>;
  cursors?: Record<string, string>;
}

export interface EventMemoryStatus {
  capture: {
    queue: EventMemoryQueueStats;
    worker?: { running?: boolean; interval?: number };
    scanners?: string[];
  };
  index: { state: string; rows?: number | null; events?: number; error?: string | null };
  overview: { scopes: Array<Record<string, unknown>>; max_chars: number; min_interval: number };
}

export interface EventMemorySource {
  state: "ready" | "source_unavailable" | "source_changed" | "not_found";
  text?: string;
  total_chars?: number;
  next_offset?: number | null;
  truncated?: boolean;
  source?: { kind?: string; locator?: Record<string, string>; revision?: string };
}

export async function fetchEventMemoryStatus(): Promise<EventMemoryStatus> {
  const port = await resolveSidecarPort();
  return requestSidecarJson<EventMemoryStatus>(port, "/memory/status");
}

export async function fetchEventMemoryOverview(projectId = ""): Promise<EventMemoryOverview> {
  const port = await resolveSidecarPort();
  const q = projectId ? `?project_id=${encodeURIComponent(projectId)}` : "";
  return requestSidecarJson<EventMemoryOverview>(port, `/memory/overview${q}`);
}

export async function refreshEventMemoryOverview(projectId = ""): Promise<void> {
  const port = await resolveSidecarPort();
  const q = projectId ? `?project_id=${encodeURIComponent(projectId)}` : "";
  await requestSidecarJson<{ state: string }>(port, `/memory/overview/refresh${q}`, { method: "POST" });
}

export async function fetchEventMemoryEvents(options: {
  query?: string;
  kind?: string;
  projectId?: string;
  cursor?: string;
  limit?: number;
} = {}): Promise<EventMemoryPage> {
  const port = await resolveSidecarPort();
  const params = new URLSearchParams();
  if (options.query) params.set("q", options.query);
  if (options.kind) params.set("kind", options.kind);
  if (options.projectId) params.set("project_id", options.projectId);
  if (options.cursor) params.set("cursor", options.cursor);
  params.set("limit", String(options.limit ?? 20));
  return requestSidecarJson<EventMemoryPage>(port, `/memory/events?${params.toString()}`);
}

export async function fetchEventMemorySource(
  eventId: string,
  projectId = "",
  limit = 4000,
): Promise<EventMemorySource> {
  const port = await resolveSidecarPort();
  const params = new URLSearchParams({ limit: String(limit) });
  if (projectId) params.set("project_id", projectId);
  return requestSidecarJson<EventMemorySource>(
    port,
    `/memory/events/${encodeURIComponent(eventId)}/source?${params.toString()}`,
  );
}

export async function deleteEventMemory(eventId: string, projectId = ""): Promise<number> {
  const port = await resolveSidecarPort();
  const q = projectId ? `?project_id=${encodeURIComponent(projectId)}` : "";
  const res = await requestSidecarJson<{ deleted: number }>(
    port,
    `/memory/events/${encodeURIComponent(eventId)}${q}`,
    { method: "DELETE" },
  );
  return res.deleted;
}

export async function retryEventMemoryCapture(): Promise<number> {
  const port = await resolveSidecarPort();
  const res = await requestSidecarJson<{ retried: number }>(port, "/memory/capture/retry", {
    method: "POST",
  });
  return res.retried;
}


// ── 长期记忆（core 两块 + 按天归档）────────────────────────────────────────

export interface LongTermMemoryCoreBlock {
  kind: "memory" | "user";
  file: string;
  text: string;
  chars: number;
  budget: number;
  remaining: number;
  tokens: number;
  over_budget: boolean;
}

export interface LongTermMemoryCore {
  dir: string;
  core: LongTermMemoryCoreBlock[];
  daily_count: number;
  latest_day?: string | null;
}

export interface LongTermMemoryDayList {
  days: string[];
  count: number;
  latest?: string | null;
}

export async function fetchLongTermMemoryCore(): Promise<LongTermMemoryCore> {
  const port = await resolveSidecarPort();
  return requestSidecarJson<LongTermMemoryCore>(port, "/memory/core");
}

export async function saveLongTermMemoryCore(kind: string, text: string): Promise<LongTermMemoryCoreBlock> {
  const port = await resolveSidecarPort();
  return requestSidecarJson<LongTermMemoryCoreBlock>(port, "/memory/core", {
    method: "PUT",
    body: { kind, text },
  });
}

export async function fetchLongTermMemoryDays(): Promise<LongTermMemoryDayList> {
  const port = await resolveSidecarPort();
  return requestSidecarJson<LongTermMemoryDayList>(port, "/memory/daily");
}

export async function fetchLongTermMemoryDay(day: string): Promise<{ day: string; text: string; chars: number }> {
  const port = await resolveSidecarPort();
  return requestSidecarJson(port, `/memory/daily/${encodeURIComponent(day)}`);
}

export async function runLongTermMemoryDigest(days?: string): Promise<{ state: string; days: string[] | string }> {
  const port = await resolveSidecarPort();
  const q = days ? `?days=${encodeURIComponent(days)}` : "";
  return requestSidecarJson(port, `/memory/digest${q}`, { method: "POST" });
}
