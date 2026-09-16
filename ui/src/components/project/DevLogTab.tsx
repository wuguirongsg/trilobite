import { ExternalLink, FileText, Loader2, Search, X } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useT, type I18nKey } from "../../i18n";
import { api } from "../../lib/tauri";
import { useFileStore } from "../../stores/fileStore";
import { useUiStore } from "../../stores/uiStore";
import { devLogListParams } from "../../lib/taskCompletion";
import type { DevLogEntry, ProjectDetail } from "../../types";

/** 开发日志类型：与 Rust DEV_LOG_TYPES 一致。 */
const DEV_LOG_TYPES = ["decision", "constraint", "run_summary", "rejected", "milestone"] as const;
type DevLogType = (typeof DEV_LOG_TYPES)[number];

const PAGE_SIZE = 30;

/**
 * 默认视图「主要记录」：排除高频、低信息量的 run_summary（仅异常运行才会写入）。
 * `all` 保持字面全部，用户可显式切换查看运行摘要。
 */
const PRIMARY_FILTER = "primary" as const;
type DevLogFilter = DevLogType | typeof PRIMARY_FILTER | "all";

function relativeLabel(
  iso: string,
  t: (key: I18nKey, vars?: Record<string, string | number>) => string,
): string {
  const ts = Date.parse(iso);
  if (Number.isNaN(ts)) return iso;
  const days = Math.max(0, Math.round((Date.now() - ts) / 86_400_000));
  if (days === 0) return t("project.relative.today");
  if (days === 1) return t("project.relative.yesterday");
  return t("project.relative.days_ago", { days });
}

/** 引用可能是工作区文件路径、`task:<id>`、`run:<id>` 等；仅文件路径可跳转。 */
function isOpenableRef(ref: string): boolean {
  if (!ref || ref.includes(":")) return false;
  return ref.includes("/") || /\.[a-z0-9]{1,6}$/i.test(ref);
}

function typeAccent(type: string): string {
  switch (type) {
    case "decision":
      return "border-l-primary bg-primary/5";
    case "constraint":
      return "border-l-amber-500 bg-amber-500/5";
    case "rejected":
      return "border-l-error bg-error/5";
    case "milestone":
      return "border-l-emerald-500 bg-emerald-500/5";
    default:
      return "border-l-outline-variant/40 bg-surface-container/40";
  }
}

export function DevLogTab({ detail }: { detail: ProjectDetail }) {
  const t = useT();
  const openFile = useFileStore((s) => s.openFile);
  const setView = useUiStore((s) => s.setView);
  const projectId = detail.project.id;

  const [typeFilter, setTypeFilter] = useState<DevLogFilter>(PRIMARY_FILTER);
  const [searchInput, setSearchInput] = useState("");
  const [query, setQuery] = useState("");
  const [entries, setEntries] = useState<DevLogEntry[]>([]);
  const [loading, setLoading] = useState(false);
  const [loadingMore, setLoadingMore] = useState(false);
  const [reachedEnd, setReachedEnd] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // 关键字输入去抖，避免每次按键都打后端。
  useEffect(() => {
    const id = window.setTimeout(() => setQuery(searchInput.trim()), 300);
    return () => window.clearTimeout(id);
  }, [searchInput]);

  const requestSeq = useRef(0);

  const loadFirstPage = useCallback(async () => {
    const seq = ++requestSeq.current;
    setLoading(true);
    setError(null);
    try {
      const rows = await api.listDevLog(projectId, {
        ...devLogListParams(typeFilter),
        query: query || undefined,
        limit: PAGE_SIZE,
      });
      if (seq !== requestSeq.current) return; // stale response, drop
      setEntries(rows);
      setReachedEnd(rows.length < PAGE_SIZE);
    } catch (e) {
      if (seq !== requestSeq.current) return;
      setError(String(e));
      setEntries([]);
      setReachedEnd(true);
    } finally {
      if (seq === requestSeq.current) setLoading(false);
    }
  }, [projectId, typeFilter, query]);

  useEffect(() => {
    void loadFirstPage();
  }, [loadFirstPage]);

  async function loadMore() {
    if (loadingMore || reachedEnd || entries.length === 0) return;
    const last = entries[entries.length - 1];
    setLoadingMore(true);
    setError(null);
    try {
      const rows = await api.listDevLog(projectId, {
        ...devLogListParams(typeFilter),
        query: query || undefined,
        limit: PAGE_SIZE,
        before: last.createdAt,
      });
      setEntries((prev) => [...prev, ...rows]);
      setReachedEnd(rows.length < PAGE_SIZE);
    } catch (e) {
      setError(String(e));
    } finally {
      setLoadingMore(false);
    }
  }

  async function openRef(ref: string) {
    if (!isOpenableRef(ref)) return;
    const ok = await openFile(ref);
    if (ok) await setView("workspace");
  }

  const hasFilters = typeFilter !== PRIMARY_FILTER || query.length > 0;
  const filterOptions = useMemo(
    () => [PRIMARY_FILTER, "all", ...DEV_LOG_TYPES] as const,
    [],
  );

  return (
    <div className="space-y-4">
      <div>
        <h2 className="text-xl font-semibold text-on-surface">{t("project.dev_log.title")}</h2>
        <p className="mt-1 text-sm text-on-surface-variant/60">{t("project.dev_log.subtitle")}</p>
      </div>

      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div className="flex flex-wrap items-center gap-1.5">
          {filterOptions.map((option) => {
            const active = typeFilter === option;
            const label =
              option === "all"
                ? t("project.dev_log.filter_all")
                : option === PRIMARY_FILTER
                  ? t("project.dev_log.filter_primary")
                  : t(`project.dev_log.filter_type.${option}` as I18nKey);
            return (
              <button
                key={option}
                type="button"
                onClick={() => setTypeFilter(option)}
                className={`h-8 rounded-lg px-3 text-xs transition-colors ${
                  active
                    ? "bg-primary text-on-primary"
                    : "bg-surface-container text-on-surface-variant hover:bg-surface-container-high"
                }`}
              >
                {label}
              </button>
            );
          })}
        </div>
        <div className="relative sm:w-64">
          <Search size={13} className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-on-surface-variant/45" />
          <input
            value={searchInput}
            onChange={(e) => setSearchInput(e.target.value)}
            placeholder={t("project.dev_log.search_placeholder")}
            className="h-9 w-full rounded-lg border border-outline-variant/25 bg-surface pl-8 pr-8 text-sm"
          />
          {searchInput && (
            <button
              type="button"
              onClick={() => setSearchInput("")}
              title={t("project.dev_log.clear_search")}
              className="absolute right-2 top-1/2 -translate-y-1/2 rounded p-0.5 text-on-surface-variant/45 hover:text-on-surface"
            >
              <X size={13} />
            </button>
          )}
        </div>
      </div>

      {error && (
        <div className="rounded-lg border border-error/30 bg-error/5 px-3 py-2 text-sm text-error">
          {t("project.dev_log.load_failed")}: {error}
        </div>
      )}

      {loading ? (
        <div className="flex items-center justify-center gap-2 py-16 text-on-surface-variant/50">
          <Loader2 size={18} className="animate-spin" />
        </div>
      ) : entries.length === 0 ? (
        <div className="rounded-xl border border-outline-variant/20 bg-surface-container-lowest px-4 py-12 text-center">
          <div className="text-sm text-on-surface-variant/55">
            {hasFilters ? t("project.dev_log.no_matches") : t("project.dev_log.empty")}
          </div>
          <div className="mt-1 text-2xs text-on-surface-variant/40">
            {hasFilters ? t("project.dev_log.no_matches_hint") : t("project.dev_log.empty_hint")}
          </div>
        </div>
      ) : (
        <>
          <div className="space-y-2">
            {entries.map((entry) => {
              const typeLabel = DEV_LOG_TYPES.includes(entry.type as DevLogType)
                ? t(`project.dev_log.filter_type.${entry.type}` as I18nKey)
                : entry.type;
              return (
                <article
                  key={entry.id}
                  className={`rounded-lg border border-l-2 border-outline-variant/15 p-3 ${typeAccent(entry.type)}`}
                >
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="rounded-full border border-outline-variant/25 bg-surface-container px-2 py-0.5 text-3xs font-medium text-on-surface-variant">
                      {typeLabel}
                    </span>
                    <span className="text-2xs text-on-surface-variant/45">
                      {relativeLabel(entry.createdAt, t)}
                    </span>
                    <span className="text-2xs text-on-surface-variant/40">
                      {t("project.dev_log.author")}: {entry.author}
                    </span>
                  </div>
                  {entry.summary && (
                    <div className="mt-1.5 text-sm text-on-surface">{entry.summary}</div>
                  )}
                  {entry.detail && (
                    <p className="mt-1 whitespace-pre-wrap text-2xs leading-relaxed text-on-surface-variant/65">
                      {entry.detail}
                    </p>
                  )}
                  {entry.refs.length > 0 && (
                    <div className="mt-2 flex flex-wrap items-center gap-1.5">
                      <span className="text-3xs text-on-surface-variant/40">{t("project.dev_log.refs")}:</span>
                      {entry.refs.map((ref) => {
                        const openable = isOpenableRef(ref);
                        return openable ? (
                          <button
                            key={ref}
                            type="button"
                            onClick={() => void openRef(ref)}
                            className="inline-flex items-center gap-1 rounded border border-primary/25 bg-primary/5 px-1.5 py-0.5 font-mono text-3xs text-primary hover:bg-primary/10"
                          >
                            <FileText size={10} />
                            {ref}
                            <ExternalLink size={9} />
                          </button>
                        ) : (
                          <span
                            key={ref}
                            className="rounded border border-outline-variant/25 bg-surface-container px-1.5 py-0.5 font-mono text-3xs text-on-surface-variant/60"
                          >
                            {ref}
                          </span>
                        );
                      })}
                    </div>
                  )}
                </article>
              );
            })}
          </div>

          <div className="flex items-center justify-center pt-1">
            {reachedEnd ? (
              <span className="text-2xs text-on-surface-variant/35">{t("project.dev_log.all_loaded")}</span>
            ) : (
              <button
                type="button"
                disabled={loadingMore}
                onClick={() => void loadMore()}
                className="h-9 rounded-lg border border-outline-variant/25 px-4 text-xs text-on-surface-variant hover:bg-surface-container disabled:opacity-50"
              >
                {loadingMore ? t("project.dev_log.loading_more") : t("project.dev_log.load_more")}
              </button>
            )}
          </div>
        </>
      )}
    </div>
  );
}
