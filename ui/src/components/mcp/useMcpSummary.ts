import { useEffect, useState } from "react";
import { listMcpServers } from "../../lib/mcp/api";

export interface McpSummary {
  connected: number;
  total: number;
}

/** 轮询 MCP 服务连接概况（状态栏徽标用）。sidecar 未就绪或失败时返回 null，不打扰用户。 */
export function useMcpSummary(intervalMs = 15_000): McpSummary | null {
  const [summary, setSummary] = useState<McpSummary | null>(null);
  useEffect(() => {
    let alive = true;
    const load = async () => {
      try {
        const list = await listMcpServers();
        if (alive) {
          setSummary({ connected: list.filter((s) => s.status === "connected").length, total: list.length });
        }
      } catch {
        if (alive) setSummary(null);
      }
    };
    void load();
    const timer = window.setInterval(() => void load(), intervalMs);
    return () => {
      alive = false;
      window.clearInterval(timer);
    };
  }, [intervalMs]);
  return summary;
}
