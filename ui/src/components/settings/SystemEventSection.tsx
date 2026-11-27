import { useCallback, useEffect, useRef, useState } from "react";
import { Activity, ChevronDown, ChevronUp, RefreshCw } from "lucide-react";
import { useT, type I18nKey } from "../../i18n";
import {
  SettingsTabHeader,
  SettingsTabShell,
  settingsHeaderActionClass,
} from "./SettingsTabLayout";
import {
  appEventKinds,
  appEventsLatestSeq,
  listAppEvents,
  type AppEvent,
} from "../../lib/appEvents";

const PAGE_SIZE = 60;
const MAX_ITEMS = 240;
const POLL_MS = 2500;

/**
 * 事件类型 → i18n key。用完整字面量而不是拼串，是为了让 `I18nKey` 的强类型
 * 在编译期就发现漏翻的 key；未知类型直接显示原始 type，方便发现新增事件。
 */
const TYPE_KEY: Record<string, I18nKey> = {
  "conversation.started": "settings.memory.system_events.kind.conversation_started",
  "conversation.finished": "settings.memory.system_events.kind.conversation_finished",
  "schedule.run_started": "settings.memory.system_events.kind.schedule_run_started",
  "schedule.run_finished": "settings.memory.system_events.kind.schedule_run_finished",
  "settings.changed": "settings.memory.system_events.kind.settings_changed",
  "workspace.file_created": "settings.memory.system_events.kind.file_created",
  "workspace.file_updated": "settings.memory.system_events.kind.file_updated",
  "workspace.file_deleted": "settings.memory.system_events.kind.file_deleted",
  "workspace.file_renamed": "settings.memory.system_events.kind.file_renamed",
  "project.requirement_created": "settings.memory.system_events.kind.requirement_created",
  "project.requirement_updated": "settings.memory.system_events.kind.requirement_updated",
  "project.task_created": "settings.memory.system_events.kind.task_created",
  "project.task_updated": "settings.memory.system_events.kind.task_updated",
};

const ACTOR_KEY: Record<string, I18nKey> = {
  user: "settings.memory.system_events.actor.user",
  agent: "settings.memory.system_events.actor.agent",
  schedule: "settings.memory.system_events.actor.schedule",
  runtime: "settings.memory.system_events.actor.runtime",
  system: "settings.memory.system_events.actor.system",
};

const ACTOR_ORDER = ["user", "agent", "schedule", "runtime", "system"];

/** refs 里哪些字段该显示、用什么标签。字段名与 Host 侧事件契约一致。 */
const REF_FIELDS: { field: string; key: I18nKey }[] = [
  { field: "conversationId", key: "settings.memory.system_events.refs.conversation" },
  { field: "scheduleId", key: "settings.memory.system_events.refs.schedule" },
  { field: "projectId", key: "settings.memory.system_events.refs.project" },
  { field: "requirementId", key: "settings.memory.system_events.refs.requirement" },
  { field: "taskId", key: "settings.memory.system_events.refs.task" },
  { field: "path", key: "settings.memory.system_events.refs.file" },
  { field: "settingKey", key: "settings.memory.system_events.refs.setting" },
];

function formatTime(ts: number): string {
  if (!ts) return "—";
  try {
    return new Date(ts * 1000).toLocaleString();
  } catch {
    return "—";
  }
}

/**
 * 系统事件：软件真实发生过的事实流（REQ-EVENT-1）。
 *
 * 与「历史归纳」区分：这里的每条都是生产端在动作发生时确定性写入的，
 * 没有经过模型归纳；顺序看 seq，refs 里是能回读到原始实体的 ID。
 */
export function SystemEventSection() {
  const t = useT();
  const [items, setItems] = useState<AppEvent[]>([]);
  const [kinds, setKinds] = useState<string[]>([]);
  const [type, setType] = useState("");
  const [actor, setActor] = useState("");
  const [latestSeq, setLatestSeq] = useState(0);
  const [loading, setLoading] = useState(true);
  const [live, setLive] = useState(true);
  const [error, setError] = useState("");
  const [expanded, setExpanded] = useState<number | null>(null);
  const latestRef = useRef(0);

  const typeLabel = (value: string): string => {
    const key = TYPE_KEY[value];
    return key ? t(key) : value;
  };

  const actorLabel = (value: string): string => {
    const key = ACTOR_KEY[value];
    return key ? t(key) : value;
  };

  /** 把 refs 压成一行：订阅者与人都能靠它回读到原始实体。 */
  const refsSummary = (refs?: Record<string, unknown>): string => {
    if (!refs) return "";
    const parts: string[] = [];
    for (const { field, key } of REF_FIELDS) {
      const value = refs[field];
      if (value === null || value === undefined || value === "") continue;
      const text = String(value);
      if (!text) continue;
      parts.push(`${t(key)} ${text}`);
    }
    return parts.join(" · ");
  };

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const [events, latest] = await Promise.all([
        listAppEvents({
          order: "desc",
          limit: PAGE_SIZE,
          types: type ? [type] : undefined,
          actor: actor || undefined,
        }),
        appEventsLatestSeq(),
      ]);
      setItems(events);
      setLatestSeq(latest);
      latestRef.current = latest;
      setError("");
    } catch (e) {
      setError(String(e));
    } finally {
      setLoading(false);
    }
  }, [type, actor]);

  useEffect(() => {
    void load();
    void appEventKinds()
      .then(setKinds)
      .catch(() => undefined);
  }, [load]);

  // 实时流：按 afterSeq 增量拉，新事件插到列表顶部。用轮询而不是让 Host 反向推送，
  // 与 sidecar 侧的 EventPuller 保持同一种拉取语义。
  useEffect(() => {
    if (!live) return;
    const timer = window.setInterval(() => {
      void (async () => {
        try {
          const fresh = await listAppEvents({
            afterSeq: latestRef.current,
            order: "asc",
            limit: 100,
            types: type ? [type] : undefined,
            actor: actor || undefined,
          });
          if (fresh.length === 0) return;
          latestRef.current = fresh[fresh.length - 1].seq;
          setLatestSeq(latestRef.current);
          setItems((prev) => [...[...fresh].reverse(), ...prev].slice(0, MAX_ITEMS));
        } catch {
          // 轮询失败不打扰用户：下一次成功会自己追上。
        }
      })();
    }, POLL_MS);
    return () => window.clearInterval(timer);
  }, [live, type, actor]);

  return (
    <SettingsTabShell>
      <SettingsTabHeader
        title={t("settings.memory.system_events.title")}
        description={t("settings.memory.system_events.subtitle")}
        actions={
          <>
            <button
              type="button"
              onClick={() => void load()}
              className={settingsHeaderActionClass}
            >
              <RefreshCw size={12} className={loading ? "animate-spin" : ""} />
              {t("settings.memory.system_events.refresh")}
            </button>
            <button
              type="button"
              onClick={() => setLive((v) => !v)}
              className={settingsHeaderActionClass}
              aria-pressed={live}
            >
              <Activity size={12} />
              {live
                ? t("settings.memory.system_events.live_on")
                : t("settings.memory.system_events.live_off")}
            </button>
          </>
        }
      />

      {error && (
        <div className="rounded-md border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700">
          {t("settings.memory.system_events.load_failed")}: {error}
        </div>
      )}

      <div className="flex flex-wrap items-center gap-x-6 gap-y-1 text-xs text-on-surface-variant">
        <span>
          {t("settings.memory.system_events.latest_seq", { value: latestSeq || "—" })}
        </span>
        <span>{t("settings.memory.system_events.loaded", { count: items.length })}</span>
      </div>

      <section>
        <div className="mb-2 flex flex-wrap items-center gap-2">
          <select
            value={type}
            onChange={(event) => setType(event.target.value)}
            className="rounded-md border border-outline-variant/40 bg-transparent px-2 py-1.5 text-xs text-on-surface-variant"
          >
            <option value="">{t("settings.memory.system_events.kind_all")}</option>
            {kinds.map((value) => (
              <option key={value} value={value}>
                {typeLabel(value)}
              </option>
            ))}
          </select>
          <select
            value={actor}
            onChange={(event) => setActor(event.target.value)}
            className="rounded-md border border-outline-variant/40 bg-transparent px-2 py-1.5 text-xs text-on-surface-variant"
          >
            <option value="">{t("settings.memory.system_events.filter_actor_all")}</option>
            {ACTOR_ORDER.map((value) => (
              <option key={value} value={value}>
                {actorLabel(value)}
              </option>
            ))}
          </select>
        </div>

        {loading && items.length === 0 ? (
          <p className="py-8 text-center text-xs text-on-surface-variant/60">
            {t("settings.memory.system_events.loading")}
          </p>
        ) : items.length === 0 ? (
          <p className="py-8 text-center text-xs text-on-surface-variant/60">
            {t("settings.memory.system_events.empty")} {t("settings.memory.system_events.empty_hint")}
          </p>
        ) : (
          <ul className="space-y-1.5">
            {items.map((event) => {
              const isOpen = expanded === event.seq;
              const summary = refsSummary(event.refs);
              return (
                <li
                  key={event.eventId}
                  className="rounded-lg border border-outline-variant/30 px-3 py-2"
                >
                  <div className="flex items-start justify-between gap-3">
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs">
                        <span className="rounded bg-surface-container-high px-1.5 py-0.5 text-[10px] text-on-surface-variant">
                          #{event.seq}
                        </span>
                        <span className="font-medium text-on-surface">
                          {typeLabel(event.type)}
                        </span>
                        <span className="text-on-surface-variant/70">
                          {actorLabel(event.actor)}
                        </span>
                        <span className="text-on-surface-variant/50">
                          {formatTime(event.occurredAt)}
                        </span>
                      </div>
                      <p className="mt-1 text-xs text-on-surface">{event.description}</p>
                      {summary && (
                        <p className="mt-0.5 truncate text-[11px] text-on-surface-variant/70">
                          {summary}
                        </p>
                      )}
                    </div>
                    <button
                      type="button"
                      onClick={() => setExpanded(isOpen ? null : event.seq)}
                      className={settingsHeaderActionClass}
                      aria-expanded={isOpen}
                    >
                      {isOpen ? <ChevronUp size={12} /> : <ChevronDown size={12} />}
                      {isOpen
                        ? t("settings.memory.system_events.hide_refs")
                        : t("settings.memory.system_events.show_refs")}
                    </button>
                  </div>
                  {isOpen && (
                    <pre className="mt-2 overflow-x-auto rounded-md bg-surface-container-low px-2 py-1.5 text-[11px] leading-relaxed text-on-surface-variant">
{JSON.stringify({ refs: event.refs, payload: event.payload }, null, 2)}
                    </pre>
                  )}
                </li>
              );
            })}
          </ul>
        )}
      </section>
    </SettingsTabShell>
  );
}
