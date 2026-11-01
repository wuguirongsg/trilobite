import { useEffect, useMemo, useState } from "react";
import {
  AlertTriangle,
  Brain,
  ChevronDown,
  ChevronUp,
  FileText,
  RefreshCw,
  Search,
  Trash2,
} from "lucide-react";
import {
  deleteEventMemory,
  fetchEventMemoryEvents,
  fetchEventMemoryOverview,
  fetchEventMemorySource,
  fetchEventMemoryStatus,
  memoryErrorReason,
  refreshEventMemoryOverview,
  retryEventMemoryCapture,
  type EventMemoryItem,
  type EventMemoryOverview,
  type EventMemoryStatus,
} from "../../lib/memory";
import { useT } from "../../i18n";
import { ConfirmDialog } from "../ConfirmDialog";

const KIND_LABEL: Record<string, string> = {
  requirement: "需求",
  decision: "决定",
  action: "执行",
  result: "结果",
  error: "错误",
  correction: "更正",
  discussion: "讨论",
  legacy: "旧记录",
};

const EVIDENCE_LABEL: Record<string, string> = {
  stated: "转述",
  reported: "自述",
  observed: "观察",
  verified: "已核验",
};

const KIND_FILTERS = ["requirement", "decision", "action", "result", "error", "correction", "discussion", "legacy"];

function formatTime(ts?: number | null): string {
  if (!ts) return "—";
  try {
    return new Date(ts * 1000).toLocaleString();
  } catch {
    return "—";
  }
}

export function EventMemorySection() {
  const t = useT();
  const [status, setStatus] = useState<EventMemoryStatus | null>(null);
  const [overview, setOverview] = useState<EventMemoryOverview | null>(null);
  const [items, setItems] = useState<EventMemoryItem[]>([]);
  const [cursor, setCursor] = useState<string | null>(null);
  const [hasMore, setHasMore] = useState(false);
  const [query, setQuery] = useState("");
  const [appliedQuery, setAppliedQuery] = useState("");
  const [kind, setKind] = useState("");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [expandedId, setExpandedId] = useState<string | null>(null);
  const [source, setSource] = useState<{ state: string; text?: string } | null>(null);
  const [pendingDeleteId, setPendingDeleteId] = useState<string | null>(null);

  const queueStates = status?.capture.queue.states ?? {};
  const pendingCount = (queueStates.pending ?? 0) + (queueStates.running ?? 0);
  const failedCount = queueStates.failed ?? 0;

  const loadStatus = async () => {
    try {
      setStatus(await fetchEventMemoryStatus());
    } catch (e) {
      setError(`${t("settings.memory.events.load_failed")} ${memoryErrorReason(e)}`);
    }
  };

  const loadOverview = async () => {
    try {
      setOverview(await fetchEventMemoryOverview());
    } catch (e) {
      setError(`${t("settings.memory.events.load_failed")} ${memoryErrorReason(e)}`);
    }
  };

  const loadPage = async (reset: boolean, from?: string | null) => {
    setLoading(true);
    setError("");
    try {
      const page = await fetchEventMemoryEvents({
        query: appliedQuery,
        kind,
        cursor: reset ? undefined : from ?? undefined,
        limit: 20,
      });
      setItems((prev) => (reset ? page.items : [...prev, ...page.items]));
      setCursor(page.next_cursor ?? null);
      setHasMore(Boolean(page.has_more));
      if (page.degraded) setNotice(t("settings.memory.events.degraded"));
    } catch (e) {
      setError(`${t("settings.memory.events.load_failed")} ${memoryErrorReason(e)}`);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void loadStatus();
    void loadOverview();
    void loadPage(true);
    // 首次进入只加载一次；后续由用户操作显式触发。
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const applySearch = () => {
    setAppliedQuery(query.trim());
    setCursor(null);
    void loadPage(true);
  };

  const refreshOverview = async () => {
    setBusy("overview");
    setNotice("");
    try {
      await refreshEventMemoryOverview();
      setNotice(t("settings.memory.events.overview_refreshing"));
      // 生成在后台进行；短暂等待后再取一次，避免显示成"没变化"。
      setTimeout(() => {
        void loadOverview();
        void loadStatus();
      }, 2500);
    } catch (e) {
      setError(`${t("settings.memory.events.load_failed")} ${memoryErrorReason(e)}`);
    } finally {
      setBusy("");
    }
  };

  const retryFailed = async () => {
    setBusy("retry");
    setNotice("");
    try {
      const count = await retryEventMemoryCapture();
      setNotice(t("settings.memory.events.retried").replace("{{count}}", String(count)));
      void loadStatus();
    } catch (e) {
      setError(`${t("settings.memory.events.load_failed")} ${memoryErrorReason(e)}`);
    } finally {
      setBusy("");
    }
  };

  const toggleSource = async (item: EventMemoryItem) => {
    if (expandedId === item.event_id) {
      setExpandedId(null);
      setSource(null);
      return;
    }
    setExpandedId(item.event_id);
    setSource(null);
    try {
      setSource(await fetchEventMemorySource(item.event_id));
    } catch (e) {
      setSource({ state: "error", text: String(e) });
    }
  };

  const confirmDelete = async () => {
    if (!pendingDeleteId) return;
    const target = pendingDeleteId;
    setBusy("delete");
    try {
      await deleteEventMemory(target);
      setItems((prev) => prev.filter((item) => item.event_id !== target));
      if (expandedId === target) {
        setExpandedId(null);
        setSource(null);
      }
      setNotice(t("settings.memory.events.deleted"));
      setPendingDeleteId(null);
      void loadOverview();
      void loadStatus();
    } catch (e) {
      setError(`${t("settings.memory.events.load_failed")} ${memoryErrorReason(e)}`);
      setPendingDeleteId(null);
    } finally {
      setBusy("");
    }
  };

  const overviewBody = useMemo(() => {
    if (!overview) return "";
    if (overview.state === "invalidated") return "";
    return overview.text;
  }, [overview]);

  return (
    <div className="space-y-5 border-t border-outline-variant/40 pt-6">
      <div className="flex items-start justify-between gap-4">
        <div>
          <h2 className="flex items-center gap-2 text-lg font-semibold text-on-surface">
            <FileText size={16} />
            {t("settings.memory.events.title")}
          </h2>
          <p className="mt-1 text-sm text-on-surface-variant">{t("settings.memory.events.subtitle")}</p>
        </div>
        <div className="flex shrink-0 items-center gap-2">
          <button
            type="button"
            onClick={() => {
              void loadStatus();
              void loadOverview();
              void loadPage(true);
            }}
            className="flex items-center gap-1.5 rounded-md border border-outline-variant/40 px-2.5 py-1.5 text-xs text-on-surface-variant hover:bg-surface-container-high"
          >
            <RefreshCw size={12} className={loading ? "animate-spin" : ""} />
            {t("common.retry")}
          </button>
          <button
            type="button"
            onClick={() => void retryFailed()}
            disabled={!failedCount || busy === "retry"}
            className="flex items-center gap-1.5 rounded-md border border-outline-variant/40 px-2.5 py-1.5 text-xs text-on-surface-variant hover:bg-surface-container-high disabled:opacity-40"
          >
            <AlertTriangle size={12} />
            {t("settings.memory.events.retry")}
          </button>
        </div>
      </div>

      {error && (
        <div className="rounded-md border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700">{error}</div>
      )}
      {notice && (
        <div className="rounded-md border border-outline-variant/40 bg-surface-container-low px-3 py-2 text-xs text-on-surface-variant">
          {notice}
        </div>
      )}

      <div className="flex flex-wrap items-center gap-x-6 gap-y-1 text-xs text-on-surface-variant">
        <span>
          {t("settings.memory.events.queue")}:{" "}
          {t("settings.memory.events.queue_states")
            .replace("{{pending}}", String(pendingCount))
            .replace("{{failed}}", String(failedCount))}
        </span>
        <span>
          {t("settings.memory.events.index")}:{" "}
          {t("settings.memory.events.index_state").replace("{{state}}", status?.index.state ?? "—")}
          {typeof status?.index.rows === "number" ? ` · ${status.index.rows}` : ""}
        </span>
        {status?.index.error && <span className="text-amber-700">{status.index.error}</span>}
      </div>

      <section className="rounded-lg border border-outline-variant/40 p-4">
        <div className="flex items-start justify-between gap-3">
          <h3 className="flex items-center gap-2 text-sm font-medium text-on-surface">
            <Brain size={14} />
            {t("settings.memory.events.overview_title")}
          </h3>
          <button
            type="button"
            onClick={() => void refreshOverview()}
            disabled={busy === "overview"}
            className="flex items-center gap-1.5 rounded-md border border-outline-variant/40 px-2.5 py-1.5 text-xs text-on-surface-variant hover:bg-surface-container-high disabled:opacity-40"
          >
            <RefreshCw size={12} className={busy === "overview" ? "animate-spin" : ""} />
            {t("settings.memory.events.overview_refresh")}
          </button>
        </div>

        {overview?.state === "invalidated" ? (
          <p className="mt-3 text-sm text-amber-700">{t("settings.memory.events.overview_invalidated")}</p>
        ) : overviewBody ? (
          <pre className="mt-3 max-h-72 overflow-auto whitespace-pre-wrap break-words text-sm leading-relaxed text-on-surface">
            {overviewBody}
          </pre>
        ) : (
          <p className="mt-3 text-sm text-on-surface-variant">{t("settings.memory.events.overview_empty")}</p>
        )}

        {overview && (
          <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-on-surface-variant">
            <span>{t("settings.memory.events.overview_updated").replace("{{time}}", formatTime(overview.updated_at))}</span>
            <span>
              {t("settings.memory.events.overview_capacity")
                .replace("{{chars}}", String(overview.chars))
                .replace("{{max}}", String(overview.max_chars))}
            </span>
            {overview.pending_events && <span className="text-amber-700">{t("settings.memory.events.overview_pending")}</span>}
            {overview.error && (
              <span className="text-red-600">
                {t("settings.memory.events.overview_error").replace("{{error}}", overview.error)}
              </span>
            )}
          </div>
        )}
      </section>

      <section>
        <h3 className="mb-2 text-sm font-medium text-on-surface">{t("settings.memory.events.detail_title")}</h3>
        <div className="flex flex-wrap items-center gap-2">
          <div className="flex min-w-[220px] flex-1 items-center gap-1.5 rounded-md border border-outline-variant/40 px-2.5 py-1.5">
            <Search size={12} className="text-on-surface-variant" />
            <input
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === "Enter") applySearch();
              }}
              placeholder={t("settings.memory.events.search_placeholder")}
              className="w-full bg-transparent text-xs text-on-surface outline-none placeholder:text-on-surface-variant/60"
            />
          </div>
          <select
            value={kind}
            onChange={(event) => {
              setKind(event.target.value);
              setCursor(null);
              void loadPage(true);
            }}
            className="rounded-md border border-outline-variant/40 bg-transparent px-2 py-1.5 text-xs text-on-surface-variant"
          >
            <option value="">{t("settings.memory.events.kind_all")}</option>
            {KIND_FILTERS.map((value) => (
              <option key={value} value={value}>
                {KIND_LABEL[value] ?? value}
              </option>
            ))}
          </select>
          <button
            type="button"
            onClick={applySearch}
            className="rounded-md border border-outline-variant/40 px-2.5 py-1.5 text-xs text-on-surface-variant hover:bg-surface-container-high"
          >
            {t("settings.memory.events.search")}
          </button>
        </div>

        <div className="mt-3 space-y-2">
          {loading && !items.length && (
            <div className="flex items-center gap-2 text-sm text-on-surface-variant">
              <RefreshCw size={14} className="animate-spin" />
              {t("settings.memory.events.loading")}
            </div>
          )}

          {!loading && !items.length && (
            <div className="rounded-lg border border-dashed border-outline-variant/50 px-4 py-6 text-center">
              <p className="text-sm text-on-surface-variant">
                {appliedQuery ? t("settings.memory.events.no_result") : t("settings.memory.events.empty")}
              </p>
              {!appliedQuery && (
                <p className="mt-1 text-xs text-on-surface-variant/70">{t("settings.memory.events.empty_hint")}</p>
              )}
            </div>
          )}

          {items.map((item) => (
            <div key={item.event_id} className="rounded-lg border border-outline-variant/40 p-3">
              <div className="flex items-start justify-between gap-3">
                <div className="min-w-0">
                  <p className="truncate text-sm font-medium text-on-surface">{item.title}</p>
                  <p className="mt-0.5 line-clamp-2 text-xs text-on-surface-variant">{item.description}</p>
                  <div className="mt-1.5 flex flex-wrap items-center gap-1.5 text-[11px] text-on-surface-variant">
                    <span className="rounded bg-surface-container-high px-1.5 py-0.5">
                      {KIND_LABEL[item.kind] ?? item.kind}
                    </span>
                    <span className="rounded bg-surface-container-high px-1.5 py-0.5">
                      {EVIDENCE_LABEL[item.evidence_state] ?? item.evidence_state}
                    </span>
                    <span>{formatTime(item.occurred_at)}</span>
                    <span>{item.project_id || t("settings.memory.events.scope_global")}</span>
                  </div>
                </div>
                <div className="flex shrink-0 items-center gap-1">
                  <button
                    type="button"
                    onClick={() => void toggleSource(item)}
                    className="flex items-center gap-1 rounded-md border border-outline-variant/40 px-2 py-1 text-[11px] text-on-surface-variant hover:bg-surface-container-high"
                  >
                    {expandedId === item.event_id ? <ChevronUp size={11} /> : <ChevronDown size={11} />}
                    {expandedId === item.event_id
                      ? t("settings.memory.events.source_hide")
                      : t("settings.memory.events.source")}
                  </button>
                  <button
                    type="button"
                    onClick={() => setPendingDeleteId(item.event_id)}
                    className="flex items-center gap-1 rounded-md border border-red-200 px-2 py-1 text-[11px] text-red-600 hover:bg-red-50"
                  >
                    <Trash2 size={11} />
                    {t("settings.memory.events.delete")}
                  </button>
                </div>
              </div>

              {expandedId === item.event_id && (
                <div className="mt-2 rounded-md bg-surface-container-low p-2.5">
                  {!source && <p className="text-xs text-on-surface-variant">{t("settings.memory.events.loading")}</p>}
                  {source?.state === "ready" && (
                    <pre className="max-h-56 overflow-auto whitespace-pre-wrap break-words text-xs text-on-surface-variant">
                      {source.text}
                    </pre>
                  )}
                  {source?.state === "source_unavailable" && (
                    <p className="text-xs text-amber-700">{t("settings.memory.events.source_unavailable")}</p>
                  )}
                  {source?.state === "source_changed" && (
                    <p className="text-xs text-amber-700">{t("settings.memory.events.source_changed")}</p>
                  )}
                  {source && !["ready", "source_unavailable", "source_changed"].includes(source.state) && (
                    <p className="text-xs text-red-600">{source.text ?? source.state}</p>
                  )}
                </div>
              )}
            </div>
          ))}
        </div>

        {hasMore && (
          <button
            type="button"
            onClick={() => void loadPage(false, cursor)}
            disabled={loading}
            className="mt-3 w-full rounded-md border border-outline-variant/40 py-1.5 text-xs text-on-surface-variant hover:bg-surface-container-high disabled:opacity-40"
          >
            {loading ? t("settings.memory.events.loading") : t("settings.memory.events.load_more")}
          </button>
        )}
      </section>

      {pendingDeleteId && (
        <ConfirmDialog
          title={t("settings.memory.events.delete_confirm_title")}
          message={t("settings.memory.events.delete_confirm")}
          confirmLabel={t("common.delete_confirm_action")}
          cancelLabel={t("common.cancel")}
          busy={busy === "delete"}
          onCancel={() => {
            if (busy === "delete") return;
            setPendingDeleteId(null);
          }}
          onConfirm={() => void confirmDelete()}
        />
      )}
    </div>
  );
}
