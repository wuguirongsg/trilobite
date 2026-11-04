import { ArrowUp, Clock, X } from "lucide-react";
import { useT } from "../../i18n";
import type { PendingSend } from "./pendingSends";

interface Props {
  items: PendingSend[];
  onCancel: (id: string) => void;
  /** 恢复项（刷新前留下）需要用户显式确认才发送。 */
  onSendNow: (item: PendingSend) => void;
  compact?: boolean;
}

/**
 * 输入框上方的待发区。
 *
 * 只承载"已经提交、还没轮到发送"的消息：取消即丢弃，恢复项可显式发送。
 * 正常排队项不需要发送按钮——它在当前回合终态后会自动发出。
 */
export function PendingSendList({ items, onCancel, onSendNow, compact = false }: Props) {
  const t = useT();
  if (items.length === 0) return null;

  return (
    <div
      className={`mb-1.5 rounded-lg border border-outline-variant/25 bg-surface-container-low/60 ${
        compact ? "px-2 py-1.5" : "px-3 py-2"
      }`}
    >
      <div className="flex items-center gap-1.5 pb-1">
        <Clock size={11} className="text-on-surface-variant/50" />
        <span className="text-2xs font-medium text-on-surface-variant/60">
          {t("agent.pending_title")}
        </span>
        <span className="text-2xs text-on-surface-variant/30">·</span>
        <span className="truncate text-2xs text-on-surface-variant/40">
          {t("agent.pending_hint")}
        </span>
        <span className="ml-auto flex-shrink-0 text-2xs text-on-surface-variant/40">
          {items.length}
        </span>
      </div>
      <ul className="flex max-h-[132px] flex-col gap-1 overflow-y-auto">
        {items.map((item) => (
          <li
            key={item.id}
            className="group flex items-start gap-2 rounded-md bg-surface-container-lowest/80 px-2 py-1.5"
          >
            <span className="min-w-0 flex-1">
              <span className="block truncate text-xs text-on-surface/85">{item.text}</span>
              {(item.mentions.length > 0 || item.attachments.length > 0 || item.restored) && (
                <span className="mt-0.5 flex flex-wrap items-center gap-1.5 text-2xs text-on-surface-variant/45">
                  {item.mentions.length > 0 && <span>@{item.mentions.length}</span>}
                  {item.attachments.length > 0 && <span>📎 {item.attachments.length}</span>}
                  {item.restored && (
                    <span className="text-secondary/70">{t("agent.pending_restored")}</span>
                  )}
                </span>
              )}
            </span>
            {item.restored && (
              <button
                onClick={() => onSendNow(item)}
                className="flex flex-shrink-0 items-center gap-1 rounded px-1.5 py-0.5 text-2xs text-primary transition-colors hover:bg-primary/10"
              >
                <ArrowUp size={10} />
                {t("agent.pending_send")}
              </button>
            )}
            <button
              onClick={() => onCancel(item.id)}
              title={t("agent.pending_cancel")}
              aria-label={t("agent.pending_cancel")}
              className="flex-shrink-0 rounded p-0.5 text-on-surface-variant/40 transition-colors hover:bg-error/10 hover:text-error"
            >
              <X size={11} />
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}
