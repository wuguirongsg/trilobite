import { ChevronDown, Shield, ShieldAlert, ShieldCheck } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { useT } from "../../i18n";
import { api, type ApprovalMode } from "../../lib/tauri";
import { useAgentStore } from "../../stores/agentStore";

const MODES: ApprovalMode[] = ["user", "auto_review", "full"];

/**
 * 会话级执行审批档位选择器（三档）。
 *
 * 读写的是 Host 侧的会话配置，这里只负责显示与提交，不持有任何权限判断。
 * 档位在 run 开始时冻结，所以运行中切换只对下一轮生效——界面不暗示立即生效。
 */
export function ConversationApprovalSelector({
  placement = "down",
  conversationId,
  owner,
}: {
  placement?: "down" | "up";
  conversationId?: string | null;
  owner?: "main_agent" | "companion";
}) {
  const t = useT();
  const agentConversationId = useAgentStore((s) => s.selectedConversationId);
  const selectedConversationId =
    conversationId === undefined ? agentConversationId : conversationId;
  const [mode, setMode] = useState<ApprovalMode>("user");
  const [open, setOpen] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const ref = useRef<HTMLDivElement | null>(null);

  // 切对话或重连后校准：读不到就按最保守的 user 显示。
  useEffect(() => {
    const id = selectedConversationId;
    if (!id) {
      setMode("user");
      return;
    }
    let cancelled = false;
    void api
      .getConvApprovalMode(id, owner)
      .then((next) => {
        if (!cancelled) setMode(next);
      })
      .catch(() => {
        if (!cancelled) setMode("user");
      });
    return () => {
      cancelled = true;
    };
  }, [selectedConversationId, owner]);

  useEffect(() => {
    if (!open) return;
    const onDown = (e: PointerEvent) => {
      if (!ref.current?.contains(e.target as Node)) setOpen(false);
    };
    window.addEventListener("pointerdown", onDown);
    return () => window.removeEventListener("pointerdown", onDown);
  }, [open]);

  async function choose(next: ApprovalMode) {
    const id = selectedConversationId;
    if (!id || next === mode) {
      setOpen(false);
      return;
    }
    const previous = mode;
    setMode(next);
    setOpen(false);
    setError(null);
    try {
      const saved = await api.setConvApprovalMode(id, next, owner);
      setMode(saved);
    } catch (e) {
      // 保存失败要回滚显示：不能让界面假装已经切到更高权限。
      setMode(previous);
      setError(t("topbar.approval_save_failed"));
      console.error("set_conv_approval_mode failed:", e);
    }
  }

  const label =
    mode === "full"
      ? t("topbar.approval_label_full")
      : mode === "auto_review"
        ? t("topbar.approval_label_auto")
        : t("topbar.approval_label_user");
  const ModeIcon =
    mode === "full" ? ShieldAlert : mode === "auto_review" ? ShieldCheck : Shield;
  const iconClass =
    mode === "full"
      ? "text-error shrink-0"
      : mode === "auto_review"
        ? "text-secondary shrink-0"
        : "text-on-surface-variant shrink-0";

  return (
    <div className="relative" ref={ref}>
      <button
        type="button"
        className="flex items-center gap-1 px-1.5 py-1 rounded-md border border-outline-variant/30 bg-surface-container text-xs hover:border-primary/40 transition disabled:opacity-40 disabled:cursor-not-allowed"
        onClick={() => setOpen((v) => !v)}
        disabled={!selectedConversationId}
        title={t("topbar.approval_title")}
        aria-haspopup="menu"
        aria-expanded={open}
      >
        <ModeIcon size={12} className={iconClass} />
        <span className="text-[11px] truncate max-w-[120px] text-on-surface">{label}</span>
        <ChevronDown size={11} className="text-on-surface-variant/70 shrink-0" />
      </button>
      <span className="sr-only" role="status">
        {error ?? ""}
      </span>

      {open && (
        <div
          role="menu"
          className={`absolute right-0 z-50 w-[260px] rounded-md border border-outline-variant/40 bg-surface-container shadow-lg py-1 ${
            placement === "up" ? "bottom-full mb-1.5" : "top-full mt-1.5"
          }`}
        >
          <div className="px-2.5 py-1.5 text-[10px] uppercase tracking-wide text-on-surface-variant/60">
            {selectedConversationId
              ? t("topbar.approval_scope")
              : t("topbar.approval_no_conv")}
          </div>
          {MODES.map((m) => {
            const selected = m === mode;
            const desc =
              m === "full"
                ? t("topbar.approval_full_desc")
                : m === "auto_review"
                  ? t("topbar.approval_auto_desc")
                  : t("topbar.approval_user_desc");
            const name =
              m === "full"
                ? t("topbar.approval_name_full")
                : m === "auto_review"
                  ? t("topbar.approval_name_auto")
                  : t("topbar.approval_name_user");
            return (
              <button
                key={m}
                type="button"
                role="menuitemradio"
                aria-checked={selected}
                className={`w-full text-left px-3 py-1.5 transition ${
                  selected
                    ? "bg-primary/10 text-primary"
                    : "text-on-surface hover:bg-surface-container-high"
                }`}
                onClick={() => void choose(m)}
              >
                <div className="text-[11px] font-medium">
                  {selected ? "✓ " : ""}
                  {name}
                </div>
                <div className="text-[10px] leading-snug text-on-surface-variant/70">
                  {desc}
                </div>
              </button>
            );
          })}
          <div className="px-2.5 py-1.5 mt-1 border-t border-outline-variant/30 text-[10px] leading-snug text-on-surface-variant/60">
            {t("topbar.approval_note")}
          </div>
        </div>
      )}
    </div>
  );
}
