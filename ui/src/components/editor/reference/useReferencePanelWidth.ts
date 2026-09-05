import { useCallback, useEffect, useState } from "react";

const STORAGE_KEY = "inknote-reference-panel-width";
const DEFAULT_WIDTH = 420;
const MIN_WIDTH = 320;
const MAX_WIDTH_PX = 900;
const MAX_WIDTH_VIEWPORT_RATIO = 0.6;

function clampWidth(width: number): number {
  const maxWidth = Math.min(window.innerWidth * MAX_WIDTH_VIEWPORT_RATIO, MAX_WIDTH_PX);
  return Math.round(Math.max(MIN_WIDTH, Math.min(width, maxWidth)));
}

function readStoredWidth(): number {
  try {
    const saved = localStorage.getItem(STORAGE_KEY);
    if (!saved) return DEFAULT_WIDTH;
    const parsed = Number(saved);
    if (!Number.isFinite(parsed)) return DEFAULT_WIDTH;
    return clampWidth(parsed);
  } catch {
    return DEFAULT_WIDTH;
  }
}

export function useReferencePanelWidth() {
  const [width, setWidth] = useState(readStoredWidth);

  useEffect(() => {
    const onResize = () => setWidth((current) => clampWidth(current));
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, []);

  const onResizeStart = useCallback((event: React.PointerEvent<HTMLDivElement>) => {
    event.preventDefault();
    const startX = event.clientX;
    const startWidth = width;

    const onMove = (moveEvent: PointerEvent) => {
      setWidth(clampWidth(startWidth + (startX - moveEvent.clientX)));
    };
    const onUp = (upEvent: PointerEvent) => {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      document.body.style.cursor = "";
      document.body.style.userSelect = "";
      const finalWidth = clampWidth(startWidth + (startX - upEvent.clientX));
      setWidth(finalWidth);
      try {
        localStorage.setItem(STORAGE_KEY, String(finalWidth));
      } catch {
        // ignore persistence errors
      }
    };

    document.body.style.cursor = "col-resize";
    document.body.style.userSelect = "none";
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
  }, [width]);

  return { width, onResizeStart };
}
