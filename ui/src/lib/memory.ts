import { resolveSidecarPort, requestSidecarJson, SidecarNotReadyError } from "./sidecar";

export interface UserMemoryItem {
  id: string;
  kind: string;
  content: string;
  source?: string;
  confidence?: number;
  created_at?: number;
  last_used_at?: number;
  disabled?: boolean;
}

export interface UserMemoryList {
  items: UserMemoryItem[];
  count: number;
}

export type MemoryErrorReason = "not_started" | "no_port" | "unknown";

export function memoryErrorReason(error: unknown): MemoryErrorReason {
  if (error instanceof SidecarNotReadyError) return error.reason;
  return "unknown";
}

export async function fetchUserMemories(vaultPath: string): Promise<UserMemoryList> {
  const port = await resolveSidecarPort();
  const q = vaultPath ? `?vault_path=${encodeURIComponent(vaultPath)}` : "";
  return requestSidecarJson<UserMemoryList>(port, `/memory/user${q}`);
}

export async function deleteUserMemory(id: string, vaultPath: string): Promise<void> {
  const port = await resolveSidecarPort();
  const q = vaultPath ? `?vault_path=${encodeURIComponent(vaultPath)}` : "";
  await requestSidecarJson<{ id: string; deleted: boolean }>(
    port,
    `/memory/user/${encodeURIComponent(id)}${q}`,
    { method: "DELETE" },
  );
}

export async function clearUserMemories(vaultPath: string): Promise<number> {
  const port = await resolveSidecarPort();
  const q = vaultPath ? `?vault_path=${encodeURIComponent(vaultPath)}` : "";
  const res = await requestSidecarJson<{ deleted: number }>(port, `/memory/user${q}`, {
    method: "DELETE",
  });
  return res.deleted;
}
