import { invoke } from "@tauri-apps/api/core";

/** 与 sidecar 的 InboxStore._serialize 对齐；时间为秒。 */
export interface InboxItem {
  id: string;
  kind: "action" | "info" | string;
  source: string;
  ref_id: string | null;
  title: string;
  summary: string;
  detail: Record<string, unknown>;
  status: string;
  created_at: number;
  resolved_at: number | null;
  resolution: string;
  project_id: string | null;
}

export interface InboxCounts {
  action: number;
  info: number;
  /** 角标只看 action：info 是「知道就行」，不该催人。 */
  badge: number;
}

export interface InboxOverview {
  ok: boolean;
  items: InboxItem[];
  counts: InboxCounts;
}

export function inboxOverview(
  status = "open",
  kind = "",
  limit = 50,
): Promise<InboxOverview> {
  return invoke<InboxOverview>("inbox_overview", { status, kind, limit });
}

export function inboxCommand(
  action: "resolve" | "dismiss",
  itemId: string,
  resolution = "",
): Promise<{ ok: boolean; item?: InboxItem }> {
  return invoke("inbox_command", { payload: { action, item_id: itemId, resolution } });
}
