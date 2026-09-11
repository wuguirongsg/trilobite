import { useCallback, useEffect, useRef, useState } from "react";
import { open as openExternal } from "@tauri-apps/plugin-shell";
import {
  ExternalLink,
  FileText,
  Loader2,
  RefreshCw,
  Search,
  X,
} from "lucide-react";
import { useT, type I18nKey } from "../../i18n";
import { useFileStore } from "../../stores/fileStore";
import { useUiStore } from "../../stores/uiStore";
import {
  evidenceTarget,
  fetchAutonomyEvents,
  fetchAutonomyTestLog,
  groupEventsByDay,
  isInvestigableEvent,
  type AutonomyEventRecord,
} from "../../lib/autonomy";

const CHANNELS = ["user", "tool", "process", "self", "web", "filesystem", "physical"] as const;

const CHANNEL_LABEL_KEYS: Record<string, I18nKey> = {
  user: "autonomy.channel.user",
  tool: "autonomy.channel.tool",
  process: "autonomy.channel.process",
  self: "autonomy.channel.self",
  web: "autonomy.channel.web",
  filesystem: "autonomy.channel.filesystem",
  physical: "autonomy.channel.physical",
};

const KIND_LABEL_KEYS: Record<string, I18nKey> = {
  new_evidence: "autonomy.kind.new_evidence",
  tool_failure: "autonomy.kind.tool_failure",
  task_completed: "autonomy.kind.task_completed",
};

const RANGE_KEYS = [
  ["24h", "autonomy.observations_range_24h"],
  ["7d", "autonomy.observations_range_7d"],
  ["30d", "autonomy.observations_range_30d"],
  ["all", "autonomy.observations_range_all"],
] as const;
type RangeKey = (typeof RANGE_KEYS)[number][0];

const RANGE_SECONDS: Record<RangeKey, number> = {
  "24h": 86_400,
  "7d": 604_800,
  "30d": 2_592_000,
  all: 0,
};

const PAGE_SIZE = 50;

function formatDateTime(timestamp: number): string {
  return new Intl.DateTimeFormat(undefined, {
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  }).format(new Date(timestamp * 1000));
}

function formatDayLabel(key: string): string {
  const [year, month, day] = key.split("-").map(Number);
  return new Intl.DateTimeFormat(undefined, {
    month: "long",
    day: "numeric",
    weekday: "short",
  }).format(new Date(year, month - 1, day));
}

function channelLabel(source: string, t: (key: I18nKey) => string): string {
  const key = CHANNEL_LABEL_KEYS[source];
  return key ? t(key) : source;
}

function kindLabel(kind: string, t: (key: I18nKey) => string): string {
  const key = KIND_LABEL_KEYS[kind];
  return key ? t(key) : kind;
}

interface LogState {
  runId: string;
  content: string;
  loading: boolean;
  error: boolean;
}

function Evidence({
  event,
  onOpenLog,
}: {
  event: AutonomyEventRecord;
  onOpenLog: (runId: string) => void;
}) {
  const t = useT();
  const target = evidenceTarget(event.payload_ref, event.id);
  if (target.kind === "none") {
    return (
      <span className="truncate font-mono text-[10px] text-on-surface-variant/35" title={target.ref}>
        {target.ref}
      </span>
    );
  }

  const labelKey: I18nKey =
    target.kind === "test-log"
      ? "autonomy.observations_open_log"
      : "autonomy.observations_open_source";

  const handleClick = () => {
    if (target.kind === "url") {
      void openExternal(target.href);
    } else if (target.kind === "test-log") {
      onOpenLog(target.runId);
    } else if (target.kind === "workspace") {
      void useFileStore.getState().openFile(target.path).then((opened) => {
        if (!opened) return;
        void useUiStore.getState().setView("workspace");
        useUiStore.getState().closeObservations();
      });
    }
  };

  return (
    <button
      type="button"
      onClick={handleClick}
      className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[10px] text-primary hover:bg-primary/10"
    >
      {target.kind === "url" ? <ExternalLink size={10} /> : <FileText size={10} />}
      {t(labelKey)}
    </button>
  );
}

export function EventRow({
  event,
  onOpenLog,
}: {
  event: AutonomyEventRecord;
  onOpenLog: (runId: string) => void;
}) {
  const t = useT();
  const [expanded, setExpanded] = useState(false);
  const investigable = isInvestigableEvent(event);
  return (
    <article className="rounded-xl border border-outline-variant/20 bg-surface px-3 py-2.5">
      <div className="flex items-center justify-between gap-2 text-[10px] text-on-surface-variant/45">
        <span className="font-mono uppercase">
          {channelLabel(event.source, t)} · {kindLabel(event.kind, t)}
        </span>
        <span>{formatDateTime(event.observed_at)}</span>
      </div>
      <button
        type="button"
        onClick={() => setExpanded((value) => !value)}
        className={`mt-1 w-full text-left text-2xs leading-relaxed text-on-surface-variant/80 ${
          expanded ? "" : "line-clamp-2"
        }`}
      >
        {event.summary}
      </button>
      <div className="mt-1.5 flex flex-wrap items-center gap-1.5 text-[9px]">
        <span
          className={`rounded px-1.5 py-0.5 ${
            investigable
              ? "bg-primary/10 text-primary"
              : "bg-surface-container text-on-surface-variant/55"
          }`}
        >
          {t(
            investigable
              ? "autonomy.disposition.investigable"
              : "autonomy.disposition.recorded",
          )}
        </span>
        {expanded && (
          <span className="text-on-surface-variant/40">
            {t("autonomy.observations_signals", {
              confidence: Math.round(event.confidence * 100),
              salience: Math.round(event.salience * 100),
              novelty: Math.round(event.novelty * 100),
            })}
          </span>
        )}
        {event.related_goal_ids.length > 0 && (
          <span className="text-on-surface-variant/40">
            {t("autonomy.observations_goals", { count: event.related_goal_ids.length })}
          </span>
        )}
        <Evidence event={event} onOpenLog={onOpenLog} />
      </div>
    </article>
  );
}

export function ObservationsOverlay() {
  const t = useT();
  const open = useUiStore((state) => state.observationsOpen);
  const close = useUiStore((state) => state.closeObservations);

  const [range, setRange] = useState<RangeKey>("24h");
  const [source, setSource] = useState<string | null>(null);
  const [kind, setKind] = useState<string | null>(null);
  const [search, setSearch] = useState("");
  const [query, setQuery] = useState("");
  const [items, setItems] = useState<AutonomyEventRecord[]>([]);
  const [cursor, setCursor] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [loadingMore, setLoadingMore] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [log, setLog] = useState<LogState | null>(null);
  const requestId = useRef(0);

  useEffect(() => {
    if (!open) return;
    const timer = window.setTimeout(() => setQuery(search.trim()), 250);
    return () => window.clearTimeout(timer);
  }, [search, open]);

  useEffect(() => {
    if (open) return;
    setRange("24h");
    setSource(null);
    setKind(null);
    setSearch("");
    setQuery("");
    setItems([]);
    setCursor(null);
    setError(null);
    setLog(null);
  }, [open]);

  const buildQuery = useCallback(
    (nextCursor: string | null) => {
      const window = RANGE_SECONDS[range];
      return {
        from: window ? Date.now() / 1000 - window : undefined,
        source: source ?? undefined,
        kind: kind ?? undefined,
        q: query || undefined,
        limit: PAGE_SIZE,
        cursor: nextCursor,
      };
    },
    [range, source, kind, query],
  );

  const load = useCallback(async () => {
    const id = ++requestId.current;
    setLoading(true);
    setError(null);
    try {
      const page = await fetchAutonomyEvents(buildQuery(null));
      if (id !== requestId.current) return;
      setItems(page.items);
      setCursor(page.next_cursor);
    } catch (reason) {
      if (id !== requestId.current) return;
      setItems([]);
      setCursor(null);
      setError(String(reason));
    } finally {
      if (id === requestId.current) setLoading(false);
    }
  }, [buildQuery]);

  useEffect(() => {
    if (open) void load();
  }, [open, load]);

  useEffect(() => {
    if (!open) return;
    const handler = (event: KeyboardEvent) => {
      if (event.key === "Escape" && !log) close();
    };
    document.addEventListener("keydown", handler);
    return () => document.removeEventListener("keydown", handler);
  }, [open, close, log]);

  const loadMore = async () => {
    if (!cursor || loadingMore) return;
    setLoadingMore(true);
    try {
      const page = await fetchAutonomyEvents(buildQuery(cursor));
      setItems((prev) => [...prev, ...page.items]);
      setCursor(page.next_cursor);
    } catch (reason) {
      setError(String(reason));
    } finally {
      setLoadingMore(false);
    }
  };

  const openLog = async (runId: string) => {
    setLog({ runId, content: "", loading: true, error: false });
    try {
      const content = await fetchAutonomyTestLog(runId);
      setLog({ runId, content, loading: false, error: false });
    } catch {
      setLog({ runId, content: "", loading: false, error: true });
    }
  };

  if (!open) return null;

  const groups = groupEventsByDay(items);

  return (
    <div className="fixed inset-0 z-[300] flex flex-col bg-background">
      <header className="flex flex-shrink-0 items-center gap-3 border-b border-outline-variant/20 bg-surface px-4 py-3">
        <div className="flex min-w-0 items-center gap-2">
          <span className="text-sm font-semibold text-on-surface">
            {t("autonomy.observations_title")}
          </span>
          {!loading && !error && (
            <span className="text-[10px] text-on-surface-variant/45">
              {t("autonomy.observations_count", { count: items.length })}
            </span>
          )}
        </div>
        <div className="ml-auto flex items-center gap-2">
          <button
            type="button"
            onClick={() => void load()}
            disabled={loading}
            title={t("autonomy.refresh")}
            className="rounded-md p-1.5 text-on-surface-variant/45 hover:bg-surface-container hover:text-primary disabled:opacity-40"
          >
            <RefreshCw size={14} className={loading ? "animate-spin" : ""} />
          </button>
          <button
            type="button"
            onClick={close}
            title={t("autonomy.observations_close")}
            className="rounded-md p-1.5 text-on-surface-variant/45 hover:bg-surface-container hover:text-on-surface"
          >
            <X size={15} />
          </button>
        </div>
      </header>

      <div className="flex flex-shrink-0 flex-wrap items-center gap-1.5 border-b border-outline-variant/15 bg-surface px-4 py-2.5">
        {RANGE_KEYS.map(([key, labelKey]) => (
          <button
            key={key}
            type="button"
            onClick={() => setRange(key)}
            className={`rounded-full px-2.5 py-1 text-[10px] ${
              range === key
                ? "bg-primary/15 text-primary ring-1 ring-primary/30"
                : "bg-surface-container text-on-surface-variant hover:bg-primary/10"
            }`}
          >
            {t(labelKey)}
          </button>
        ))}
        <div className="mx-1 h-4 w-px bg-outline-variant/30" />
        {CHANNELS.map((channel) => (
          <button
            key={channel}
            type="button"
            onClick={() => setSource((current) => (current === channel ? null : channel))}
            className={`rounded-full px-2.5 py-1 text-[10px] ${
              source === channel
                ? "bg-primary/15 text-primary ring-1 ring-primary/30"
                : "bg-surface-container text-on-surface-variant hover:bg-primary/10"
            }`}
          >
            {channelLabel(channel, t)}
          </button>
        ))}
        {source && (
          <button
            type="button"
            onClick={() => setSource(null)}
            className="rounded-full px-2 py-1 text-[10px] text-on-surface-variant/50 hover:text-on-surface"
          >
            {t("autonomy.observations_all")}
          </button>
        )}
        <div className="relative ml-auto w-56">
          <Search
            size={13}
            className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-on-surface-variant/45"
          />
          <input
            value={search}
            onChange={(event) => setSearch(event.target.value)}
            placeholder={t("autonomy.observations_search")}
            className="w-full rounded-lg border border-outline-variant/25 bg-surface-container-lowest py-1.5 pl-8 pr-2 text-xs text-on-surface placeholder:text-on-surface-variant/40 outline-none focus:border-primary/40"
          />
        </div>
      </div>

      <div className="flex-1 overflow-y-auto px-4 py-3 cyber-scrollbar">
        {loading && (
          <div className="flex items-center justify-center gap-2 py-10 text-xs text-on-surface-variant/50">
            <Loader2 size={15} className="animate-spin" />
            {t("autonomy.observations_loading")}
          </div>
        )}
        {!loading && error && (
          <div className="rounded-xl border border-error/20 bg-error/5 px-3 py-2 text-2xs text-error">
            {t("autonomy.observations_error")}: {error}
          </div>
        )}
        {!loading && !error && items.length === 0 && (
          <div className="flex items-center justify-center py-12 text-xs text-on-surface-variant/45">
            {t("autonomy.observations_empty")}
          </div>
        )}
        {!loading &&
          !error &&
          groups.map((group) => (
            <section key={group.key} className="mb-4">
              <div className="mb-1.5 text-[10px] font-semibold uppercase tracking-wider text-on-surface-variant/45">
                {formatDayLabel(group.key)}
              </div>
              <div className="space-y-2">
                {group.items.map((event) => (
                  <EventRow key={event.id} event={event} onOpenLog={openLog} />
                ))}
              </div>
            </section>
          ))}
        {!loading && !error && items.length > 0 && (
          <div className="flex justify-center pb-4">
            {cursor ? (
              <button
                type="button"
                onClick={() => void loadMore()}
                disabled={loadingMore}
                className="inline-flex items-center gap-1.5 rounded-lg border border-outline-variant/30 px-3 py-1.5 text-xs text-primary hover:bg-primary/5 disabled:opacity-40"
              >
                {loadingMore && <Loader2 size={12} className="animate-spin" />}
                {t("autonomy.observations_load_more")}
              </button>
            ) : (
              <span className="text-[10px] text-on-surface-variant/35">
                {t("autonomy.observations_end")}
              </span>
            )}
          </div>
        )}
      </div>

      {log && (
        <div
          className="fixed inset-0 z-[320] flex items-center justify-center bg-black/40 p-6"
          onClick={() => setLog(null)}
        >
          <div
            className="flex max-h-[70vh] w-full max-w-2xl flex-col rounded-2xl border border-outline-variant/30 bg-surface shadow-2xl"
            onClick={(event) => event.stopPropagation()}
          >
            <div className="flex items-center justify-between border-b border-outline-variant/20 px-4 py-2.5">
              <span className="text-xs font-semibold text-on-surface">
                {t("autonomy.observations_log_title")}
              </span>
              <button
                type="button"
                onClick={() => setLog(null)}
                className="rounded-md p-1 text-on-surface-variant/45 hover:text-on-surface"
              >
                <X size={14} />
              </button>
            </div>
            <pre className="flex-1 overflow-auto whitespace-pre-wrap p-4 text-[11px] leading-relaxed text-on-surface-variant cyber-scrollbar">
              {log.loading
                ? t("autonomy.observations_loading")
                : log.error
                  ? t("autonomy.observations_error")
                  : log.content}
            </pre>
          </div>
        </div>
      )}
    </div>
  );
}
