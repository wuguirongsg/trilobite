import type { PointerEvent } from "react";

/**
 * 图表预览右下角的拖拽手柄：平时半透明可见，hover 时高亮主色，
 * 24px 命中区便于拖动。需放在 `group/diagram relative` 容器内。
 */
export function ResizeHandle({
  onPointerDown,
}: {
  onPointerDown: (event: PointerEvent) => void;
}) {
  return (
    <span
      role="presentation"
      aria-label="拖动调整大小"
      title="拖动调整大小"
      onPointerDown={onPointerDown}
      className="absolute -bottom-2 -right-2 z-10 flex h-6 w-6 cursor-nwse-resize items-center justify-center rounded-md border border-outline-variant bg-surface text-on-surface-variant opacity-50 shadow-sm transition hover:bg-primary hover:text-on-primary hover:opacity-100 group-hover/diagram:opacity-100"
    >
      <svg
        width="11"
        height="11"
        viewBox="0 0 12 12"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.5"
        strokeLinecap="round"
      >
        <path d="M10.5 4 L4 10.5 M10.5 8 L8 10.5" />
      </svg>
    </span>
  );
}
