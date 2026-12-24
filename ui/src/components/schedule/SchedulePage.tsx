import { useCallback, useEffect, useMemo, useState } from "react";
import {
  AlertTriangle,
  CalendarClock,
  ChevronDown,
  ChevronRight,
  RefreshCw,
} from "lucide-react";

import { useLocale, useT, type I18nKey } from "../../i18n";
import { SettingsTabShell } from "../settings/SettingsTabLayout";
import { ScheduleCalendar } from "./ScheduleCalendar";
import { ScheduleDetail, ScheduleDetailModal, executionLabel, formatTs } from "./ScheduleDetail";
import { ScheduleRunTrace } from "./ScheduleRunTrace";
import { runBadgeClass, runStatusLabel } from "./runStatus";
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

/* 详情渲染与 executionLabel/formatTs 移到 ScheduleDetail.tsx：列表展开区与
   日历弹层共用同一份，避免两处各写一遍后长歪。 */

/** 运行记录状态。「被打断」与「执行报错」都是 failed，靠 outcome 区分。 */
export function SchedulePage() {
  const t = useT();
  const [data, setData] = useState<ScheduleOverview | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [expanded, setExpanded] = useState<Record<string, boolean>>({});
  const [view, setView] = useState<"active" | "history">("active");
  // 默认给日历：用户要的是「什么时候跑过、什么时候还要跑」，列表是管理入口。
  const [mode, setMode] = useState<"calendar" | "list">("calendar");
  const [traceRunId, setTraceRunId] = useState<string | null>(null);
  // 日历里点日程标题弹详情：按 id 回查 overview 里的同一份 ScheduleItem，
  // 不额外请求，也不在日历 payload 里重复一份详情字段。
  const [detailId, setDetailId] = useState<string | null>(null);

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

  const detailItem = useMemo(() => {
    if (!detailId) return null;
    const pool: ScheduleItem[] = [...(data?.schedules ?? []), ...(data?.history ?? [])];
    return pool.find((item) => item.id === detailId) ?? null;
  }, [data, detailId]);

  // 轨迹面板要看「这条日程自己的对话线程」：由 chat_run_id 反查它属于哪条日程。
  const traceScheduleId = useMemo(() => {
    if (!traceRunId) return undefined;
    const pool: ScheduleItem[] = [...(data?.schedules ?? []), ...(data?.history ?? [])];
    return pool.find((item) =>
      (item.recent_runs ?? []).some((run) => run.chat_run_id === traceRunId),
    )?.id;
  }, [data, traceRunId]);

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
            <div className="flex shrink-0 items-center gap-0.5 rounded-lg bg-surface-container-high/60 p-0.5">
              {(["calendar", "list"] as const).map((key) => (
                <button
                  key={key}
                  type="button"
                  onClick={() => setMode(key)}
                  className={`rounded-md px-2.5 py-1 text-[11px] transition-colors ${
                    mode === key
                      ? "bg-surface text-on-surface shadow-sm"
                      : "text-on-surface-variant/60 hover:text-on-surface"
                  }`}
                >
                  {t(key === "calendar" ? "schedule.view_calendar" : "schedule.view_list")}
                </button>
              ))}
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

      {mode === "calendar" ? (
        <ScheduleCalendar onOpenTrace={setTraceRunId} onOpenDetail={setDetailId} />
      ) : (
        <>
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
        </>
      )}
        </SettingsTabShell>
      </div>

      {traceRunId ? (
        <ScheduleRunTrace
          runId={traceRunId}
          scheduleId={traceScheduleId}
          onClose={() => setTraceRunId(null)}
        />
      ) : null}

      {detailItem ? (
        <ScheduleDetailModal
          item={detailItem}
          busy={busy === detailItem.id}
          onAct={act}
          onOpenTrace={setTraceRunId}
          onClose={() => setDetailId(null)}
          escapeEnabled={traceRunId === null}
        />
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
  const statusKey = STATUS_KEY[item.status] ?? STATUS_KEY.active;
  const statusClass = STATUS_STYLE[item.status] ?? STATUS_STYLE.active;
  const last = item.recent_runs?.[0];
  // 卡片收起时也要能直接点开执行过程：只放在展开区里，用户会以为没有入口。
  const traceTarget =
    item.recent_runs?.find((run) => run.chat_run_id)?.chat_run_id ?? null;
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
        <div className="border-t border-outline-variant/20 px-4 py-3">
          <ScheduleDetail item={item} busy={busy} onAct={onAct} onOpenTrace={onOpenTrace} />
        </div>
      ) : null}
    </div>
  );
}

/* Meta / ActionButton / formatTs 已随详情渲染一并搬到 ScheduleDetail.tsx。 */
