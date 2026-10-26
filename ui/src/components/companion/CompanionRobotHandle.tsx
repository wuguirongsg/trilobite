import { getCurrentWindow } from "@tauri-apps/api/window";
import { useRef } from "react";

/** 屏幕轻点展开、越过手抖阈值后交给原生窗口拖动。 */
export default function CompanionRobotHandle({ state, onExpand }: { state: string; onExpand: () => void }) {
  const origin = useRef<{ id: number; x: number; y: number } | null>(null);
  const dragged = useRef(false);

  return (
    <button
      type="button"
      className="companion-robot__screen"
      title={`${state} · 轻点展开，按住拖动`}
      aria-label={`${state}，展开伙伴工作台；按住可拖动`}
      onPointerDown={(event) => {
        if (event.button !== 0 || !event.isPrimary) return;
        origin.current = { id: event.pointerId, x: event.clientX, y: event.clientY };
        dragged.current = false;
        event.currentTarget.setPointerCapture(event.pointerId);
      }}
      onPointerMove={(event) => {
        const start = origin.current;
        if (!start || start.id !== event.pointerId || !(event.buttons & 1)) return;
        if (Math.hypot(event.clientX - start.x, event.clientY - start.y) < 5) return;
        origin.current = null;
        dragged.current = true;
        event.currentTarget.releasePointerCapture(event.pointerId);
        void getCurrentWindow().startDragging().catch((error) => {
          console.warn("[companion] 拖动窗口失败", error);
        });
      }}
      onPointerUp={() => { origin.current = null; }}
      onPointerCancel={() => { origin.current = null; dragged.current = true; }}
      onLostPointerCapture={() => { origin.current = null; }}
      onClick={(event) => {
        // 系统拖动可能吞掉 pointerup，也可能补发 click；只放行轻点或键盘激活。
        if (event.detail === 0 || !dragged.current) onExpand();
      }}
    >
      <span className="sr-only">展开伙伴工作台；按住可拖动</span>
    </button>
  );
}
