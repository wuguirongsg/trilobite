import { useCallback, useEffect, useMemo, useState } from "react";
import { AlertTriangle, ChevronLeft, ChevronRight } from "lucide-react";

import { useLocale, useT, type TFunction } from "../../i18n";
import {
  scheduleCalendar,
  type ScheduleCalendarPayload,
  type ScheduleCalendarPlan,
  type ScheduleRunLog,
} from "../settings/scheduleClient";
import { runBadgeClass, runDotClass, runStatusLabel } from "./runStatus";

type Scope = "month" | "week" | "day";

const DAY_SECONDS = 86_400;
/** 月视图固定 6 行：行高变化会让「翻页」看着像布局在跳。 */
const MONTH_CELLS = 42;

function startOfDay(date: Date): Date {
  return new Date(date.getFullYear(), date.getMonth(), date.getDate());
}

function addDays(date: Date, days: number): Date {
  return new Date(date.getFullYear(), date.getMonth(), date.getDate() + days);
}

/** 周一是一周起点：用户说「未来一周」时，周日是收尾而不是开头。 */
function startOfWeek(date: Date): Date {
  const base = startOfDay(date);
  return addDays(base, -((base.getDay() + 6) % 7));
}

function keyOf(date: Date): string {
  const month = `${date.getMonth() + 1}`.padStart(2, "0");
  const day = `${date.getDate()}`.padStart(2, "0");
  return `${date.getFullYear()}-${month}-${day}`;
}

function keyOfTs(seconds: number): string {
  return keyOf(new Date(seconds * 1000));
}

function rangeOf(anchor: Date, scope: Scope): { start: Date; end: Date; days: Date[] } {
  if (scope === "day") {
    const day = startOfDay(anchor);
    return { start: day, end: day, days: [day] };
  }
  if (scope === "week") {
    const start = startOfWeek(anchor);
    const days = Array.from({ length: 7 }, (_, index) => addDays(start, index));
    return { start, end: days[6], days };
  }
  const first = new Date(anchor.getFullYear(), anchor.getMonth(), 1);
  const start = startOfWeek(first);
  const days = Array.from({ length: MONTH_CELLS }, (_, index) => addDays(start, index));
  return { start, end: days[MONTH_CELLS - 1], days };
}

type DayBucket = { plans: ScheduleCalendarPlan[]; runs: ScheduleRunLog[] };

/** 时间轴刻度：0–24 点、每两小时一格，日视图与周视图共用同一组刻度。 */
const SLOT_HOURS = 2;
const SLOT_COUNT = 24 / SLOT_HOURS;

type TimelineEvent = {
  key: string;
  /** 触发时刻（秒）。计划用 at，运行记录用 planned_at：同一根轴才对得齐。 */
  at: number;
  schedule_id: string;
  title: string;
  plan?: ScheduleCalendarPlan;
  run?: ScheduleRunLog;
};

function slotOf(atSeconds: number): number {
  const hour = new Date(atSeconds * 1000).getHours();
  return Math.min(SLOT_COUNT - 1, Math.max(0, Math.floor(hour / SLOT_HOURS)));
}

/** 刻度不随 locale 变：日历里 08–10 在哪里都是这个含义。 */
function slotLabel(index: number): string {
  const pad = (hour: number) => `${hour}`.padStart(2, "0");
  return `${pad(index * SLOT_HOURS)}–${pad((index + 1) * SLOT_HOURS)}`;
}

function groupBySlot(events: TimelineEvent[]): Map<number, TimelineEvent[]> {
  const map = new Map<number, TimelineEvent[]>();
  // events 已按时刻升序，同格内顺序因此天然正确。
  for (const event of events) {
    const index = slotOf(event.at);
    const list = map.get(index);
    if (list) list.push(event);
    else map.set(index, [event]);
  }
  return map;
}

export function ScheduleCalendar({
  onOpenTrace,
  onOpenDetail,
}: {
  onOpenTrace: (chatRunId: string) => void;
  onOpenDetail: (scheduleId: string) => void;
}) {
  const t = useT();
  const locale = useLocale();
  const [scope, setScope] = useState<Scope>("month");
  const [anchor, setAnchor] = useState<Date>(() => startOfDay(new Date()));
  const [selected, setSelected] = useState<string>(() => keyOf(new Date()));
  const [payload, setPayload] = useState<ScheduleCalendarPayload | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [reloadKey, setReloadKey] = useState(0);

  const range = useMemo(() => rangeOf(anchor, scope), [anchor, scope]);

  useEffect(() => {
    let cancelled = false;
    const start = range.start.getTime() / 1000;
    const end = range.end.getTime() / 1000 + (DAY_SECONDS - 1);
    scheduleCalendar(start, end)
      .then((next) => {
        if (cancelled) return;
        setPayload(next);
        setError(null);
      })
      .catch((err) => {
        if (!cancelled) setError(err instanceof Error ? err.message : String(err));
      });
    return () => {
      cancelled = true;
    };
  }, [range, reloadKey]);

  // 调度本身每 30 秒走一步，日历不该比它更慢，否则刚跑完的一轮看不见。
  useEffect(() => {
    const timer = window.setInterval(() => setReloadKey((n) => n + 1), 30_000);
    return () => window.clearInterval(timer);
  }, []);

  // 计划与运行记录先并成一根时间轴，再按天/按刻度分组：日视图与周视图都读它，
  // 月视图的格子也从它派生，避免三处各自拼一遍数据。
  const timeline = useMemo(() => {
    const map = new Map<string, TimelineEvent[]>();
    const push = (key: string, event: TimelineEvent) => {
      const list = map.get(key);
      if (list) list.push(event);
      else map.set(key, [event]);
    };
    for (const plan of payload?.planned ?? []) {
      push(keyOfTs(plan.at), {
        key: `plan-${plan.schedule_id}-${plan.at}`,
        at: plan.at,
        schedule_id: plan.schedule_id,
        title: plan.title,
        plan,
      });
    }
    for (const run of payload?.runs ?? []) {
      push(keyOfTs(run.planned_at), {
        key: `run-${run.run_id}`,
        at: run.planned_at,
        schedule_id: run.schedule_id,
        title: run.schedule_title,
        run,
      });
    }
    for (const events of map.values()) events.sort((a, b) => a.at - b.at);
    return map;
  }, [payload]);

  const byDay = useMemo(() => {
    const map = new Map<string, DayBucket>();
    for (const [key, events] of timeline) {
      map.set(key, {
        plans: events.flatMap((event) => (event.plan ? [event.plan] : [])),
        runs: events.flatMap((event) => (event.run ? [event.run] : [])),
      });
    }
    return map;
  }, [timeline]);

  const futureLimit = payload?.future_limit ?? null;
  const todayKey = keyOf(new Date());
  const selectedDate = useMemo(() => {
    const [y, m, d] = selected.split("-").map(Number);
    return new Date(y, (m ?? 1) - 1, d ?? 1);
  }, [selected]);

  const shift = useCallback(
    (step: number) => {
      const next =
        scope === "month"
          ? new Date(anchor.getFullYear(), anchor.getMonth() + step, 1)
          : scope === "week"
            ? addDays(anchor, step * 7)
            : addDays(anchor, step);
      setAnchor(next);
      // 日视图没有格子可点，翻页就等于换日期：不同步 selected 的话，详情区会一直
      // 停在旧的那天（翻到明天仍显示今天，看起来像「今天之后的日程显示不出来」）。
      if (scope === "day") setSelected(keyOf(next));
    },
    [anchor, scope],
  );

  const changeScope = useCallback(
    (next: Scope) => {
      if (next === scope) return;
      // 日视图以选中日为锚点，从日视图切回周/月也要回到选中日所在的范围：
      // 否则在月视图选好某天再切日视图，仍停在锚点那天，选中的日期像丢了。
      if (next === "day" || scope === "day") setAnchor(selectedDate);
      setScope(next);
    },
    [scope, selectedDate],
  );

  const goToday = useCallback(() => {
    const now = startOfDay(new Date());
    setAnchor(now);
    setSelected(keyOf(now));
  }, []);

  const heading = useMemo(() => {
    if (scope === "month") {
      return new Intl.DateTimeFormat(locale, { year: "numeric", month: "long" }).format(anchor);
    }
    if (scope === "week") {
      const fmt = new Intl.DateTimeFormat(locale, { month: "short", day: "numeric" });
      return `${fmt.format(range.start)} – ${fmt.format(range.end)}`;
    }
    return new Intl.DateTimeFormat(locale, {
      year: "numeric", month: "long", day: "numeric", weekday: "short",
    }).format(anchor);
  }, [anchor, locale, range.end, range.start, scope]);

  const weekdayLabels = useMemo(() => {
    const fmt = new Intl.DateTimeFormat(locale, { weekday: "short" });
    const weekStart = startOfWeek(anchor);
    return Array.from({ length: 7 }, (_, index) => fmt.format(addDays(weekStart, index)));
  }, [anchor, locale]);

  const isFutureBlocked = (day: Date): boolean =>
    futureLimit !== null && day.getTime() / 1000 > futureLimit;

  const pick = (day: Date) => {
    // 未来的上限是硬约束：点得进去却没数据，比点不动更费解。
    if (isFutureBlocked(day)) return;
    setSelected(keyOf(day));
  };

  const detailBucket = byDay.get(selected) ?? { plans: [], runs: [] };

  return (
    <div className="space-y-4">
      <section className="flex flex-wrap items-center gap-3">
        <div className="flex items-center gap-0.5">
          <button
            type="button"
            aria-label={t("schedule.calendar_prev")}
            className="rounded-md border border-outline-variant/30 p-1.5 text-on-surface-variant transition-colors hover:bg-surface-container-high"
            onClick={() => shift(-1)}
          >
            <ChevronLeft size={13} />
          </button>
          <button
            type="button"
            className="rounded-md border border-outline-variant/30 px-2 py-1.5 text-[11px] text-on-surface-variant transition-colors hover:bg-surface-container-high"
            onClick={goToday}
          >
            {t("schedule.calendar_today")}
          </button>
          <button
            type="button"
            aria-label={t("schedule.calendar_next")}
            className="rounded-md border border-outline-variant/30 p-1.5 text-on-surface-variant transition-colors hover:bg-surface-container-high"
            onClick={() => shift(1)}
          >
            <ChevronRight size={13} />
          </button>
        </div>
        <h2 className="text-sm font-semibold text-on-surface">{heading}</h2>
        <div className="ml-auto flex items-center gap-0.5 rounded-lg bg-surface-container-high/60 p-0.5">
          {(["month", "week", "day"] as const).map((key) => (
            <button
              key={key}
              type="button"
              onClick={() => changeScope(key)}
              className={`rounded-md px-2.5 py-1 text-[11px] transition-colors ${
                scope === key
                  ? "bg-surface text-on-surface shadow-sm"
                  : "text-on-surface-variant/60 hover:text-on-surface"
              }`}
            >
              {t(
                key === "month"
                  ? "schedule.calendar_month"
                  : key === "week"
                    ? "schedule.calendar_week"
                    : "schedule.calendar_day",
              )}
            </button>
          ))}
        </div>
      </section>

      {error ? (
        <div className="flex items-start gap-2 rounded-lg border border-error/30 bg-error/5 px-3 py-2 text-xs text-error">
          <AlertTriangle size={14} className="mt-0.5 shrink-0" />
          <span className="break-all">{error}</span>
        </div>
      ) : null}

      {scope === "week" ? (
        <WeekTimeline
          days={range.days}
          timeline={timeline}
          selected={selected}
          todayKey={todayKey}
          locale={locale}
          blockedOf={isFutureBlocked}
          onSelect={pick}
          onOpenDetail={onOpenDetail}
        />
      ) : scope === "day" ? (
        <DayTimeline
          events={timeline.get(selected) ?? []}
          locale={locale}
          blocked={isFutureBlocked(selectedDate)}
          onOpenDetail={onOpenDetail}
          onOpenTrace={onOpenTrace}
        />
      ) : (
        <section>
          <div className="grid grid-cols-7 gap-1 pb-1">
            {weekdayLabels.map((label) => (
              <div key={label} className="px-2 text-[10px] text-on-surface-variant/50">
                {label}
              </div>
            ))}
          </div>
          <div className="grid grid-cols-7 gap-1">
            {range.days.map((day) => {
              const key = keyOf(day);
              const bucket = byDay.get(key);
              const blocked = isFutureBlocked(day);
              const isSelected = key === selected;
              const outsideMonth = scope === "month" && day.getMonth() !== anchor.getMonth();
              const failed = (bucket?.runs ?? []).some(
                (run) => run.status === "failed" || run.status === "blocked",
              );
              const partial = (bucket?.runs ?? []).some(
                (run) => run.status === "partial" || run.status === "success_unverified",
              );
              const plannedCount = bucket?.plans.length ?? 0;
              return (
                // 格子不再是 <button>：里面的日程标题要能直接点开详情，
                // button 里嵌 button 是无效 HTML，点击语义也会互相吞。
                <div
                  key={key}
                  role="button"
                  tabIndex={blocked ? -1 : 0}
                  aria-disabled={blocked || undefined}
                  title={blocked ? t("schedule.calendar_future_limit") : undefined}
                  onClick={() => pick(day)}
                  onKeyDown={(event) => {
                    if (event.key === "Enter" || event.key === " ") {
                      event.preventDefault();
                      pick(day);
                    }
                  }}
                  className={`min-h-[76px] rounded-lg border px-1.5 py-1 text-left align-top transition-colors ${
                    isSelected
                      ? "border-primary/60 bg-primary/5"
                      : "border-outline-variant/20 hover:bg-surface-container-high/50"
                  } ${blocked ? "cursor-not-allowed opacity-35" : ""}`}
                >
                  <div className="flex items-center gap-1">
                    <span
                      className={`text-[11px] ${
                        key === todayKey
                          ? "rounded bg-primary px-1 text-on-primary"
                          : outsideMonth
                            ? "text-on-surface-variant/35"
                            : "text-on-surface-variant/70"
                      }`}
                    >
                      {day.getDate()}
                    </span>
                    {failed ? <span className="h-1.5 w-1.5 rounded-full bg-red-500" /> : null}
                    {!failed && partial ? (
                      <span className="h-1.5 w-1.5 rounded-full bg-amber-500" />
                    ) : null}
                    {plannedCount > 0 ? (
                      <span className="ml-auto text-[10px] text-on-surface-variant/45">
                        {plannedCount}
                      </span>
                    ) : null}
                  </div>
                  <div className="mt-1 space-y-0.5">
                    {(bucket?.plans ?? []).slice(0, 2).map((plan) => (
                      <button
                        type="button"
                        key={`${plan.schedule_id}-${plan.at}`}
                        onClick={() => onOpenDetail(plan.schedule_id)}
                        title={plan.title}
                        className="block w-full truncate rounded text-left text-[10px] text-on-surface-variant/70 transition-colors hover:text-primary"
                      >
                        {plan.title}
                      </button>
                    ))}
                    {(bucket?.runs ?? []).slice(0, 4).map((run) => (
                      <button
                        type="button"
                        key={run.run_id}
                        onClick={() => onOpenDetail(run.schedule_id)}
                        title={run.schedule_title}
                        className="flex w-full items-center gap-1 rounded text-left transition-colors hover:text-primary"
                      >
                        <span className={`h-1 w-1 shrink-0 rounded-full ${runDotClass(run)}`} />
                        <span className="truncate text-[10px] text-on-surface-variant/55">
                          {run.schedule_title}
                        </span>
                      </button>
                    ))}
                  </div>
                </div>
              );
            })}
          </div>
        </section>
      )}

      {/* 日视图的时间轴本身就是当天明细，不再叠一份分组的重复列表。 */}
      {scope === "day" ? null : (
        <DayDetail
          day={selectedDate}
          isToday={selected === todayKey}
          bucket={detailBucket}
          locale={locale}
          blocked={isFutureBlocked(selectedDate)}
          onOpenTrace={onOpenTrace}
          onOpenDetail={onOpenDetail}
        />
      )}
    </div>
  );
}

function DayDetail({
  day,
  isToday,
  bucket,
  locale,
  blocked,
  onOpenTrace,
  onOpenDetail,
}: {
  day: Date;
  isToday: boolean;
  bucket: DayBucket;
  locale: string;
  blocked: boolean;
  onOpenTrace: (chatRunId: string) => void;
  onOpenDetail: (scheduleId: string) => void;
}) {
  const t = useT();
  const timeFmt = new Intl.DateTimeFormat(locale, { hour: "2-digit", minute: "2-digit" });
  const dateFmt = new Intl.DateTimeFormat(locale, {
    month: "long", day: "numeric", weekday: "short",
  });
  const empty = bucket.plans.length === 0 && bucket.runs.length === 0;

  return (
    <section className="space-y-3 rounded-xl border border-outline-variant/25 px-4 py-3">
      <div className="flex items-center gap-2">
        <h3 className="text-sm font-semibold text-on-surface">{dateFmt.format(day)}</h3>
        {isToday ? (
          <span className="rounded bg-primary/10 px-1.5 py-0.5 text-[10px] text-primary">
            {t("schedule.calendar_today")}
          </span>
        ) : null}
      </div>

      {blocked ? (
        <p className="text-xs text-on-surface-variant/50">{t("schedule.calendar_future_limit")}</p>
      ) : empty ? (
        <p className="text-xs text-on-surface-variant/50">{t("schedule.calendar_empty")}</p>
      ) : null}

      {bucket.runs.length > 0 ? (
        <div className="space-y-1.5">
          <h4 className="text-[11px] font-medium text-on-surface-variant/60">
            {t("schedule.calendar_runs")}
          </h4>
          {bucket.runs.map((run) => (
            <div
              key={run.run_id}
              className="rounded-lg border border-outline-variant/20 px-3 py-2"
            >
              <div className="flex flex-wrap items-center gap-2">
                <span className={`text-[11px] font-medium ${runBadgeClass(run)}`}>
                  {runStatusLabel(run, t)}
                </span>
                <button
                  type="button"
                  className="max-w-[60%] truncate text-left text-xs text-on-surface transition-colors hover:text-primary hover:underline"
                  onClick={() => onOpenDetail(run.schedule_id)}
                >
                  {run.schedule_title}
                </button>
                <span className="text-[10px] text-on-surface-variant/45">
                  {timeFmt.format(new Date(run.planned_at * 1000))}
                  {run.attempt > 1 ? ` · ${t("schedule.run_attempt", { n: run.attempt })}` : ""}
                </span>
                {run.chat_run_id ? (
                  <button
                    type="button"
                    className="ml-auto text-[11px] text-primary/80 hover:text-primary"
                    onClick={() => onOpenTrace(run.chat_run_id as string)}
                  >
                    {t("schedule.trace_open")}
                  </button>
                ) : null}
              </div>
              {run.summary ? (
                <p className="mt-1 line-clamp-2 text-[11px] leading-relaxed text-on-surface-variant/60">
                  {run.summary}
                </p>
              ) : null}
            </div>
          ))}
        </div>
      ) : null}

      {bucket.plans.length > 0 ? (
        <div className="space-y-1.5">
          <h4 className="text-[11px] font-medium text-on-surface-variant/60">
            {t("schedule.calendar_plan")}
          </h4>
          {bucket.plans.map((plan) => (
            <div
              key={`${plan.schedule_id}-${plan.at}`}
              className="flex flex-wrap items-center gap-2 rounded-lg border border-outline-variant/20 px-3 py-1.5"
            >
              <span className="text-[11px] tabular-nums text-on-surface-variant/60">
                {timeFmt.format(new Date(plan.at * 1000))}
              </span>
              <button
                type="button"
                className="max-w-[60%] truncate text-left text-xs text-on-surface transition-colors hover:text-primary hover:underline"
                onClick={() => onOpenDetail(plan.schedule_id)}
              >
                {plan.title}
              </button>
              <span className="rounded bg-surface-container-high/70 px-1.5 py-0.5 text-[10px] text-on-surface-variant/60">
                {t(
                  plan.instant
                    ? "schedule.executor_announce"
                    : plan.action_kind === "script"
                      ? "schedule.executor_script"
                      : "schedule.executor_agent",
                )}
              </span>
            </div>
          ))}
        </div>
      ) : null}
    </section>
  );
}


/** 计划用空心点、记录用实心状态点：一眼看得出哪条还没跑。 */
function TimelinePip({ event }: { event: TimelineEvent }) {
  if (event.run) {
    return <span className={`h-1.5 w-1.5 shrink-0 rounded-full ${runDotClass(event.run)}`} />;
  }
  return <span className="h-1.5 w-1.5 shrink-0 rounded-full border border-primary/60" />;
}

function executorLabel(plan: ScheduleCalendarPlan, t: TFunction): string {
  return t(
    plan.instant
      ? "schedule.executor_announce"
      : plan.action_kind === "script"
        ? "schedule.executor_script"
        : "schedule.executor_agent",
  );
}

/** 周视图：7 天 × 12 个两小时刻度，横向按天、纵向按时间。 */
function WeekTimeline({
  days,
  timeline,
  selected,
  todayKey,
  locale,
  blockedOf,
  onSelect,
  onOpenDetail,
}: {
  days: Date[];
  timeline: Map<string, TimelineEvent[]>;
  selected: string;
  todayKey: string;
  locale: string;
  blockedOf: (day: Date) => boolean;
  onSelect: (day: Date) => void;
  onOpenDetail: (scheduleId: string) => void;
}) {
  const t = useT();
  const dateFmt = new Intl.DateTimeFormat(locale, { month: "numeric", day: "numeric" });
  const weekFmt = new Intl.DateTimeFormat(locale, { weekday: "short" });
  const buckets = useMemo(() => {
    const map = new Map<string, Map<number, TimelineEvent[]>>();
    for (const [key, events] of timeline) map.set(key, groupBySlot(events));
    return map;
  }, [timeline]);
  const slots = Array.from({ length: SLOT_COUNT }, (_, index) => index);

  return (
    // 7 列 × 12 行在窄窗口会被压到读不出字：给下限并允许横向滚动。
    <section className="overflow-x-auto">
      <div className="min-w-[720px]">
        <div className="grid grid-cols-[44px_repeat(7,minmax(0,1fr))] gap-1 pb-1">
          <div />
          {days.map((day) => {
            const key = keyOf(day);
            const blocked = blockedOf(day);
            const isToday = key === todayKey;
            return (
              <button
                key={key}
                type="button"
                disabled={blocked}
                onClick={() => onSelect(day)}
                title={blocked ? t("schedule.calendar_future_limit") : undefined}
                className={`rounded-md px-1 py-1 text-center transition-colors ${
                  key === selected ? "bg-primary/10" : "hover:bg-surface-container-high/60"
                } ${blocked ? "cursor-not-allowed opacity-35" : ""}`}
              >
                <span
                  className={`block text-[10px] ${
                    isToday ? "font-semibold text-primary" : "text-on-surface-variant/50"
                  }`}
                >
                  {weekFmt.format(day)}
                </span>
                <span className="block text-[11px] tabular-nums text-on-surface">
                  {dateFmt.format(day)}
                </span>
              </button>
            );
          })}
        </div>
        {slots.map((index) => (
          <div key={index} className="grid grid-cols-[44px_repeat(7,minmax(0,1fr))] gap-1">
            <div className="pt-1 text-right text-[10px] tabular-nums text-on-surface-variant/40">
              {slotLabel(index)}
            </div>
            {days.map((day) => {
              const key = keyOf(day);
              const blocked = blockedOf(day);
              const events = buckets.get(key)?.get(index) ?? [];
              return (
                <div
                  key={`${key}-${index}`}
                  className={`min-h-[42px] border-t border-outline-variant/15 px-0.5 py-0.5 ${
                    key === todayKey ? "bg-primary/[0.04]" : ""
                  } ${blocked ? "opacity-30" : ""}`}
                >
                  {events.slice(0, 2).map((event) => (
                    <button
                      key={event.key}
                      type="button"
                      onClick={() => onOpenDetail(event.schedule_id)}
                      title={event.title}
                      className="flex w-full items-center gap-1 rounded px-0.5 py-px text-left transition-colors hover:bg-surface-container-high/60"
                    >
                      <TimelinePip event={event} />
                      <span className="truncate text-[10px] text-on-surface-variant/70">
                        {event.title}
                      </span>
                    </button>
                  ))}
                  {events.length > 2 ? (
                    <span className="px-0.5 text-[9px] text-on-surface-variant/40">
                      +{events.length - 2}
                    </span>
                  ) : null}
                </div>
              );
            })}
          </div>
        ))}
      </div>
    </section>
  );
}

/** 日视图：单列时间轴，0–24 点每两小时一格，格内按时刻列出当天条目。 */
function DayTimeline({
  events,
  locale,
  blocked,
  onOpenDetail,
  onOpenTrace,
}: {
  events: TimelineEvent[];
  locale: string;
  blocked: boolean;
  onOpenDetail: (scheduleId: string) => void;
  onOpenTrace: (chatRunId: string) => void;
}) {
  const t = useT();
  const grouped = useMemo(() => groupBySlot(events), [events]);
  const slots = Array.from({ length: SLOT_COUNT }, (_, index) => index);

  return (
    <section className="space-y-1">
      {blocked ? (
        <p className="pb-1 text-xs text-on-surface-variant/50">
          {t("schedule.calendar_future_limit")}
        </p>
      ) : events.length === 0 ? (
        <p className="pb-1 text-xs text-on-surface-variant/50">{t("schedule.calendar_empty")}</p>
      ) : null}
      {slots.map((index) => {
        const items = grouped.get(index) ?? [];
        return (
          <div key={index} className="grid grid-cols-[44px_minmax(0,1fr)] gap-2">
            <div className="pt-2 text-right text-[10px] tabular-nums text-on-surface-variant/40">
              {slotLabel(index)}
            </div>
            <div className="min-h-[46px] space-y-1 border-t border-outline-variant/15 py-1">
              {items.map((event) => (
                <DayEntry
                  key={event.key}
                  event={event}
                  locale={locale}
                  onOpenDetail={onOpenDetail}
                  onOpenTrace={onOpenTrace}
                />
              ))}
            </div>
          </div>
        );
      })}
    </section>
  );
}

function DayEntry({
  event,
  locale,
  onOpenDetail,
  onOpenTrace,
}: {
  event: TimelineEvent;
  locale: string;
  onOpenDetail: (scheduleId: string) => void;
  onOpenTrace: (chatRunId: string) => void;
}) {
  const t = useT();
  const timeFmt = new Intl.DateTimeFormat(locale, { hour: "2-digit", minute: "2-digit" });
  const run = event.run;

  return (
    <div className="rounded-md px-1.5 py-1 transition-colors hover:bg-surface-container-high/40">
      <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5">
        <span className="shrink-0 text-[10px] tabular-nums text-on-surface-variant/50">
          {timeFmt.format(new Date(event.at * 1000))}
        </span>
        <TimelinePip event={event} />
        <button
          type="button"
          onClick={() => onOpenDetail(event.schedule_id)}
          className="max-w-[52%] truncate text-left text-[11px] text-on-surface transition-colors hover:text-primary hover:underline"
        >
          {event.title}
        </button>
        {run ? (
          <span className={`text-[10px] ${runBadgeClass(run)}`}>{runStatusLabel(run, t)}</span>
        ) : event.plan ? (
          <span className="rounded bg-surface-container-high/70 px-1.5 py-0.5 text-[10px] text-on-surface-variant/60">
            {executorLabel(event.plan, t)}
          </span>
        ) : null}
        {run && run.attempt > 1 ? (
          <span className="text-[10px] text-on-surface-variant/45">
            {t("schedule.run_attempt", { n: run.attempt })}
          </span>
        ) : null}
        {run?.chat_run_id ? (
          <button
            type="button"
            onClick={() => onOpenTrace(run.chat_run_id as string)}
            className="ml-auto shrink-0 text-[10px] text-primary/80 hover:text-primary"
          >
            {t("schedule.trace_open")}
          </button>
        ) : null}
      </div>
      {run?.summary ? (
        <p className="mt-0.5 line-clamp-1 pl-1 text-[10px] leading-relaxed text-on-surface-variant/50">
          {run.summary}
        </p>
      ) : null}
    </div>
  );
}
