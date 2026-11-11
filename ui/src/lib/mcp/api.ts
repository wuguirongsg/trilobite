// MCP 服务管理的 sidecar HTTP 客户端。返回值不含密钥明文（只有变量名与「已保存」状态）。

import { requestSidecarJson, resolveSidecarPort } from "../sidecar";

export type McpTransport = "stdio" | "http";
export type McpTier = "read" | "write" | "external";
export type McpStatus = "draft" | "connecting" | "connected" | "failed" | "disabled" | "needs_reconfirm";

export interface McpServerView {
  id: string;
  name: string;
  /** 用户填写的用途说明；旧配置可能为空串。 */
  description: string;
  transport: McpTransport;
  command: string;
  url: string;
  env_names: string[];
  scope: "global" | "project";
  project_id: string;
  default_tier: McpTier;
  tool_tiers: Record<string, string>;
  tool_names?: string[];
  retry_safe_tools?: string[];
  status: McpStatus;
  last_error: string;
  fingerprint: string;
  pending_fingerprint: string;
  pending_instructions?: string;
  env_status: Record<string, string>;
  missing_env: string[];
  /** 待确认版本相对已确认版本的工具差异（UC4）；无待确认变化时为空对象。 */
  pending_diff?: { added?: string[]; removed?: string[]; changed?: string[]; instructions_changed?: string[] };
}

export interface McpAuditRecord {
  ts?: number | string;
  server_id?: string;
  tool?: string;
  tier?: string;
  event?: string;
  result?: string;
  args?: string[];
  [key: string]: unknown;
}

export interface McpCatalogOption {
  kind: "stdio" | "http";
  command?: string;
  url?: string;
  required_env: string[];
  optional_env: string[];
}

export interface McpCatalogItem {
  name: string;
  title: string;
  description: string;
  repository: string;
  version: string;
  options: McpCatalogOption[];
}

export interface McpCatalogResult {
  source: { url: string; host: string };
  query: string;
  fetched_at: number;
  count: number;
  items: McpCatalogItem[];
}

export interface McpServerInput {
  name: string;
  description?: string;
  transport: McpTransport;
  command?: string;
  url?: string;
  env?: Record<string, string>;
  scope?: "global" | "project";
  project_id?: string;
  default_tier?: McpTier;
}

async function call<T>(method: "GET" | "POST" | "PATCH" | "DELETE", path: string, body?: unknown): Promise<T> {
  const port = await resolveSidecarPort();
  return requestSidecarJson<T>(port, path, { method, body });
}

export async function listMcpServers(): Promise<McpServerView[]> {
  const res = await call<{ servers: McpServerView[] }>("GET", "/mcp/servers");
  return res.servers;
}

export function createMcpServer(input: McpServerInput): Promise<McpServerView> {
  return call<McpServerView>("POST", "/mcp/servers", input);
}

export function deleteMcpServer(id: string): Promise<{ ok: boolean }> {
  return call<{ ok: boolean }>("DELETE", `/mcp/servers/${encodeURIComponent(id)}`);
}

export function connectMcpServer(id: string): Promise<McpServerView> {
  return call<McpServerView>("POST", `/mcp/servers/${encodeURIComponent(id)}/connect`);
}

export function disableMcpServer(id: string): Promise<McpServerView> {
  return call<McpServerView>("POST", `/mcp/servers/${encodeURIComponent(id)}/disable`);
}

export function confirmMcpFingerprint(id: string): Promise<McpServerView> {
  return call<McpServerView>("POST", `/mcp/servers/${encodeURIComponent(id)}/confirm-fingerprint`);
}

export function patchMcpServer(id: string, changes: Partial<McpServerInput> & { tool_tiers?: Record<string, string>; retry_safe_tools?: string[] }): Promise<McpServerView> {
  return call<McpServerView>("PATCH", `/mcp/servers/${encodeURIComponent(id)}`, changes);
}

export async function listMcpAudit(serverId?: string): Promise<McpAuditRecord[]> {
  const q = serverId ? `?server_id=${encodeURIComponent(serverId)}` : "";
  const res = await call<{ records: McpAuditRecord[] }>("GET", `/mcp/audit${q}`);
  return res.records;
}

export function searchMcpCatalog(q: string): Promise<McpCatalogResult> {
  return call<McpCatalogResult>("GET", `/mcp/catalog?q=${encodeURIComponent(q)}&limit=8`);
}

export function createMcpDraftFromCatalog(catalogName: string, optionIndex: number): Promise<{ server: McpServerView }> {
  return call<{ server: McpServerView }>("POST", "/mcp/catalog/draft", {
    catalog_name: catalogName,
    option_index: optionIndex,
  });
}

/** 解析 "NAME=value" 多行文本；忽略空行与无等号的行。 */
export function parseEnvLines(text: string): Record<string, string> {
  const out: Record<string, string> = {};
  for (const raw of text.split("\n")) {
    const line = raw.trim();
    if (!line) continue;
    const idx = line.indexOf("=");
    if (idx <= 0) continue;
    out[line.slice(0, idx).trim()] = line.slice(idx + 1);
  }
  return out;
}
