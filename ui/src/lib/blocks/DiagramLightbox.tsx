import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";

interface DiagramLightboxProps {
  open: boolean;
  onClose: () => void;
  title: string;
  children: React.ReactNode;
}

const SCALE_MIN = 0.05;
const SCALE_MAX = 10;
const ZOOM_STEP = 1.3;

interface Transform {
  scale: number;
  tx: number;
  ty: number;
}

export function DiagramLightbox({ open, onClose, title, children }: DiagramLightboxProps) {
  const [transform, setTransform] = useState<Transform>({ scale: 1, tx: 0, ty: 0 });
  const [initialized, setInitialized] = useState(false);
  const tRef = useRef<Transform>({ scale: 1, tx: 0, ty: 0 });
  const viewerRef = useRef<HTMLDivElement>(null);
  const contentRef = useRef<HTMLDivElement>(null);
  const isDragging = useRef(false);
  const dragStartRef = useRef({ mx: 0, my: 0, tx: 0, ty: 0 });
  const lastPinchDist = useRef<number | null>(null);

  const applyTransform = useCallback((next: Transform) => {
    tRef.current = next;
    setTransform(next);
  }, []);

  const zoomAt = useCallback(
    (cx: number, cy: number, factor: number) => {
      const t = tRef.current;
      const newScale = Math.max(SCALE_MIN, Math.min(SCALE_MAX, t.scale * factor));
      const ratio = newScale / t.scale;
      applyTransform({
        scale: newScale,
        tx: cx - (cx - t.tx) * ratio,
        ty: cy - (cy - t.ty) * ratio,
      });
    },
    [applyTransform],
  );

  const computeFit = useCallback((): Transform | null => {
    const c = contentRef.current;
    const v = viewerRef.current;
    if (!c || !v) return null;
    const cw = c.offsetWidth;
    const ch = c.offsetHeight;
    const vw = v.offsetWidth;
    const vh = v.offsetHeight;
    if (cw === 0 || ch === 0) return null;
    const s = Math.min(1, (vw - 48) / cw, (vh - 48) / ch);
    return { scale: s, tx: (vw - cw * s) / 2, ty: (vh - ch * s) / 2 };
  }, []);

  const resetView = useCallback(() => {
    const t = computeFit();
    if (t) applyTransform(t);
  }, [computeFit, applyTransform]);

  // Center/fit when lightbox opens; reset when it closes
  useLayoutEffect(() => {
    if (!open) {
      setInitialized(false);
      const zero = { scale: 1, tx: 0, ty: 0 };
      tRef.current = zero;
      setTransform(zero);
      return;
    }
    const fit = computeFit();
    if (fit) {
      applyTransform(fit);
      setInitialized(true);
    } else {
      const raf = requestAnimationFrame(() => {
        const f = computeFit();
        if (f) {
          applyTransform(f);
          setInitialized(true);
        }
      });
      return () => cancelAnimationFrame(raf);
    }
  }, [open, computeFit, applyTransform]);

  // Keyboard + body scroll lock
  useEffect(() => {
    if (!open) return;
    const prev = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => {
      document.body.style.overflow = prev;
      window.removeEventListener("keydown", onKey);
    };
  }, [open, onClose]);

  // Wheel zoom (non-passive so we can preventDefault)
  useEffect(() => {
    const el = viewerRef.current;
    if (!el || !open) return;
    const onWheel = (e: WheelEvent) => {
      e.preventDefault();
      const rect = el.getBoundingClientRect();
      zoomAt(
        e.clientX - rect.left,
        e.clientY - rect.top,
        e.deltaY < 0 ? ZOOM_STEP : 1 / ZOOM_STEP,
      );
    };
    el.addEventListener("wheel", onWheel, { passive: false });
    return () => el.removeEventListener("wheel", onWheel);
  }, [open, zoomAt]);

  // Touch: pinch-zoom + single-finger pan (touchmove non-passive)
  useEffect(() => {
    const el = viewerRef.current;
    if (!el || !open) return;

    const onTouchStart = (e: TouchEvent) => {
      if (e.touches.length === 2) {
        isDragging.current = false;
        const [a, b] = [e.touches[0], e.touches[1]];
        lastPinchDist.current = Math.hypot(a.clientX - b.clientX, a.clientY - b.clientY);
      } else if (e.touches.length === 1) {
        lastPinchDist.current = null;
        isDragging.current = true;
        dragStartRef.current = {
          mx: e.touches[0].clientX,
          my: e.touches[0].clientY,
          tx: tRef.current.tx,
          ty: tRef.current.ty,
        };
      }
    };

    const onTouchMove = (e: TouchEvent) => {
      if (e.touches.length === 2 && lastPinchDist.current !== null) {
        e.preventDefault();
        const [a, b] = [e.touches[0], e.touches[1]];
        const dist = Math.hypot(a.clientX - b.clientX, a.clientY - b.clientY);
        const rect = el.getBoundingClientRect();
        zoomAt(
          (a.clientX + b.clientX) / 2 - rect.left,
          (a.clientY + b.clientY) / 2 - rect.top,
          dist / lastPinchDist.current,
        );
        lastPinchDist.current = dist;
      } else if (e.touches.length === 1 && isDragging.current) {
        e.preventDefault();
        const ds = dragStartRef.current;
        applyTransform({
          ...tRef.current,
          tx: ds.tx + e.touches[0].clientX - ds.mx,
          ty: ds.ty + e.touches[0].clientY - ds.my,
        });
      }
    };

    const onTouchEnd = () => {
      lastPinchDist.current = null;
      isDragging.current = false;
    };

    el.addEventListener("touchstart", onTouchStart, { passive: true });
    el.addEventListener("touchmove", onTouchMove, { passive: false });
    el.addEventListener("touchend", onTouchEnd, { passive: true });
    return () => {
      el.removeEventListener("touchstart", onTouchStart);
      el.removeEventListener("touchmove", onTouchMove);
      el.removeEventListener("touchend", onTouchEnd);
    };
  }, [open, zoomAt, applyTransform]);

  const handleMouseDown = useCallback((e: React.MouseEvent) => {
    if (e.button !== 0) return;
    e.preventDefault();
    isDragging.current = true;
    if (viewerRef.current) viewerRef.current.style.cursor = "grabbing";
    dragStartRef.current = {
      mx: e.clientX,
      my: e.clientY,
      tx: tRef.current.tx,
      ty: tRef.current.ty,
    };
  }, []);

  const handleMouseMove = useCallback(
    (e: React.MouseEvent) => {
      if (!isDragging.current) return;
      const ds = dragStartRef.current;
      applyTransform({
        ...tRef.current,
        tx: ds.tx + e.clientX - ds.mx,
        ty: ds.ty + e.clientY - ds.my,
      });
    },
    [applyTransform],
  );

  const handleMouseUp = useCallback(() => {
    isDragging.current = false;
    if (viewerRef.current) viewerRef.current.style.cursor = "grab";
  }, []);

  if (!open) return null;

  const { scale, tx, ty } = transform;

  return createPortal(
    <div
      className="fixed inset-0 z-[200] flex flex-col"
      style={{ background: "rgba(0,0,0,0.92)" }}
      role="dialog"
      aria-modal="true"
      aria-label={`${title} 放大查看`}
    >
      {/* Header */}
      <div className="flex h-12 shrink-0 items-center gap-2 border-b border-white/10 px-4">
        <span className="select-none font-mono text-xs text-white/50">{title}</span>

        {/* Zoom controls */}
        <div className="ml-4 flex items-center gap-0.5">
          <button
            type="button"
            onClick={() => {
              const v = viewerRef.current;
              if (!v) return;
              const r = v.getBoundingClientRect();
              zoomAt(r.width / 2, r.height / 2, 1 / ZOOM_STEP);
            }}
            className="flex h-7 w-7 items-center justify-center rounded text-white/60 hover:bg-white/10 hover:text-white"
            title="缩小"
          >
            <svg width="14" height="14" viewBox="0 0 14 14" fill="none">
              <circle cx="7" cy="7" r="5.5" stroke="currentColor" strokeWidth="1.4" />
              <path d="M4.5 7h5" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" />
            </svg>
          </button>
          <span className="min-w-[3rem] select-none text-center font-mono text-[11px] text-white/40">
            {Math.round(scale * 100)}%
          </span>
          <button
            type="button"
            onClick={() => {
              const v = viewerRef.current;
              if (!v) return;
              const r = v.getBoundingClientRect();
              zoomAt(r.width / 2, r.height / 2, ZOOM_STEP);
            }}
            className="flex h-7 w-7 items-center justify-center rounded text-white/60 hover:bg-white/10 hover:text-white"
            title="放大"
          >
            <svg width="14" height="14" viewBox="0 0 14 14" fill="none">
              <circle cx="7" cy="7" r="5.5" stroke="currentColor" strokeWidth="1.4" />
              <path d="M4.5 7h5M7 4.5v5" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" />
            </svg>
          </button>
          <button
            type="button"
            onClick={resetView}
            className="ml-2 rounded px-2 py-1 text-[11px] text-white/40 hover:bg-white/10 hover:text-white/80"
          >
            适应
          </button>
        </div>

        <span className="ml-auto hidden select-none text-[11px] text-white/20 sm:block">
          拖动平移 · 滚轮/捏合缩放 · Esc 关闭
        </span>
        <button
          type="button"
          onClick={onClose}
          className="ml-2 flex h-7 w-7 items-center justify-center rounded-md text-white/60 hover:bg-white/10 hover:text-white"
          aria-label="关闭"
        >
          <svg width="14" height="14" viewBox="0 0 14 14" fill="none">
            <path
              d="M2 2l10 10M12 2L2 12"
              stroke="currentColor"
              strokeWidth="1.5"
              strokeLinecap="round"
            />
          </svg>
        </button>
      </div>

      {/* Viewer: overflow-hidden clips the transformed content */}
      <div
        ref={viewerRef}
        className="relative min-h-0 flex-1 overflow-hidden select-none"
        style={{ cursor: "grab" }}
        onMouseDown={handleMouseDown}
        onMouseMove={handleMouseMove}
        onMouseUp={handleMouseUp}
        onMouseLeave={handleMouseUp}
      >
        <div
          ref={contentRef}
          className="absolute"
          style={{
            transformOrigin: "0 0",
            transform: `translate(${tx}px, ${ty}px) scale(${scale})`,
            willChange: "transform",
            opacity: initialized ? 1 : 0,
          }}
        >
          {children}
        </div>
      </div>
    </div>,
    document.body,
  );
}
