import { useEffect, useRef, useState } from "react";

const MIN_WIDTH = 120;

/**
 * 让图表等内容支持「拖右下角等比缩放」：拖动时实时更新本地宽度（px），
 * 松手后通过 onCommit 持久化。宽度 0 表示未设置（用内容自然大小）。
 * 高度由 SVG 自身按宽高比自适应，因此只需记录宽度。
 */
export function useResizableWidth(
  initial: number,
  onCommit: (width: number) => void,
) {
  const wrapperRef = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(initial);

  useEffect(() => setWidth(initial), [initial]);

  const onPointerDown = (event: React.PointerEvent) => {
    event.preventDefault();
    event.stopPropagation();
    const el = wrapperRef.current;
    const startX = event.clientX;
    const startWidth = el ? el.getBoundingClientRect().width : width || MIN_WIDTH;
    const maxWidth =
      el?.parentElement?.getBoundingClientRect().width ?? Number.POSITIVE_INFINITY;

    const clamp = (next: number) =>
      Math.round(Math.max(MIN_WIDTH, Math.min(next, maxWidth)));

    const onMove = (moveEvent: PointerEvent) => {
      setWidth(clamp(startWidth + (moveEvent.clientX - startX)));
    };
    const onUp = (upEvent: PointerEvent) => {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      document.body.style.userSelect = "";
      onCommit(clamp(startWidth + (upEvent.clientX - startX)));
    };

    document.body.style.userSelect = "none";
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
  };

  return { wrapperRef, width, onPointerDown };
}
