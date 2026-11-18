import type { MouseEventHandler, ReactNode } from "react";

interface HistoryListTag {
  label: string;
  onClick?: MouseEventHandler<HTMLSpanElement>;
}

export function HistoryListItem({
  title,
  active,
  depth = 0,
  colorHex,
  leading,
  meta,
  summary,
  tags,
  action,
  onClick,
  onMouseEnter,
  onMouseLeave,
  onContextMenu,
  dataNoteId,
  dataNoteTitle,
  titleClassName,
  titleLines = 1,
  className = "",
  buttonClassName = "",
}: {
  title: string;
  active?: boolean;
  depth?: number;
  colorHex?: string;
  leading?: ReactNode;
  meta?: ReactNode;
  summary?: ReactNode;
  tags?: HistoryListTag[];
  action?: ReactNode;
  onClick: () => void;
  onMouseEnter?: MouseEventHandler<HTMLDivElement>;
  onMouseLeave?: MouseEventHandler<HTMLDivElement>;
  onContextMenu?: MouseEventHandler<HTMLDivElement>;
  dataNoteId?: string;
  dataNoteTitle?: string;
  titleClassName?: string;
  titleLines?: 1 | 2;
  className?: string;
  buttonClassName?: string;
}) {
  const titleTone =
    titleClassName ??
    (active ? "font-semibold text-on-surface" : "font-medium text-on-surface/90");
  const titleOverflowClass =
    titleLines === 2
      ? "line-clamp-2 break-words"
      : "truncate";

  return (
    <div
      className={`group/history-list-item relative flex flex-col rounded-lg shadow-[2px_-2px_5px_rgba(24,24,22,0.10)] dark:shadow-[0_0_0_1px_rgba(255,255,255,0.07),0_2px_8px_rgba(0,0,0,0.45)] ${className}`}
      onMouseEnter={onMouseEnter}
      onMouseLeave={onMouseLeave}
      onContextMenu={onContextMenu}
    >
      <div
        className="absolute inset-0 pointer-events-none rounded-t-lg overflow-hidden"
        aria-hidden="true"
      >
        <div
          style={{
            position: "absolute",
            top: 0,
            right: 14,
            left: "33%",
            height: "1px",
            background: `linear-gradient(to left, ${colorHex ?? "var(--inknode-note-meta)"} 0%, transparent 100%)`,
            opacity: colorHex ? 0.75 : 0.4,
          }}
        />
        <div
          style={{
            position: "absolute",
            top: 14,
            right: 0,
            height: "62%",
            width: "1px",
            background: `linear-gradient(to bottom, ${colorHex ?? "var(--inknode-note-meta)"} 0%, transparent 100%)`,
            opacity: colorHex ? 0.75 : 0.4,
          }}
        />
        <div
          style={{
            position: "absolute",
            top: 0,
            right: 0,
            width: 14,
            height: 14,
            backgroundColor: "var(--inknode-hairline)",
            clipPath: "polygon(0 0, 100% 0, 100% 100%)",
          }}
        />
      </div>

      <button
        onClick={onClick}
        data-note-id={dataNoteId}
        data-note-title={dataNoteTitle}
        style={{
          paddingLeft: `${10 + depth * 14}px`,
          backgroundColor: colorHex
            ? `color-mix(in srgb, ${colorHex} ${active ? 14 : 8}%, var(--ink-surface-container-lowest))`
            : active
              ? "var(--ink-surface-container)"
              : "var(--ink-surface-container-lowest)",
        }}
        className={`
          relative flex w-full select-none flex-col rounded-t-lg py-2.5 pr-8 text-left
          transition-colors duration-100 hover:bg-surface-container-low/70
          ${buttonClassName}
        `}
      >
        <div className="flex w-full min-w-0 items-start gap-2.5">
          {leading && (
            <div className="mt-0.5 flex h-6 w-6 flex-shrink-0 items-center justify-center rounded-lg bg-surface-container/70 text-on-surface-variant/55 transition-colors group-hover/history-list-item:bg-primary/10 group-hover/history-list-item:text-primary">
              {leading}
            </div>
          )}
          <div className="min-w-0 flex-1">
            <div className="flex w-full min-w-0 items-start justify-between gap-1.5">
              <span className={`min-w-0 flex-1 text-[13px] leading-snug ${titleOverflowClass} ${titleTone}`}>
                {title}
              </span>
              {meta && (
                <div className="flex flex-shrink-0 items-center gap-1 text-[10px] tabular-nums leading-none text-on-surface-variant/45">
                  {meta}
                </div>
              )}
            </div>

            {summary && (
              <p
                className="mt-1 w-full truncate text-[11px] leading-snug"
                style={{ color: "var(--inknode-note-meta)" }}
              >
                {summary}
              </p>
            )}

            {tags && tags.length > 0 && (
              <div className="mt-1.5 flex flex-wrap gap-1">
                {tags.map((tag) => (
                  <span
                    key={tag.label}
                    onClick={tag.onClick}
                    className="cursor-pointer rounded-full px-1.5 text-[10px] font-medium leading-[14px] transition-colors"
                    style={{
                      color: "var(--inknode-note-tag)",
                      backgroundColor: "color-mix(in srgb, var(--inknode-note-tag) 12%, transparent)",
                    }}
                  >
                    {tag.label}
                  </span>
                ))}
              </div>
            )}
          </div>
        </div>
      </button>

      {action && (
        <div className="absolute right-1.5 top-1/2 z-10 -translate-y-1/2">
          {action}
        </div>
      )}
    </div>
  );
}
