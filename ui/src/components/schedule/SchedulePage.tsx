import { useCallback, useEffect, useMemo, useState } from "react";
import {
  AlertTriangle,
  CalendarClock,
  ChevronDown,
  ChevronRight,
  Pause,
  Play,
  RefreshCw,
  Trash2,
} from "lucide-react";

import { useLocale, useT, type I18nKey, type TFunction } from "../../i18n";
import { SettingsTabShell } from "../settings/SettingsTabLayout";
import { ScheduleRunTrace } from "./ScheduleRunTrace";
import {
  scheduleCommand,
  scheduleOverview,
  type ScheduleItem,
  type ScheduleOverview,
  type ScheduleRunLog,
} from "../settings/scheduleClient";

const GROUPS = [
  { id: "overdue", labelKey: "schedule.group_overdue" },
  { id: "today", labelKey: "schedule.group_today" },
  { id: "tomorrow", labelKey: "schedule.group_tomorrow" },
  { id: "week", labelKey: "schedule.group_week" },
  { id: "later", labelKey: "schedule.group_later" },
  { id: "unscheduled", labelKey: "schedule.group_unscheduled" },
] as const;

type GroupId = (typeof GROUPS)[number]["id"];

function groupOf(item: ScheduleItem): GroupId {
  if (item.is_overdue) return "overdue";
  const fire = item.next_fire_at;
  if (!fire) return "unscheduled";
  const now = new Date();
  const startOfToday = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
  const target = fire * 1000;
  if (target < startOfToday + 86_400_000) return "today";
  if (target < startOfToday + 2 * 86_400_000) return "tomorrow";
  if (target < startOfToday + 7 * 86_400_000) return "week";
  return "later";
}

/** 徽章配色按状态固定，文案走 i18n：状态是数据，不该把中文钉在常量里。 */
const STATUS_STYLE: Record<string, string> = {
  active: "text-primary bg-primary/10 border-primary/20",
  paused: "text-on-surface-variant bg-surface-container-high border-outline-variant/30",
  done: "text-on-surface-variant/60 bg-surface-container border-outline-variant/20",
  missed: "text-error bg-error/10 border-error/20",
};

const STATUS_KEY: Record<string, I18nKey> = {
  active: "schedule.status_active",
  paused: "schedule.status_paused",
  done: "schedule.status_done",
  missed: "schedule.status_missed",
};

const AUTONOMY_KEY: Record<string, I18nKey> = {
  notify_only: "schedule.autonomy_notify_only",
  ask: "schedule.autonomy_ask",
  auto: "schedule.autonomy_auto",
};

/** 执行体：脚本 / 直接播报 / 智能体。历史值 remind 归入直接播报。 */
function executionLabel(item: ScheduleItem, t: TFunction): string {
  if (item.action_kind === "script") return t("schedule.executor_script");
  if (item.instant || item.action_kind === "remind") return t("schedule.executor_announce");
  return t("schedule.executor_agent");
}

/** 运行记录状态。「被打断」与「执行报错」都是 failed，靠 outcome 区分。 */
const RUN_STATUS_KEY: Record<string, I18nKey> = {
  success: "schedule.run_status_success",
  late: "schedule.run_status_late",
  failed: "schedule.run_status_failed",
  blocked: "schedule.run_status_blocked",
  skipped_busy: "schedule.run_status_skipped_busy",
  missed: "schedule.run_status_missed",
};

function runStatusLabel(run: ScheduleRunLog, t: TFunction): string {
  if (run.status === "failed" && run.outcome === "interrupted") {
    return t("schedule.run_status_interrupted");
  }
  const key = RUN_STATUS_KEY[run.status];
  return key ? t(key) : run.status;
}

function runBadgeClass(run: ScheduleRunLog): string {
  if (run.status === "failed" || run.status === "blocked") return "text-error";
  if (run.status === "success") return "text-primary/80";
  return "text-on-surface-variant/55";
}

export function SchedulePage() {
  const t = useT();
  const [data, setData] = useState<ScheduleOverview | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [expanded, setExpanded] = useState<Record<string, boolean>>({});
  const [view, setView] = useState<"active" | "history">("active");
  const [traceRunId, setTraceRunId] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const next = await scheduleOverview();
      setData(next);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  }, []);

  useEffect(() => {
    void load();
    const timer = window.setInterval(() => void load(), 30_000);
    return () => window.clearInterval(timer);
  }, [load]);

  const act = useCallback(
    async (action: "pause" | "resume" | "run" | "delete" | "enabled", id: string | null, body?: Record<string, unknown>) => {
      setBusy(id ?? action);
      try {
        await scheduleCommand(action, id, body);
        await load();
      } catch (err) {
        setError(err instanceof Error ? err.message : String(err));
      } finally {
        setBusy(null);
      }
    },
    [load],
  );

  const grouped = useMemo(() => {
    const map = new Map<GroupId, ScheduleItem[]>();
    for (const item of data?.schedules ?? []) {
      // 已经在「需要你处理」里点名过，时间轴再列一次会让同一件事看着像两个问题。
      if (item.needs_attention || item.status === "missed") continue;
      const key = groupOf(item);
      const list = map.get(key) ?? [];
      list.push(item);
      map.set(key, list);
    }
    for (const list of map.values()) {
      list.sort((a, b) => (a.next_fire_at ?? Number.MAX_SAFE_INTEGER) - (b.next_fire_at ?? Number.MAX_SAFE_INTEGER));
    }
    return map;
  }, [data]);

  const attention = (data?.schedules ?? []).filter((item) => item.needs_attention || item.status === "missed");

  return (
    <div className="schedule-page h-full overflow-y-auto bg-background">
      <div className="mx-auto w-full max-w-[1080px] px-8 py-8">
        <SettingsTabShell>
          <header className="flex flex-wrap items-start justify-between gap-4">
            <div className="min-w-0">
              <h1 className="text-xl font-semibold tracking-tight text-on-surface">
                {t("schedule.title")}
              </h1>
              <p className="mt-1 max-w-2xl text-xs leading-relaxed text-on-surface-variant/60">
                {t("schedule.description")}
              </p>
            </div>
            <button
              type="button"
              className="flex shrink-0 items-center gap-1.5 rounded-lg border border-outline-variant/30 px-2.5 py-1.5 text-xs text-on-surface-variant transition-colors hover:bg-surface-container-high disabled:opacity-40"
              onClick={() => void load()}
              disabled={busy === "refresh"}
            >
              <RefreshCw size={12} className={busy === "refresh" ? "animate-spin" : ""} />
              {t("schedule.refresh")}
            </button>
          </header>

      {error ? (
        <div className="flex items-start gap-2 rounded-lg border border-error/30 bg-error/5 px-3 py-2 text-xs text-error">
          <AlertTriangle size={14} className="mt-0.5 shrink-0" />
          <span className="break-all">{error}</span>
        </div>
      ) : null}

      <section className="flex flex-wrap items-center gap-3 rounded-xl border border-outline-variant/25 px-4 py-3">
        <label className="flex items-center gap-2 text-xs text-on-surface">
          <input
            type="checkbox"
            checked={data?.enabled ?? true}
            onChange={(event) => void act("enabled", null, { enabled: event.target.checked })}
            className="h-3.5 w-3.5 accent-primary"
          />
          {t("schedule.enable")}
        </label>
        <span className="text-[11px] text-on-surface-variant/50">
          {t(data?.status?.running ? "schedule.loop_running" : "schedule.loop_stopped")}
          {data?.status?.last_error
            ? ` · ${t("schedule.last_error", { error: data.status.last_error })}`
            : ""}
        </span>
        <div className="ml-auto flex items-center gap-3">
          <div className="flex items-center gap-0.5 rounded-lg bg-surface-container-high/60 p-0.5">
            {(["active", "history"] as const).map((key) => (
              <button
                key={key}
                type="button"
                onClick={() => setView(key)}
                className={`rounded-md px-2.5 py-1 text-[11px] transition-colors ${
                  view === key
                    ? "bg-surface text-on-surface shadow-sm"
                    : "text-on-surface-variant/60 hover:text-on-surface"
                }`}
              >
                {key === "active" ? t("schedule.view_active") : t("schedule.view_history")}
                {key === "history" && (data?.history.length ?? 0) > 0 ? ` ${data?.history.length}` : ""}
              </button>
            ))}
          </div>
          <div className="flex items-center gap-4 text-[11px] text-on-surface-variant">
            <span>{t("schedule.stat_today", { n: data?.stats.today ?? 0 })}</span>
            <span>{t("schedule.stat_blocked", { n: data?.stats.blocked ?? 0 })}</span>
            <span>{t("schedule.stat_missed", { n: data?.stats.missed ?? 0 })}</span>
          </div>
        </div>
      </section>

      {view === "active" && attention.length > 0 ? (
        <section className="space-y-2">
          <h3 className="flex items-center gap-1.5 text-sm font-semibold text-error">
            <AlertTriangle size={14} /> {t("schedule.needs_attention")}
          </h3>
          {attention.map((item) => (
            <ScheduleCard
              key={`attention-${item.id}`}
              item={item}
              expanded={!!expanded[item.id]}
              busy={busy === item.id}
              onToggle={() => setExpanded((prev) => ({ ...prev, [item.id]: !prev[item.id] }))}
              onAct={act}
              onOpenTrace={setTraceRunId}
            />
          ))}
        </section>
      ) : null}

      {view === "history" ? (
        <HistoryList
          items={data?.history ?? []}
          runs={data?.recent_runs ?? []}
          onDelete={(id) => void act("delete", id)}
          onOpenTrace={setTraceRunId}
        />
      ) : null}

      {view === "active" && data && data.schedules.length === 0 ? (
        <section className="rounded-xl border border-dashed border-outline-variant/40 px-5 py-8 text-center">
          <CalendarClock size={22} className="mx-auto mb-3 text-on-surface-variant/40" />
          <p className="text-sm text-on-surface">{t("schedule.empty_title")}</p>
          <p className="mx-auto mt-2 max-w-md text-xs leading-relaxed text-on-surface-variant/60">
            {t("schedule.empty_hint")}
          </p>
        </section>
      ) : null}

      {GROUPS.map((group) => {
        if (view !== "active") return null;
        const items = grouped.get(group.id) ?? [];
        if (items.length === 0) return null;
        return (
          <section key={group.id} className="space-y-2">
            <h3 className="text-sm font-semibold text-on-surface">{t(group.labelKey)}</h3>
            <div className="space-y-2">
              {items.map((item) => (
                <ScheduleCard
                  key={item.id}
                  item={item}
                  expanded={!!expanded[item.id]}
                  busy={busy === item.id}
                  onToggle={() => setExpanded((prev) => ({ ...prev, [item.id]: !prev[item.id] }))}
                  onAct={act}
                  onOpenTrace={setTraceRunId}
                />
              ))}
            </div>
          </section>
        );
      })}
        </SettingsTabShell>
      </div>

      {traceRunId ? (
        <ScheduleRunTrace runId={traceRunId} onClose={() => setTraceRunId(null)} />
      ) : null}
    </div>
  );
}

function HistoryList({
  items,
  runs,
  onDelete,
  onOpenTrace,
}: {
  items: ScheduleItem[];
  runs: ScheduleRunLog[];
  onDelete: (id: string) => void;
  onOpenTrace: (chatRunId: string) => void;
}) {
  const t = useT();
  const locale = useLocale();
  if (items.length === 0 && runs.length === 0) {
    return (
      <section className="rounded-xl border border-dashed border-outline-variant/40 px-5 py-8 text-center">
        <CalendarClock size={22} className="mx-auto mb-3 text-on-surface-variant/40" />
        <p className="text-sm text-on-surface">{t("schedule.history_empty_title")}</p>
        <p className="mx-auto mt-2 max-w-md text-xs leading-relaxed text-on-surface-variant/60">
          {t("schedule.history_empty_hint")}
        </p>
      </section>
    );
  }
  return (
    <div className="space-y-6">
      {items.length ? (
    <section className="space-y-2">
      <h3 className="text-sm font-semibold text-on-surface">{t("schedule.history_title")}</h3>
      {items.map((item) => {
        const lastRun = item.recent_runs?.[0];
        const when = lastRun?.finished_at ?? lastRun?.planned_at ?? null;
        // 已结束的日程条目本身也要有轨迹入口：只在下方「运行流水」里给按钮，
        // 用户从条目上看就是「没有入口」。
        const traceTarget =
          item.recent_runs?.find((run) => run.chat_run_id)?.chat_run_id ?? null;
        return (
          <div
            key={item.id}
            className="rounded-xl border border-outline-variant/25 bg-surface-container-low/40 px-4 py-3"
          >
            <div className="flex items-start justify-between gap-3">
              <div className="min-w-0">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="truncate text-sm text-on-surface">{item.title}</span>
                  <span className="rounded-md bg-surface-container-high/70 px-1.5 py-0.5 text-[10px] text-on-surface-variant/70">
                    {t(item.status === "missed" ? "schedule.status_missed" : "schedule.status_done")}
                  </span>
                  <span className="text-[10px] text-on-surface-variant/50">
                    {executionLabel(item, t)}
                  </span>
                </div>
                <p className="mt-1.5 text-xs text-on-surface-variant/60">
                  {when
                    ? t("schedule.executed_at", { time: formatTs(when, locale) })
                    : t("schedule.not_executed")}
                  {lastRun?.summary ? ` · ${lastRun.summary}` : ""}
                </p>
                {item.human_readable ? (
                  <p className="mt-1 text-[11px] text-on-surface-variant/45">{item.human_readable}</p>
                ) : null}
              </div>
              <div className="flex shrink-0 items-center gap-2">
                {traceTarget ? (
                  <button
                    type="button"
                    onClick={() => onOpenTrace(traceTarget)}
                    className="rounded-md border border-outline-variant/30 px-2 py-1 text-[10px] text-primary/85 transition-colors hover:bg-primary/10"
                  >
                    {t("schedule.trace_open")}
                  </button>
                ) : null}
                <button
                  type="button"
                  onClick={() => onDelete(item.id)}
                  className="rounded-lg px-2 py-1 text-xs text-on-surface-variant/50 transition-colors hover:bg-error/10 hover:text-error"
                >
                  {t("schedule.action_delete")}
                </button>
              </div>
            </div>
          </div>
        );
      })}
    </section>
      ) : null}

      {runs.length ? (
        <section className="space-y-2">
          <h3 className="text-sm font-semibold text-on-surface">{t("schedule.runs_title")}</h3>
          <p className="text-[11px] text-on-surface-variant/50">{t("schedule.runs_hint")}</p>
          <div className="divide-y divide-outline-variant/15 overflow-hidden rounded-xl border border-outline-variant/25 bg-surface-container-low/40">
            {runs.map((run) => (
              <div
                key={run.run_id}
                className="flex flex-wrap items-baseline gap-x-3 gap-y-1 px-4 py-2.5"
              >
                <span className="w-32 shrink-0 tabular-nums text-[11px] text-on-surface-variant/55">
                  {formatTs(run.finished_at ?? run.planned_at, locale)}
                </span>
                <span className={`shrink-0 text-[11px] ${runBadgeClass(run)}`}>
                  {runStatusLabel(run, t)}
                </span>
                <span className="min-w-0 flex-1 truncate text-xs text-on-surface-variant/75">
                  {run.summary || "-"}
                </span>
                <span className="shrink-0 text-[11px] text-on-surface-variant/45">
                  {run.schedule_title}
                  {run.attempt > 1 ? ` · ${t("schedule.run_attempt", { n: run.attempt })}` : ""}
                </span>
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
            ))}
          </div>
        </section>
      ) : null}
    </div>
  );
}

function ScheduleCard({
  item,
  expanded,
  busy,
  onToggle,
  onAct,
  onOpenTrace,
}: {
  item: ScheduleItem;
  expanded: boolean;
  busy: boolean;
  onToggle: () => void;
  onAct: (action: "pause" | "resume" | "run" | "delete", id: string | null) => Promise<void>;
  onOpenTrace: (chatRunId: string) => void;
}) {
  const t = useT();
  const locale = useLocale();
  const statusKey = STATUS_KEY[item.status] ?? STATUS_KEY.active;
  const statusClass = STATUS_STYLE[item.status] ?? STATUS_STYLE.active;
  const last = item.recent_runs?.[0];
  // 卡片收起时也要能直接点开执行过程：只放在展开区里，用户会以为没有入口。
  const traceTarget =
    item.recent_runs?.find((run) => run.chat_run_id)?.chat_run_id ?? null;
  const listSep = locale.startsWith("zh") ? "、" : ", ";
  return (
    <div className="rounded-xl border border-outline-variant/25 transition-colors hover:border-outline-variant/40">
      <div className="flex items-start gap-2 px-4 py-3">
        <button type="button" onClick={onToggle} className="flex min-w-0 flex-1 items-start gap-2 text-left">
        <span className="mt-0.5 text-on-surface-variant/50">
          {expanded ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
        </span>
        <span className="min-w-0 flex-1">
          <span className="flex flex-wrap items-center gap-2">
            <span className="truncate text-sm font-medium text-on-surface">{item.title}</span>
            <span className={`rounded border px-1.5 py-0.5 text-[10px] ${statusClass}`}>{t(statusKey)}</span>
            <span className="rounded border border-outline-variant/30 px-1.5 py-0.5 text-[10px] text-on-surface-variant/70">
              {executionLabel(item, t)}
            </span>
          </span>
          <span className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-on-surface-variant/60">
            <span>{item.human_readable}</span>
            {item.next_fire_local ? (
              <span>{t("schedule.next_fire", { time: item.next_fire_local })}</span>
            ) : null}
            {last ? (
              <span>{t("schedule.last_run", { summary: last.summary || last.status })}</span>
            ) : null}
          </span>
        </span>
        </button>
        {traceTarget ? (
          <button
            type="button"
            onClick={() => onOpenTrace(traceTarget)}
            className="mt-1 shrink-0 rounded-md border border-outline-variant/30 px-2 py-0.5 text-[10px] text-primary/85 transition-colors hover:bg-primary/10"
          >
            {t("schedule.trace_open")}
          </button>
        ) : null}
      </div>

      {expanded ? (
        <div className="space-y-3 border-t border-outline-variant/20 px-4 py-3">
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
                    <span className="w-32 shrink-0 tabular-nums">{formatTs(run.planned_at, locale)}</span>
                    <span className="w-16 shrink-0">{run.status}</span>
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
      ) : null}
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
  icon: React.ReactNode;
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

function formatTs(seconds: number | null | undefined, locale: string): string {
  if (!seconds) return "-";
  return new Date(seconds * 1000).toLocaleString(locale, {
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}
