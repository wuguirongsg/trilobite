import { Terminal } from "lucide-react";
import { useState } from "react";
import { useT } from "../../i18n";
import { postAuthDecision } from "../../lib/sidecar";
import type { AuthRequest } from "./types";

// ── 授权弹窗 ──────────────────────────────────────────────────

export function AuthDialog({
  auth,
  port,
  onDone,
}: {
  auth: AuthRequest;
  port: number;
  onDone: () => void;
}) {
  const t = useT();
  const [deciding, setDeciding] = useState(false);

  async function decide(approved: boolean) {
    setDeciding(true);
    try {
      await postAuthDecision(port, auth.requestId, approved);
    } catch {
      // 超时或失败时 agent 会收到 timeout → False
    } finally {
      onDone();
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 backdrop-blur-sm">
      <div className="bg-surface-container rounded-2xl shadow-xl border border-outline-variant/30 w-[340px] p-5 space-y-4">
        <div className="flex items-center gap-2">
          <Terminal size={15} className="text-warning flex-shrink-0" />
          <span className="text-xs font-bold uppercase tracking-widest text-on-surface-variant/70">
            {t("agent.auth_title")}
          </span>
        </div>
        <div className="space-y-1">
          <div className="text-xs text-on-surface-variant/50">{t("agent.auth_desc")}</div>
          <div className="bg-surface-container-low rounded-lg px-3 py-2 text-xs font-mono text-on-surface/80 break-all leading-relaxed">
            {auth.detail}
          </div>
        </div>
        <div className="flex gap-2 justify-end">
          <button
            onClick={() => void decide(false)}
            disabled={deciding}
            className="px-3 py-1.5 text-xs rounded-lg border border-outline-variant/40 text-on-surface-variant hover:bg-surface-container-high disabled:opacity-40 transition-colors"
          >
            {t("agent.deny")}
          </button>
          <button
            onClick={() => void decide(true)}
            disabled={deciding}
            className="px-3 py-1.5 text-xs rounded-lg bg-primary text-on-primary hover:opacity-90 disabled:opacity-40 transition-colors"
          >
            {deciding ? t("agent.processing") : t("agent.approve")}
          </button>
        </div>
      </div>
    </div>
  );
}
