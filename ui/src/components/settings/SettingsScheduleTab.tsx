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

import {
  SettingsTabHeader,
  SettingsTabShell,
  settingsHeaderActionClass,
} from "./SettingsTabLayout";
import {
  scheduleCommand,
  scheduleOverview,
  type ScheduleItem,
  type ScheduleOverview,
} from "./scheduleClient";

const GROUPS = [
  { id: "overdue", label: "已逾期" },
  { id: "today", label: "今天" },
  { id: "tomorrow", label: "明天" },
  { id: "week", label: "未来 7 天" },
  { id: "later", label: "更远" },
  { id: "unscheduled", label: "未排期" },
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

const STATUS_LABEL: Record<string, { text: string; className: string }> = {
  active: { text: "已启用", className: "text-primary bg-primary/10 border-primary/20" },
  paused: { text: "已暂停", className: "text-on-surface-variant bg-surface-container-high border-outline-variant/30" },
  done: { text: "已完成", className: "text-on-surface-variant/60 bg-surface-container border-outline-variant/20" },
  missed: { text: "错过", className: "text-error bg-error/10 border-error/20" },
};

const AUTONOMY_LABEL: Record<string, string> = {
  notify_only: "只提醒",
  ask: "动作前问我",
  auto: "白名单内自动",
};

/** 执行体：脚本 / 直接播报 / 智能体。历史值 remind 归入直接播报。 */
function executionLabel(item: ScheduleItem): string {
  if (item.action_kind === "script") return "脚本";
  if (item.instant || item.action_kind === "remind") return "直接播报";
  return "智能体";
}

export function SettingsScheduleTab() {
  const [data, setData] = useState<ScheduleOverview | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [expanded, setExpanded] = useState<Record<string, boolean>>({});
  const [view, setView] = useState<"active" | "history">("active");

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
    <SettingsTabShell>
      <SettingsTabHeader
        title="日程"
        description="定时触发的任务与提醒。到点由系统唤醒 Agent 执行；关窗后仍按托盘常驻运行。"
        actions={
          <button type="button" className={settingsHeaderActionClass} onClick={() => void load()} disabled={busy === "refresh"}>
            <RefreshCw size={12} className={busy === "refresh" ? "animate-spin" : ""} />
            刷新
          </button>
        }
      />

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
          启用日程调度
        </label>
        <span className="text-[11px] text-on-surface-variant/50">
          {data?.status?.running ? "调度循环运行中" : "调度循环未运行"}
          {data?.status?.last_error ? ` · 上次错误：${data.status.last_error}` : ""}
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
                {key === "active" ? "进行中" : "已结束"}
                {key === "history" && (data?.history.length ?? 0) > 0 ? ` ${data?.history.length}` : ""}
              </button>
            ))}
          </div>
          <div className="flex items-center gap-4 text-[11px] text-on-surface-variant">
            <span>今日 {data?.stats.today ?? 0}</span>
            <span>待处理 {data?.stats.blocked ?? 0}</span>
            <span>错过 {data?.stats.missed ?? 0}</span>
          </div>
        </div>
      </section>

      {view === "active" && attention.length > 0 ? (
        <section className="space-y-2">
          <h3 className="flex items-center gap-1.5 text-sm font-semibold text-error">
            <AlertTriangle size={14} /> 需要你处理
          </h3>
          {attention.map((item) => (
            <ScheduleCard
              key={`attention-${item.id}`}
              item={item}
              expanded={!!expanded[item.id]}
              busy={busy === item.id}
              onToggle={() => setExpanded((prev) => ({ ...prev, [item.id]: !prev[item.id] }))}
              onAct={act}
            />
          ))}
        </section>
      ) : null}

      {view === "history" ? (
        <HistoryList items={data?.history ?? []} onDelete={(id) => void act("delete", id)} />
      ) : null}

      {view === "active" && data && data.schedules.length === 0 ? (
        <section className="rounded-xl border border-dashed border-outline-variant/40 px-5 py-8 text-center">
          <CalendarClock size={22} className="mx-auto mb-3 text-on-surface-variant/40" />
          <p className="text-sm text-on-surface">还没有任何日程</p>
          <p className="mx-auto mt-2 max-w-md text-xs leading-relaxed text-on-surface-variant/60">
            可以直接对我说：每天九点检查待发货订单 / 下周三到下周五订机票 / 后天下午提醒我开会。
            我会先复述时间理解，确认后再落成日程。
          </p>
        </section>
      ) : null}

      {GROUPS.map((group) => {
        if (view !== "active") return null;
        const items = grouped.get(group.id) ?? [];
        if (items.length === 0) return null;
        return (
          <section key={group.id} className="space-y-2">
            <h3 className="text-sm font-semibold text-on-surface">{group.label}</h3>
            <div className="space-y-2">
              {items.map((item) => (
                <ScheduleCard
                  key={item.id}
                  item={item}
                  expanded={!!expanded[item.id]}
                  busy={busy === item.id}
                  onToggle={() => setExpanded((prev) => ({ ...prev, [item.id]: !prev[item.id] }))}
                  onAct={act}
                />
              ))}
            </div>
          </section>
        );
      })}
    </SettingsTabShell>
  );
}

function HistoryList({ items, onDelete }: { items: ScheduleItem[]; onDelete: (id: string) => void }) {
  if (items.length === 0) {
    return (
      <section className="rounded-xl border border-dashed border-outline-variant/40 px-5 py-8 text-center">
        <CalendarClock size={22} className="mx-auto mb-3 text-on-surface-variant/40" />
        <p className="text-sm text-on-surface">还没有已结束的日程</p>
        <p className="mx-auto mt-2 max-w-md text-xs leading-relaxed text-on-surface-variant/60">
          一次性任务执行完会归档到这里，可以回看它什么时候跑的、结果是什么。
        </p>
      </section>
    );
  }
  return (
    <section className="space-y-2">
      <h3 className="text-sm font-semibold text-on-surface">已结束</h3>
      {items.map((item) => {
        const lastRun = item.recent_runs?.[0];
        const when = lastRun?.finished_at ?? lastRun?.planned_at ?? null;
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
                    {item.status === "missed" ? "错过" : "已完成"}
                  </span>
                  <span className="text-[10px] text-on-surface-variant/50">
                    {executionLabel(item)}
                  </span>
                </div>
                <p className="mt-1.5 text-xs text-on-surface-variant/60">
                  {when ? `执行于 ${formatTs(when)}` : "未执行"}
                  {lastRun?.summary ? ` · ${lastRun.summary}` : ""}
                </p>
                {item.human_readable ? (
                  <p className="mt-1 text-[11px] text-on-surface-variant/45">{item.human_readable}</p>
                ) : null}
              </div>
              <button
                type="button"
                onClick={() => onDelete(item.id)}
                className="shrink-0 rounded-lg px-2 py-1 text-xs text-on-surface-variant/50 transition-colors hover:bg-error/10 hover:text-error"
              >
                删除
              </button>
            </div>
          </div>
        );
      })}
    </section>
  );
}

function ScheduleCard({
  item,
  expanded,
  busy,
  onToggle,
  onAct,
}: {
  item: ScheduleItem;
  expanded: boolean;
  busy: boolean;
  onToggle: () => void;
  onAct: (action: "pause" | "resume" | "run" | "delete", id: string | null) => Promise<void>;
}) {
  const status = STATUS_LABEL[item.status] ?? STATUS_LABEL.active;
  const last = item.recent_runs?.[0];
  return (
    <div className="rounded-xl border border-outline-variant/25 transition-colors hover:border-outline-variant/40">
      <button type="button" onClick={onToggle} className="flex w-full items-start gap-2 px-4 py-3 text-left">
        <span className="mt-0.5 text-on-surface-variant/50">
          {expanded ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
        </span>
        <span className="min-w-0 flex-1">
          <span className="flex flex-wrap items-center gap-2">
            <span className="truncate text-sm font-medium text-on-surface">{item.title}</span>
            <span className={`rounded border px-1.5 py-0.5 text-[10px] ${status.className}`}>{status.text}</span>
            <span className="rounded border border-outline-variant/30 px-1.5 py-0.5 text-[10px] text-on-surface-variant/70">
              {executionLabel(item)}
            </span>
          </span>
          <span className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-on-surface-variant/60">
            <span>{item.human_readable}</span>
            {item.next_fire_local ? <span>下次：{item.next_fire_local}</span> : null}
            {last ? <span>上次：{last.summary || last.status}</span> : null}
          </span>
        </span>
      </button>

      {expanded ? (
        <div className="space-y-3 border-t border-outline-variant/20 px-4 py-3">
          <dl className="grid grid-cols-2 gap-x-4 gap-y-1.5 text-[11px] sm:grid-cols-3">
            <Meta label="执行体" value={executionLabel(item)} />
            <Meta label="授权" value={AUTONOMY_LABEL[item.autonomy] ?? item.autonomy} />
            <Meta label="模式" value={item.trigger_policy === "on_deadline" ? "截止前提醒" : "到点执行"} />
            <Meta label="时区" value={item.tz_local ?? item.tz} />
            <Meta label="已执行" value={`${item.run_count} 次`} />
            <Meta
              label="区间"
              value={`${formatTs(item.not_before)}${item.not_after ? ` → ${formatTs(item.not_after)}` : ""}`}
            />
            {item.allowed_actions?.length ? <Meta label="白名单" value={item.allowed_actions.join("、")} /> : null}
          </dl>

          {item.interpretation ? (
            <p className="rounded-lg bg-surface-container px-3 py-2 text-[11px] leading-relaxed text-on-surface">
              我理解成：{item.interpretation}
            </p>
          ) : null}

          {item.execution_reason ? (
            <p className="rounded-lg bg-surface-container px-3 py-2 text-[11px] leading-relaxed text-on-surface-variant">
              为什么这么排：{item.execution_reason}
            </p>
          ) : null}

          {item.instant && item.announce_text ? (
            <p className="rounded-lg bg-primary/5 px-3 py-2 text-[11px] leading-relaxed text-on-surface">
              到点直接说：{item.announce_text}
            </p>
          ) : null}

          {item.action_kind === "script" && item.script_body ? (
            <pre className="max-h-48 overflow-auto rounded-lg bg-surface-container px-3 py-2 text-[11px] leading-relaxed text-on-surface-variant">
              {item.script_body}
            </pre>
          ) : null}

          {item.intent_text ? (
            <p className="rounded-lg bg-surface-container px-3 py-2 text-[11px] leading-relaxed text-on-surface-variant">
              原话：{item.intent_text}
            </p>
          ) : null}

          {item.recent_runs?.length ? (
            <ul className="space-y-1 text-[11px] text-on-surface-variant/70">
              {item.recent_runs.map((run, index) => (
                <li key={`${item.id}-run-${index}`} className="space-y-1">
                  <div className="flex gap-2">
                    <span className="w-32 shrink-0 tabular-nums">{formatTs(run.planned_at)}</span>
                    <span className="w-16 shrink-0">{run.status}</span>
                    <span className="min-w-0 truncate">{run.summary || run.outcome || "-"}</span>
                  </div>
                  {run.tool_calls?.length ? (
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
            <ActionButton icon={<Play size={12} />} label="立即执行" disabled={busy} onClick={() => void onAct("run", item.id)} />
            {item.status === "paused" ? (
              <ActionButton icon={<Play size={12} />} label="恢复" disabled={busy} onClick={() => void onAct("resume", item.id)} />
            ) : (
              <ActionButton icon={<Pause size={12} />} label="暂停" disabled={busy || item.status === "done"} onClick={() => void onAct("pause", item.id)} />
            )}
            <ActionButton icon={<Trash2 size={12} />} label="删除" disabled={busy} danger onClick={() => void onAct("delete", item.id)} />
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

function formatTs(seconds: number | null | undefined): string {
  if (!seconds) return "-";
  return new Date(seconds * 1000).toLocaleString("zh-CN", {
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}
