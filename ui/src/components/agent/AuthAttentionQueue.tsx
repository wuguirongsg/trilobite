import { Terminal } from "lucide-react";
import { useState } from "react";
import { useT } from "../../i18n";
import { postAuthDecision } from "../../lib/sidecar";
import type { AuthRequest } from "./types";

export interface AuthAttentionItem {
  runId: string;
  conversationId: string;
  conversationLabel: string;
  auth: AuthRequest;
  port: number;
}

export function AuthAttentionQueue({
  items,
  onResolved,
}: {
  items: AuthAttentionItem[];
  onResolved: (item: AuthAttentionItem) => void;
}) {
  const t = useT();
  const [deciding, setDeciding] = useState<string | null>(null);

  if (items.length === 0) return null;

  async function decide(
    item: AuthAttentionItem,
    approved: boolean,
    choice?: "once" | "session" | "always" | "deny",
  ) {
    setDeciding(item.auth.requestId);
    try {
      await postAuthDecision(item.port, item.auth.requestId, approved, choice);
    } catch {
      // 超时或失败时 agent 会收到 timeout → False
    } finally {
      onResolved(item);
      setDeciding(null);
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex flex-col items-center justify-center gap-3 overflow-y-auto bg-black/40 py-8 backdrop-blur-sm">
      {items.map((item) => (
        <div
          key={item.auth.requestId}
          className="w-[340px] space-y-4 rounded-2xl border border-outline-variant/30 bg-surface-container p-5 shadow-xl"
        >
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <Terminal size={15} className="flex-shrink-0 text-warning" />
              <span className="text-xs font-bold uppercase tracking-widest text-on-surface-variant/70">
                {t("agent.auth_title")}
              </span>
            </div>
            <span className="max-w-[150px] truncate text-2xs text-on-surface-variant/50">
              {item.conversationLabel} · {item.runId.slice(0, 8)}
            </span>
          </div>
          <div className="space-y-1">
            <div className="text-xs text-on-surface-variant/50">
              {item.auth.name || t("agent.auth_desc")}
            </div>
            <div className="break-all rounded-lg bg-surface-container-low px-3 py-2 font-mono text-xs leading-relaxed text-on-surface/80">
              {item.auth.detail}
            </div>
          </div>
          {item.auth.mcp && (
            <div className="space-y-2 rounded-lg bg-surface-container-low px-3 py-2 text-2xs text-on-surface-variant/80">
              <div>
                {t("mcp.approval_tier_hint", {
                  tier: t(
                    item.auth.mcp.tier === "read"
                      ? "mcp.approval.tier_read"
                      : item.auth.mcp.tier === "write"
                        ? "mcp.approval.tier_write"
                        : "mcp.approval.tier_external",
                  ),
                  server: item.auth.mcp.serverName,
                  tool: item.auth.mcp.tool,
                })}
              </div>
              {item.auth.mcp.tier === "external" && <div>{t("mcp.approval.hint_external")}</div>}
              {item.auth.mcp.tier === "write" && <div>{t("mcp.approval.hint_write")}</div>}
            </div>
          )}
          {item.auth.mcp ? (
            <div className="flex flex-wrap justify-end gap-2">
              <button
                onClick={() => void decide(item, false, "deny")}
                disabled={deciding === item.auth.requestId}
                className="rounded-lg border border-outline-variant/40 px-3 py-1.5 text-xs text-on-surface-variant transition-colors hover:bg-surface-container-high disabled:opacity-40"
              >
                {t("agent.deny")}
              </button>
              <button
                onClick={() => void decide(item, true, "once")}
                disabled={deciding === item.auth.requestId}
                className="rounded-lg border border-primary/40 px-3 py-1.5 text-xs text-primary transition-colors hover:bg-primary/10 disabled:opacity-40"
              >
                {t("mcp.approval.once")}
              </button>
              {item.auth.mcp.allowSession && (
                <button
                  onClick={() => void decide(item, true, "session")}
                  disabled={deciding === item.auth.requestId}
                  className="rounded-lg border border-primary/40 px-3 py-1.5 text-xs text-primary transition-colors hover:bg-primary/10 disabled:opacity-40"
                >
                  {t("mcp.approval.session")}
                </button>
              )}
              {item.auth.mcp.allowAlways && (
                <button
                  onClick={() => void decide(item, true, "always")}
                  disabled={deciding === item.auth.requestId}
                  className="rounded-lg bg-primary px-3 py-1.5 text-xs text-on-primary transition-colors hover:opacity-90 disabled:opacity-40"
                >
                  {t("mcp.approval.always")}
                </button>
              )}
            </div>
          ) : (
          <div className="flex justify-end gap-2">
            <button
              onClick={() => void decide(item, false)}
              disabled={deciding === item.auth.requestId}
              className="rounded-lg border border-outline-variant/40 px-3 py-1.5 text-xs text-on-surface-variant transition-colors hover:bg-surface-container-high disabled:opacity-40"
            >
              {t("agent.deny")}
            </button>
            <button
              onClick={() => void decide(item, true)}
              disabled={deciding === item.auth.requestId}
              className="rounded-lg bg-primary px-3 py-1.5 text-xs text-on-primary transition-colors hover:opacity-90 disabled:opacity-40"
            >
              {deciding === item.auth.requestId ? t("agent.processing") : t("agent.approve")}
            </button>
          </div>
          )}
        </div>
      ))}
    </div>
  );
}
