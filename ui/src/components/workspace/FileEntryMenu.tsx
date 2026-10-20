import { useEffect, useRef, type ReactNode } from "react";
import { createPortal } from "react-dom";

export interface FileMenuItem {
  id: string;
  label: string;
  icon: ReactNode;
  danger?: boolean;
  disabled?: boolean;
  onSelect: () => void;
}

/**
 * 文件树右键菜单（REQ-96）。
 *
 * 自绘浮层：点击外部、按 Escape、窗口尺寸变化或滚动都关闭；坐标钳制在视口内，
 * 避免靠近窗口边缘时菜单被裁掉。菜单项由调用方按条目类型组装。
 *
 * 必须经 portal 挂到 body：侧栏 `<aside>` 带 `glass-pane`，glass 主题下该类的
 * `backdrop-filter` 会让侧栏成为 `position: fixed` 的包含块，菜单的视口坐标会被
 * 当成侧栏内坐标，整块偏移（垂直方向正好是标题栏高度）。挂到 body 后 fixed 才
 * 真正以视口为基准。
 */
export function FileEntryMenu({
  x,
  y,
  items,
  onClose,
}: {
  x: number;
  y: number;
  items: FileMenuItem[];
  onClose: () => void;
}) {
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const onPointerDown = (event: PointerEvent) => {
      if (ref.current && !ref.current.contains(event.target as Node)) onClose();
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    window.addEventListener("pointerdown", onPointerDown, true);
    window.addEventListener("keydown", onKeyDown);
    window.addEventListener("resize", onClose);
    window.addEventListener("wheel", onClose, { passive: true });
    return () => {
      window.removeEventListener("pointerdown", onPointerDown, true);
      window.removeEventListener("keydown", onKeyDown);
      window.removeEventListener("resize", onClose);
      window.removeEventListener("wheel", onClose);
    };
  }, [onClose]);

  const width = 216;
  const height = items.length * 30 + 12;
  const left = Math.max(8, Math.min(x, window.innerWidth - width - 8));
  const top = Math.max(8, Math.min(y, window.innerHeight - height - 8));

  return createPortal(
    <div
      ref={ref}
      role="menu"
      className="fixed z-[300] w-[216px] overflow-hidden rounded-xl border border-outline-variant/40 bg-surface p-1 shadow-2xl"
      style={{ left, top }}
      onContextMenu={(event) => event.preventDefault()}
    >
      {items.map((item) => (
        <button
          key={item.id}
          type="button"
          role="menuitem"
          disabled={item.disabled}
          onClick={() => {
            item.onSelect();
            onClose();
          }}
          className={`flex w-full items-center gap-2 rounded-lg px-2.5 py-1.5 text-left text-xs transition-colors disabled:opacity-40 ${
            item.danger
              ? "text-error hover:bg-error/10"
              : "text-on-surface hover:bg-surface-container"
          }`}
        >
          <span className="flex-shrink-0 text-on-surface-variant/70">{item.icon}</span>
          <span className="truncate">{item.label}</span>
        </button>
      ))}
    </div>,
    document.body,
  );
}
