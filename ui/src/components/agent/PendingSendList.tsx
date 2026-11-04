import { ArrowUp, Clock, Info, X, Zap } from "lucide-react";
import { useT } from "../../i18n";
import type { PendingSend } from "./pendingSends";

interface Props {
  items: PendingSend[];
  onCancel: (id: string) => void;
  /** 「立即发送」：restored 项用它确认发送，普通项用它中断当前回合重开。 */
  onSendNow: (item: PendingSend) => void;
  /** 中断后的一次性说明；为空时不占位。 */
  notice?: string | null;
  compact?: boolean;
}

export function PendingSendList({ items, onCancel, onSendNow, notice, compact = false }: Props) {
  const t = useT();
  if (items.length === 0 && !notice) return null;
  return (
    <div className={`mb-1.5 rounded-lg border border-outline-variant/25 bg-surface-container-low/60 ${compact ? "px-2 py-1.5" : "px-3 py-2"}`}>
      <div className="flex items-center gap-1.5 pb-1">
        <Clock size={11} className="text-on-surface-variant/50" />
        <span className="text-2xs font-medium text-on-surface-variant/60">{t("agent.pending_title")}</span>
        <span className="text-2xs text-on-surface-variant/35">·</span>
        <span className="text-2xs text-on-surface-variant/40">{t("agent.pending_hint")}</span>
        {items.length > 0 && (
          <span className="ml-auto text-2xs text-on-surface-variant/40">{items.length}</span>
        )}
      </div>
      {notice && (
        <div className="mb-1 flex items-start gap-1.5 rounded-md bg-secondary/10 px-2 py-1 text-2xs leading-relaxed text-secondary">
          <Info size={11} className="mt-0.5 shrink-0" />
          <span>{notice}</span>
        </div>
      )}
      {items.length > 0 && (
        <ul className="max-h-[132px] overflow-y-auto flex flex-col gap-1">
          {items.map((item) => (
            <li key={item.id} className="group flex items-start gap-2 rounded-md bg-surface-container-lowest/80 px-2 py-1.5">
              <span className="min-w-0 flex-1">
                <span className="block truncate text-xs text-on-surface/85">{item.text}</span>
                {(item.mentions.length > 0 || item.attachments.length > 0 || item.restored) && (
                  <span className="mt-0.5 flex flex-wrap items-center gap-1 text-2xs text-on-surface-variant/45">
                    {item.mentions.length > 0 && <span>@{item.mentions.length}</span>}
                    {item.attachments.length > 0 && <span>📎 {item.attachments.length}</span>}
                    {item.restored && <span className="text-secondary/70">{t("agent.pending_restored")}</span>}
                  </span>
                )}
              </span>
              <button
                onClick={() => onSendNow(item)}
                title={item.restored ? t("agent.pending_send") : t("agent.pending_send_now")}
                aria-label={item.restored ? t("agent.pending_send") : t("agent.pending_send_now")}
                className="flex shrink-0 items-center gap-1 rounded px-1.5 py-0.5 text-2xs text-primary transition-colors hover:bg-primary/10"
              >
                {item.restored ? <ArrowUp size={10} /> : <Zap size={10} />}
                {item.restored ? t("agent.pending_send") : t("agent.pending_send_now")}
              </button>
              <button
                onClick={() => onCancel(item.id)}
                title={t("agent.pending_cancel")}
                aria-label={t("agent.pending_cancel")}
                className="shrink-0 rounded p-0.5 text-on-surface-variant/40 transition-colors hover:bg-error/10 hover:text-error"
              >
                <X size={11} />
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
