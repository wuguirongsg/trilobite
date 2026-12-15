import { useEffect, type ReactNode } from "react";
import { Pause, Play, Trash2, X } from "lucide-react";

import { useLocale, useT, type I18nKey, type TFunction } from "../../i18n";
import type { ScheduleItem } from "../settings/scheduleClient";
import { runBadgeClass, runStatusLabel } from "./runStatus";

/**
 * 日程详情正文。
 *
 * 「全部日程」的卡片展开区与日历里的弹层共用这一份：同一份数据渲染两遍很容易
 * 长歪（加了字段只补一处），所以这里只做复用容器，不写视图特有逻辑。
 */

export const AUTONOMY_KEY: Record<string, I18nKey> = {
  notify_only: "schedule.autonomy_notify_only",
  ask: "schedule.autonomy_ask",
  auto: "schedule.autonomy_auto",
};

/** 执行体：脚本 / 直接播报 / 智能体。历史值 remind 归入直接播报。 */
export function executionLabel(item: ScheduleItem, t: TFunction): string {
  if (item.action_kind === "script") return t("schedule.executor_script");
  if (item.instant || item.action_kind === "remind") return t("schedule.executor_announce");
  return t("schedule.executor_agent");
}

export function formatTs(seconds: number | null | undefined, locale: string): string {
  if (!seconds) return "-";
  return new Date(seconds * 1000).toLocaleString(locale, {
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function ScheduleDetail({
  item,
  busy,
  onAct,
  onOpenTrace,
}: {
  item: ScheduleItem;
  busy: boolean;
  onAct: (
    action: "pause" | "resume" | "run" | "delete",
    id: string | null,
  ) => Promise<void>;
  onOpenTrace: (chatRunId: string) => void;
}) {
  const t = useT();
  const locale = useLocale();
  const listSep = locale.startsWith("zh") ? "、" : ", ";
  return (
    <div className="space-y-3">
      <dl className="grid grid-cols-2 gap-x-4 gap-y-1.5 text-[11px] sm:grid-cols-3">
        <Meta label={t("schedule.meta_executor")} value={executionLabel(item, t)} />
        <Meta
          label={t("schedule.meta_autonomy")}
          value={AUTONOMY_KEY[item.autonomy] ? t(AUTONOMY_KEY[item.autonomy]) : item.autonomy}
        />
        <Meta
          label={t("schedule.meta_mode")}
          value={t(
            item.trigger_policy === "on_deadline"
              ? "schedule.mode_deadline"
              : "schedule.mode_ontime",
          )}
        />
        <Meta label={t("schedule.meta_timezone")} value={item.tz_local ?? item.tz} />
        <Meta
          label={t("schedule.meta_runs")}
          value={t("schedule.runs_count", { n: item.run_count })}
        />
        <Meta
          label={t("schedule.meta_window")}
          value={`${formatTs(item.not_before, locale)}${item.not_after ? ` → ${formatTs(item.not_after, locale)}` : ""}`}
        />
        {item.allowed_actions?.length ? (
          <Meta
            label={t("schedule.meta_allowlist")}
            value={item.allowed_actions.join(listSep)}
          />
        ) : null}
        <Meta
          label={t("schedule.meta_retry")}
          value={
            item.retryable
              ? t("schedule.retry_on", { n: item.retry_max })
              : t("schedule.retry_off")
          }
        />
      </dl>

      {item.interpretation ? (
        <p className="rounded-lg bg-surface-container px-3 py-2 text-[11px] leading-relaxed text-on-surface">
          {t("schedule.interpretation", { text: item.interpretation })}
        </p>
      ) : null}

      {item.execution_reason ? (
        <p className="rounded-lg bg-surface-container px-3 py-2 text-[11px] leading-relaxed text-on-surface-variant">
          {t("schedule.execution_reason", { text: item.execution_reason })}
        </p>
      ) : null}

      {item.retryable && item.retry_reason ? (
        <p className="rounded-lg bg-surface-container px-3 py-2 text-[11px] leading-relaxed text-on-surface-variant">
          {t("schedule.retry_reason", { text: item.retry_reason })}
        </p>
      ) : null}

      {item.instant && item.announce_text ? (
        <p className="rounded-lg bg-primary/5 px-3 py-2 text-[11px] leading-relaxed text-on-surface">
          {t("schedule.announce_text", { text: item.announce_text })}
        </p>
      ) : null}

      {item.action_kind === "script" && item.script_body ? (
        <pre className="max-h-48 overflow-auto rounded-lg bg-surface-container px-3 py-2 text-[11px] leading-relaxed text-on-surface-variant">
          {item.script_body}
        </pre>
      ) : null}

      {item.intent_text ? (
        <p className="rounded-lg bg-surface-container px-3 py-2 text-[11px] leading-relaxed text-on-surface-variant">
          {t("schedule.intent_text", { text: item.intent_text })}
        </p>
      ) : null}

      {item.recent_runs?.length ? (
        <ul className="space-y-1 text-[11px] text-on-surface-variant/70">
          {item.recent_runs.map((run, index) => (
            <li key={`${item.id}-run-${index}`} className="space-y-1">
              <div className="flex gap-2">
                <span className="w-32 shrink-0 tabular-nums">
                  {formatTs(run.planned_at, locale)}
                </span>
                <span className={`w-20 shrink-0 ${runBadgeClass(run)}`}>
                  {runStatusLabel(run, t)}
                </span>
                <span className="min-w-0 flex-1 truncate">{run.summary || run.outcome || "-"}</span>
                {run.chat_run_id ? (
                  <button
                    type="button"
                    onClick={() => onOpenTrace(run.chat_run_id as string)}
                    className="shrink-0 rounded px-1.5 py-0.5 text-[10px] text-primary/80 transition-colors hover:bg-primary/10"
                  >
                    {t("schedule.trace_open")}
                  </button>
                ) : null}
              </div>
              {/* 工具摘要只是没轨迹时的降级视图（历史记录没有 chat_run_id），
                  有轨迹就走「执行过程」看完整 ReAct 循环。 */}
              {!run.chat_run_id && run.tool_calls?.length ? (
                <ul className="ml-32 space-y-0.5 text-[10px] text-on-surface-variant/60">
                  {run.tool_calls.map((call, callIndex) => (
                    <li key={`${run.planned_at}-call-${callIndex}`} className="flex gap-1.5">
                      <span className={call.ok === false ? "text-error" : "text-primary/70"}>
                        {call.ok === false ? "×" : "·"}
                      </span>
                      <span className="shrink-0 font-medium">{call.name}</span>
                      <span className="min-w-0 truncate">{call.input || call.output || ""}</span>
                    </li>
                  ))}
                </ul>
              ) : null}
            </li>
          ))}
        </ul>
      ) : null}

      <div className="flex flex-wrap items-center gap-2">
        <ActionButton
          icon={<Play size={12} />}
          label={t("schedule.action_run")}
          disabled={busy}
          onClick={() => void onAct("run", item.id)}
        />
        {item.status === "paused" ? (
          <ActionButton
            icon={<Play size={12} />}
            label={t("schedule.action_resume")}
            disabled={busy}
            onClick={() => void onAct("resume", item.id)}
          />
        ) : (
          <ActionButton
            icon={<Pause size={12} />}
            label={t("schedule.action_pause")}
            disabled={busy || item.status === "done"}
            onClick={() => void onAct("pause", item.id)}
          />
        )}
        <ActionButton
          icon={<Trash2 size={12} />}
          label={t("schedule.action_delete")}
          disabled={busy}
          danger
          onClick={() => void onAct("delete", item.id)}
        />
      </div>
    </div>
  );
}

/** 日历里点标题弹出的详情层：复用列表展开区的同一份渲染。 */
export function ScheduleDetailModal({
  item,
  busy,
  onAct,
  onOpenTrace,
  onClose,
  escapeEnabled = true,
}: {
  item: ScheduleItem;
  busy: boolean;
  onAct: (
    action: "pause" | "resume" | "run" | "delete",
    id: string | null,
  ) => Promise<void>;
  onOpenTrace: (chatRunId: string) => void;
  onClose: () => void;
  /** 执行过程抽屉叠在上面时关掉：否则一次 Esc 会把两层一起关掉。 */
  escapeEnabled?: boolean;
}) {
  const t = useT();

  useEffect(() => {
    if (!escapeEnabled) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose, escapeEnabled]);

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/45 p-4"
      role="presentation"
      onClick={onClose}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label={item.title}
        className="max-h-[82vh] w-full max-w-[720px] overflow-y-auto rounded-xl border border-outline-variant/30 bg-surface shadow-2xl"
        onClick={(event) => event.stopPropagation()}
      >
        <header className="sticky top-0 flex items-center gap-2 border-b border-outline-variant/20 bg-surface px-4 py-3">
          <h2 className="min-w-0 flex-1 truncate text-sm font-semibold text-on-surface">
            {item.title}
          </h2>
          <button
            type="button"
            aria-label={t("common.close")}
            className="rounded-md p-1 text-on-surface-variant/60 transition-colors hover:bg-surface-container-high hover:text-on-surface"
            onClick={onClose}
          >
            <X size={14} />
          </button>
        </header>
        <div className="px-4 py-3">
          <ScheduleDetail item={item} busy={busy} onAct={onAct} onOpenTrace={onOpenTrace} />
        </div>
      </div>
    </div>
  );
}

function Meta({ label, value }: { label: string; value: string }) {
  return (
    <div className="min-w-0">
      <dt className="text-on-surface-variant/50">{label}</dt>
      <dd className="truncate text-on-surface">{value}</dd>
    </div>
  );
}

function ActionButton({
  icon,
  label,
  disabled,
  danger,
  onClick,
}: {
  icon: ReactNode;
  label: string;
  disabled?: boolean;
  danger?: boolean;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      disabled={disabled}
      onClick={onClick}
      className={`flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-[11px] transition-colors disabled:opacity-40 ${
        danger
          ? "border-error/30 text-error hover:bg-error/10"
          : "border-outline-variant/30 text-on-surface-variant hover:bg-surface-container-high"
      }`}
    >
      {icon}
      {label}
    </button>
  );
}
