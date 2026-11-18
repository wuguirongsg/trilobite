import { ChevronLeft, ChevronRight } from "lucide-react";
import { useT } from "../../i18n";
import { PAGE_SIZE_OPTIONS } from "../../lib/pagination";

export interface PaginationProps {
  page: number;
  pageCount: number;
  total: number;
  start: number;
  end: number;
  pageSize: number;
  onPageChange: (page: number) => void;
  /** 不传则不显示每页条数选择。 */
  onPageSizeChange?: (size: number) => void;
  /** 紧凑形态：只显示区间与翻页箭头，用于看板列底。 */
  compact?: boolean;
  className?: string;
}

const ARROW_CLASS =
  "flex h-7 w-7 shrink-0 items-center justify-center rounded-lg border border-outline-variant/25 text-on-surface-variant transition-colors hover:bg-surface-container disabled:pointer-events-none disabled:opacity-35";

/** 通用分页条：页码、区间、总数与每页条数。 */
export function Pagination({
  page,
  pageCount,
  total,
  start,
  end,
  pageSize,
  onPageChange,
  onPageSizeChange,
  compact = false,
  className = "",
}: PaginationProps) {
  const t = useT();
  if (total === 0) return null;

  const canPrev = page > 1;
  const canNext = page < pageCount;

  if (compact) {
    return (
      <div
        className={`flex items-center justify-between gap-1 border-t border-outline-variant/15 px-2 py-1.5 text-2xs text-on-surface-variant/55 ${className}`}
      >
        <span className="font-mono tabular-nums">
          {t("pagination.range", { start, end, total })}
        </span>
        <span className="flex items-center gap-1">
          <button
            type="button"
            aria-label={t("pagination.prev")}
            title={t("pagination.prev")}
            disabled={!canPrev}
            onClick={() => onPageChange(page - 1)}
            className="flex h-5 w-5 items-center justify-center rounded border border-outline-variant/25 text-on-surface-variant transition-colors hover:bg-surface-container disabled:pointer-events-none disabled:opacity-30"
          >
            <ChevronLeft size={12} />
          </button>
          <span className="font-mono tabular-nums">
            {page}/{pageCount}
          </span>
          <button
            type="button"
            aria-label={t("pagination.next")}
            title={t("pagination.next")}
            disabled={!canNext}
            onClick={() => onPageChange(page + 1)}
            className="flex h-5 w-5 items-center justify-center rounded border border-outline-variant/25 text-on-surface-variant transition-colors hover:bg-surface-container disabled:pointer-events-none disabled:opacity-30"
          >
            <ChevronRight size={12} />
          </button>
        </span>
      </div>
    );
  }

  return (
    <div
      className={`flex flex-wrap items-center justify-between gap-3 border-t border-outline-variant/15 bg-surface/60 px-4 py-2 text-2xs text-on-surface-variant/60 ${className}`}
    >
      <span className="flex items-center gap-2">
        <span>{t("pagination.total", { total })}</span>
        <span className="text-on-surface-variant/30">·</span>
        <span className="font-mono tabular-nums">{t("pagination.page_of", { page, pageCount })}</span>
      </span>
      <span className="flex items-center gap-2">
        {onPageSizeChange && (
          <label className="flex items-center gap-1.5">
            <span>{t("pagination.per_page")}</span>
            <select
              value={pageSize}
              onChange={(event) => onPageSizeChange(Number(event.target.value))}
              className="rounded-md border border-outline-variant/30 bg-surface-container px-1.5 py-1 text-2xs text-on-surface focus:border-primary focus:outline-none"
            >
              {PAGE_SIZE_OPTIONS.map((size) => (
                <option key={size} value={size}>
                  {size}
                </option>
              ))}
            </select>
          </label>
        )}
        <button
          type="button"
          aria-label={t("pagination.prev")}
          title={t("pagination.prev")}
          disabled={!canPrev}
          onClick={() => onPageChange(page - 1)}
          className={ARROW_CLASS}
        >
          <ChevronLeft size={14} />
        </button>
        <button
          type="button"
          aria-label={t("pagination.next")}
          title={t("pagination.next")}
          disabled={!canNext}
          onClick={() => onPageChange(page + 1)}
          className={ARROW_CLASS}
        >
          <ChevronRight size={14} />
        </button>
      </span>
    </div>
  );
}
